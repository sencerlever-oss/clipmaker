"""Programmation automatique sur TikTok après le traitement d'une vidéo.

Quand une vidéo a été traitée pour un compte TikTok (choisi dans Créer), ses 3 meilleurs clips (note Gemini) sont
mis en file d'attente sur 3 créneaux d'une même journée. La file est envoyée un clip à la fois via le script
TikTok Studio (navigateur du compte sur ce PC, validation automatique par l'extension).

Reprise :
- un clip en cours de nouveau rendu (titre, découpe, style modifiés) attend la fin du rendu, puis la version à jour part ;
- si le clip n'a plus de compte TikTok (compte retiré dans sa fiche), il est retiré de la file ;
- après un redémarrage ou un PC éteint, la file reprend ; un créneau déjà passé est décalé au même horaire le lendemain."""
import json, time
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, HTTPException, Request

import db, notify

router = APIRouter()
SLOTS = [12, 18, 21]          # créneaux par défaut (remplacés par tes meilleures heures quand il y a assez de stats)
PER_VIDEO = 3
MORE_SLOTS = {2: [12, 18], 4: [12, 15, 18, 21], 5: [12, 14, 17, 19, 21], 6: [11, 13, 15, 17, 19, 21]}  # jours à 4-6 clips
MIN_GAP = 3 * 3600            # jamais deux posts à moins de 3 h sur un même compte (risque de shadow ban, 23/11)
HORIZON_DAYS = 3              # on ne programme jamais plus de 3 jours à l'avance (clips frais, demande du 23/11)
SEND_TIMEOUT = 20 * 60       # l'extension doit avoir fini en 20 min
MAX_ATTEMPTS = 4              # essais automatiques avant de te prévenir
RETRY_DELAY = 30 * 60         # attente entre deux essais
_last = {"fill": time.time() - 540}   # premier planning 1 min après le démarrage


def init():
    with db.conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS studio_queue(
          id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT, clip_id INTEGER, account_id INTEGER, when_ts REAL,
          status TEXT DEFAULT 'waiting', attempts INTEGER DEFAULT 0, created REAL, sent_at REAL, error TEXT)""")
        # script du jour : chaque vidéo rattachée à un jour part ce jour-là (ses 3 meilleurs clips) sur les comptes cochés
        c.execute("""CREATE TABLE IF NOT EXISTS auto_plans(
          source_id TEXT PRIMARY KEY, day TEXT, accounts TEXT, planned REAL, planned_day TEXT, items TEXT, note TEXT)""")
        # clicked_at : l'extension a cliqué sur « Programmer » (le clip est peut-être déjà sur TikTok, jamais renvoyé à l'aveugle)
        # verify_at : ouverture de la liste des publications TikTok Studio pour vérifier avant tout nouvel essai
        for col in ("clicked_at REAL", "verify_at REAL"):
            try:
                c.execute(f"ALTER TABLE studio_queue ADD COLUMN {col}")
            except Exception:
                pass


def _target(acc_id):
    """Compte TikTok Studio (et donc navigateur) correspondant à ce compte TikTok relié à ClipMaker."""
    import edits_api
    for k in edits_api.STUDIO_TARGETS:
        a = edits_api.studio_account(k)
        if a and a["id"] == acc_id:
            return k
    return None


def _hours(acc_id):
    try:
        import features
        b = features.best_hours(acc_id)
        hs = sorted((b.get("suggested") or [])[:PER_VIDEO])
        # tes meilleures heures, si elles sont assez espacées (2 h minimum) et en journée
        if b.get("enough") and len(hs) == PER_VIDEO and all(y - x >= 2 for x, y in zip(hs, hs[1:])) and 8 <= hs[0] and hs[-1] <= 22:
            return hs
    except Exception:
        pass
    return SLOTS


def _day_slots(acc_id):
    """3 créneaux sur une même journée : aujourd'hui si le premier est encore à plus de 45 min, sinon demain.
    Évite les heures déjà prises dans la file pour ce compte."""
    hours = _hours(acc_id)
    day = datetime.now().replace(minute=0, second=0, microsecond=0)
    for k in range(0, 10):
        d = day + timedelta(days=k)
        slots = [d.replace(hour=h).timestamp() for h in hours]
        taken = _day_taken(acc_id, d.replace(hour=0).timestamp())  # y compris les envois faits à la main
        if slots[0] > time.time() + 45 * 60 and not any(abs(s - t) < MIN_GAP for s in slots for t in taken):
            return slots
    return [(day + timedelta(days=1)).replace(hour=h).timestamp() for h in hours]


def plan_source(sid, manual=False):
    """Appelé à la fin du traitement d'une vidéo (ou par le bouton de la Bibliothèque : manual=True)."""
    src = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
    if not src:
        return 0
    opts = json.loads(src["opts"] or "{}")
    acc_id = opts.get("account_id")
    if manual:  # vidéo déjà traitée : le compte TikTok le plus présent sur ses clips
        r = db.q("""SELECT c.account_id, COUNT(*) n FROM clips c JOIN accounts a ON a.id=c.account_id
                    WHERE c.source_id=? AND a.platform='tiktok' GROUP BY c.account_id ORDER BY n DESC LIMIT 1""", (sid,), one=True)
        acc_id = (r or {}).get("account_id") or acc_id
    acc = db.q("SELECT * FROM accounts WHERE id=?", (acc_id,), one=True) if acc_id else None
    if not acc or acc["platform"] != "tiktok" or (not manual and not opts.get("auto_tiktok", True)):
        if manual:
            raise HTTPException(400, "Aucun compte TikTok sur les clips de cette vidéo : choisis-le dans la fiche d'un clip (Compte).")
        return 0  # pas de compte TikTok choisi : on laisse les clips tels quels
    if not manual:
        return 0  # remplacé par le script du jour (vidéo rattachée à un jour + comptes cochés : daily_fill)
    if db.q("SELECT 1 FROM studio_queue WHERE source_id=? AND status IN ('waiting','sending','verify')", (sid,), one=True):
        if manual:
            raise HTTPException(400, "Les clips de cette vidéo sont déjà dans la file de programmation.")
        return 0
    if not manual and db.q("SELECT 1 FROM studio_queue WHERE source_id=?", (sid,), one=True):
        return 0
    if not _target(acc["id"]):
        notify.send("failed", "Programmation TikTok impossible", f"Aucun navigateur TikTok Studio n'est réglé pour {acc['name']}.",
                    "#/comptes", "warning")
        if manual:
            raise HTTPException(400, f"Aucun navigateur TikTok Studio n'est réglé pour {acc['name']}.")
        return 0
    import extras  # pas les clips déjà publiés ou programmés sur ce compte
    clips = [c for c in db.q("SELECT * FROM clips WHERE source_id=? AND account_id=? ORDER BY COALESCE(score,0) DESC, idx",
                             (sid, acc["id"])) if good(c) and not extras.duplicate(c["id"], acc["id"])][:PER_VIDEO]
    if not clips:
        if manual:
            raise HTTPException(400, "Tous les clips de cette vidéo sont déjà publiés ou programmés sur ce compte.")
        return 0
    slots = _day_slots(acc["id"])
    for c, ts in zip(clips, slots):
        db.x("INSERT INTO studio_queue(source_id,clip_id,account_id,when_ts,status,created) VALUES(?,?,?,?,?,?)",
             (sid, c["id"], acc["id"], ts, "waiting", time.time()))
    mirrored = _mirror(acc, clips, slots)
    day = datetime.fromtimestamp(slots[0]).strftime("%A %d/%m").capitalize()
    hours = ", ".join(datetime.fromtimestamp(s).strftime("%Hh%M").replace("h00", " h") for s in slots[:len(clips)])
    notify.send("published", f"{len(clips)} clips TikTok en route pour {acc['name']}",
                f"{day} à {hours}. Envoi via TikTok Studio en cours." + (f" Aussi sur : {', '.join(mirrored)}." if mirrored else ""),
                "#/publications", "calendar")
    return len(clips)


def mirror_targets(tiktok_acc):
    """Comptes où republier les mêmes clips, aux mêmes heures : YouTube et Instagram (jamais Facebook).
    Par défaut seulement pour le compte TikTok cutclipper ; réglable (setting mirror_<id> = liste d'id de comptes)."""
    raw = db.get_setting(f"mirror_{tiktok_acc['id']}")
    if raw:
        try:
            ids = [int(i) for i in json.loads(raw)]
        except Exception:
            ids = []
        return db.q(f"SELECT * FROM accounts WHERE platform IN ('youtube','instagram') AND id IN ({','.join('?' * len(ids)) or 'NULL'})", ids)
    if (tiktok_acc["name"] or "").strip("_ ").lower() != "cutclipper":
        return []
    return db.q("SELECT * FROM accounts WHERE platform IN ('youtube','instagram') ORDER BY platform")


def _mirror(tiktok_acc, clips, slots):
    """Programme les mêmes clips sur YouTube (sortie programmée chez YouTube) et Instagram (ClipMaker publie à l'heure)."""
    import app
    done = []
    for a in mirror_targets(tiktok_acc):
        n = 0
        for c, ts in zip(clips, slots):
            try:
                app.publish_clip(c["id"], {"account_id": a["id"], "privacy": "public",
                                           "when": datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M")})
                n += 1
            except HTTPException as e:
                print("republication", a["name"], a["platform"], ":", e.detail)
            except Exception as e:
                print("republication", a["name"], a["platform"], ":", e)
        if n:
            done.append(f"{a['name']} ({'YouTube' if a['platform'] == 'youtube' else 'Instagram'})")
    return done


def _caption(c):
    import extras
    text = "\n\n".join(x for x in (c["title"], c.get("description") or "", c.get("hashtags") or "") if x)
    return extras.with_source(text, c)


AUTO_PLATFORMS = ("tiktok", "youtube", "instagram")   # jamais Facebook pour les clips


def default_accounts():
    """Comptes cochés par défaut pour une nouvelle vidéo : ton dernier choix, sinon cutclipper (TikTok, YouTube, Instagram)."""
    raw = db.get_setting("auto_default_accounts")
    if raw:
        try:
            return [int(i) for i in json.loads(raw)]
        except Exception:
            pass
    return [a["id"] for a in db.q("SELECT * FROM accounts") if a["platform"] in AUTO_PLATFORMS
            and (a["name"] or "").strip("_ ").lower() == "cutclipper"]


def get_plan(sid):
    p = db.q("SELECT * FROM auto_plans WHERE source_id=?", (sid,), one=True)
    if not p:
        return None
    p["accounts"] = json.loads(p["accounts"] or "[]")
    p["items"] = json.loads(p["items"] or "[]")
    return p


def set_plan(sid, day, accounts):
    """Rattache (ou détache) une vidéo au script d'un jour. day : 'YYYY-MM-DD', 'today', 'tomorrow' ou '' (pas de script)."""
    from datetime import date
    if day == "today":
        day = date.today().isoformat()
    elif day == "tomorrow":
        day = (date.today() + timedelta(days=1)).isoformat()
    ok_ids = {a["id"] for a in db.q("SELECT id, platform FROM accounts") if a["platform"] in AUTO_PLATFORMS}
    accounts = [int(a) for a in accounts or [] if int(a) in ok_ids]
    old = get_plan(sid)
    if old and old["planned"]:
        _update_planned(sid, old, day, accounts)
        return get_plan(sid)
    db.x("""INSERT INTO auto_plans(source_id,day,accounts) VALUES(?,?,?)
            ON CONFLICT(source_id) DO UPDATE SET day=excluded.day, accounts=excluded.accounts""",
         (sid, day or None, json.dumps(accounts)))
    if accounts:
        db.set_setting("auto_default_accounts", json.dumps(accounts))
    return get_plan(sid)


def _update_planned(sid, plan, day, accounts):
    """Vidéo déjà programmée : on retire les comptes décochés (ce qui n'est pas encore parti) et on ajoute
    les comptes cochés aux mêmes heures. Détacher la vidéo (pas de jour) retire tout ce qui n'est pas encore parti."""
    keep = accounts if day else []
    removed = [a for a in plan["accounts"] if a not in keep]
    added = [a for a in keep if a not in plan["accounts"]]
    for aid in removed:
        db.x("UPDATE studio_queue SET status='cancelled', error='compte décoché dans la Bibliothèque' WHERE source_id=? AND account_id=? AND status='waiting'",
             (sid, aid))
        db.x("DELETE FROM publications WHERE account_id=? AND status='scheduled' AND clip_id IN (SELECT id FROM clips WHERE source_id=?)",
             (aid, sid))  # posts Instagram pas encore partis (une vidéo déjà envoyée en programmé sur YouTube y reste)
    items = [i for i in plan["items"] if i["ts"] > time.time() + 20 * 60]
    if added and items:
        clips = [db.q("SELECT * FROM clips WHERE id=?", (i["clip_id"],), one=True) for i in items]
        _send(sid, [db.q("SELECT * FROM accounts WHERE id=?", (a,), one=True) for a in added], clips, [i["ts"] for i in items])
    if day:
        db.x("UPDATE auto_plans SET accounts=? WHERE source_id=?", (json.dumps(accounts), sid))
    else:
        db.x("DELETE FROM auto_plans WHERE source_id=?", (sid,))


def _used():
    """Clips déjà utilisés, sur n'importe quel compte : publiés, programmés, envoyés à TikTok Studio,
    ou dans la file (en attente, en cours, déjà partis, ou ratés mais encore retentés)."""
    used = {r["clip_id"] for r in db.q("SELECT clip_id FROM publications WHERE status NOT IN ('failed','cancelled')")}
    used |= {r["clip_id"] for r in db.q("""SELECT clip_id FROM studio_queue WHERE status IN ('waiting','sending','verify','sent')
                                          OR (status='failed' AND COALESCE(attempts,0)<?)""", (MAX_ATTEMPTS,))}
    return used


def _source_clips(sid):
    """Les clips de la vidéo qu'on peut programmer : prêts, jamais publiés ni programmés nulle part, et qui ne
    reprennent pas un passage déjà publié (autre découpe, partie 2…). Les meilleurs d'abord."""
    used = _used()
    rows = db.q("SELECT * FROM clips WHERE source_id=? AND file IS NOT NULL", (sid,))
    spans = [(c["start"] or 0, c["end"] or 0) for c in rows if c["id"] in used]
    out = []
    for c in rows:
        s, e = c["start"] or 0, c["end"] or 0
        if c["id"] in used or c.get("rendering") or any(min(e, b) - max(s, a) > 0.3 * max(e - s, 1) for a, b in spans):
            continue
        out.append(c)
    # clips sans note = titre provisoire (Gemini indisponible) : JAMAIS publiés tels quels (titres « Le moment fort » ou
    # sous-titres bruts repérés le 24/11) ; pipeline.retitle_tick leur donne un vrai titre et une note
    out = [c for c in out if good(c)]
    return sorted(out, key=lambda c: (-(c["score"] or 0), c["idx"] or 0))


def min_score():
    """Demande du 25/11 : un clip noté en dessous de 8/10 n'est JAMAIS publié, sur aucun compte (réglage min_score)."""
    try:
        return float(db.get_setting("min_score", "8"))
    except Exception:
        return 8.0


def good(c):
    return (c.get("score") or 0) >= min_score()


MORNING = 8          # tournée du matin : à 8 h, ou dès que le PC s'allume après 8 h
LAST_SLOT = 23       # dernier créneau possible de la journée


def _day_taken(acc_id, d0):
    """Heures déjà occupées ce jour-là sur ce compte TikTok : la file automatique ET tout ce qui a été envoyé
    autrement (bouton TikTok Studio d'un clip, « Publier partout »…), programmé ou déjà publié.
    Compte une seule fois un clip présent dans les deux."""
    by_clip = {}
    for r in db.q("""SELECT clip_id, when_ts AS t FROM studio_queue WHERE account_id=? AND when_ts>=? AND when_ts<?
                     AND (status IN ('waiting','sending','verify','sent') OR (status='failed' AND COALESCE(attempts,0)<?))""",
                  (acc_id, d0, d0 + 86400, MAX_ATTEMPTS)):
        by_clip[r["clip_id"]] = r["t"]
    for r in db.q("""SELECT clip_id, COALESCE(scheduled_at, published_at, created_at) AS t FROM publications
                     WHERE account_id=? AND status NOT IN ('failed','cancelled','removed')
                     AND COALESCE(scheduled_at, published_at, created_at)>=? AND COALESCE(scheduled_at, published_at, created_at)<?""",
                  (acc_id, d0, d0 + 86400)):
        by_clip.setdefault(r["clip_id"], r["t"])
    return list(by_clip.values())


def _send(sid, accs, clips, slots):
    """Programme ces clips à ces heures : file TikTok Studio pour les comptes TikTok, envoi programmé pour YouTube /
    Instagram. Renvoie la liste lisible des comptes servis."""
    import app
    done = []
    for a in accs:
        if not a or a["platform"] not in AUTO_PLATFORMS:
            continue
        n = 0
        for c, ts in zip(clips, slots):
            if a["platform"] == "tiktok":
                if not db.q("SELECT 1 FROM studio_queue WHERE clip_id=? AND account_id=? AND status IN ('waiting','sending','verify','sent')", (c["id"], a["id"]), one=True):
                    db.x("INSERT INTO studio_queue(source_id,clip_id,account_id,when_ts,status,created) VALUES(?,?,?,?,?,?)",
                         (sid, c["id"], a["id"], ts, "waiting", time.time()))
                    n += 1
                continue
            try:
                app.publish_clip(c["id"], {"account_id": a["id"], "privacy": "public",
                                           "when": datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M")})
                n += 1
            except HTTPException as e:
                print("script du jour", a["name"], a["platform"], ":", e.detail)
            except Exception as e:
                print("script du jour", a["name"], a["platform"], ":", e)
        if n:
            done.append(f"{a['name']} {platform_name(a['platform'])}")
    return done


def platform_name(p):
    return {"tiktok": "TikTok", "youtube": "YouTube", "instagram": "Instagram"}.get(p, p)


def _slots_for(accs, day, n=PER_VIDEO):
    """n créneaux (3 par défaut, 4 pour un jour spécial) communs à tous les comptes cochés, libres sur chacun."""
    d0 = day.timestamp()
    taken = [t for a in accs for t in _day_taken(a["id"], d0)]
    tt = next((a for a in accs if a["platform"] == "tiktok"), None)
    ok = lambda s: s > time.time() + 45 * 60 and not any(abs(s - t) < MIN_GAP for t in taken)
    hours = _hours(tt["id"]) if tt else SLOTS
    if n in MORE_SLOTS and list(hours) == SLOTS:
        hours = MORE_SLOTS[n]
    free = []
    for s in (day.replace(hour=h).timestamp() for h in hours):  # les heures choisies entre elles aussi à 3 h d'écart
        if ok(s) and not any(abs(s - x) < MIN_GAP for x in free):
            free.append(s)
    t = time.time() + 3600 if day.date() == datetime.now().date() else day.replace(hour=9).timestamp() - 3600
    while len(free) < n:  # PC allumé tard ou heures déjà prises : d'autres créneaux jusqu'à 23 h
        t = (datetime.fromtimestamp(t) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0).timestamp()
        if datetime.fromtimestamp(t).date() != day.date() or datetime.fromtimestamp(t).hour > LAST_SLOT:
            break
        if ok(t) and not any(abs(t - s) < MIN_GAP for s in free):
            free.append(t)
    return sorted(free)[:n]


def run_plan(sid, plan, day_iso=None):
    """Programme les 3 meilleurs clips jamais publiés de cette vidéo, sur les comptes cochés, le jour donné
    (aujourd'hui par défaut ; un jour futur = programmé à l'avance : TikTok Studio, YouTube et Instagram)."""
    from datetime import date
    accs = [a for a in (db.q("SELECT * FROM accounts WHERE id=?", (i,), one=True) for i in plan["accounts"]) if a]
    src = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
    name = (src or {}).get("title") or (src or {}).get("filename") or "vidéo"
    today = day_iso or date.today().isoformat()
    day = datetime.fromisoformat(today)
    try:
        n = max(1, min(int(db.get_setting(f"plan_n_{sid}") or PER_VIDEO), 6))  # ex. 4 clips le jeudi de sortie de GTA 6
    except Exception:
        n = PER_VIDEO
    clips = _source_clips(sid)[:n]
    slots = _slots_for(accs, day, n)
    note = ""
    if not accs:
        note = "aucun compte coché"
    elif not clips:
        note = "aucun clip disponible (tous déjà publiés)"
    elif not slots:
        note = "plus de créneau libre aujourd'hui"
    if note:
        db.x("UPDATE auto_plans SET planned=?, planned_day=?, note=?, items='[]' WHERE source_id=?", (time.time(), today, note, sid))
        notify.send("failed", "Script du jour : rien programmé", f"« {name[:60]} » : {note}.", "#/bibliotheque", "warning")
        return
    clips, slots = clips[:len(slots)], slots[:len(clips)]
    served = _send(sid, accs, clips, slots)
    items = [{"clip_id": c["id"], "ts": ts, "title": c["title"]} for c, ts in zip(clips, slots)]
    db.x("UPDATE auto_plans SET planned=?, planned_day=?, items=?, note=NULL WHERE source_id=?",
         (time.time(), today, json.dumps(items, ensure_ascii=False), sid))
    hrs = ", ".join(datetime.fromtimestamp(s).strftime("%H h") for s in slots)
    notify.send("published", f"{datetime.fromisoformat(today):%a %d/%m} : {len(clips)} clips programmés",
                f"« {name[:60]} » à {hrs} sur {', '.join(served) or 'aucun compte'}.", "#/publications", "calendar")


def daily_fill():
    """Programmation à l'avance : chaque vidéo rattachée à un jour des 7 prochains jours est programmée dès que sa
    découpe est finie (ses 3 clips à ce jour-là ; TikTok Studio accepte jusqu'à 10 jours d'avance). Une seule vidéo
    par jour : une 2e vidéo sur le même jour est décalée au premier jour libre. Une vidéo d'un jour passé (PC éteint)
    part aujourd'hui. Les vidéos non rattachées ne partent jamais toutes seules."""
    if db.get_setting("autoclips_on", "0") != "1":
        return  # 03/12 : clipping arrêté (seuls les jeux physvid et Facebook continuent)
    from datetime import date
    today = date.today()
    horizon = (today + timedelta(days=HORIZON_DAYS)).isoformat()
    used = {r["planned_day"] for r in db.q("SELECT planned_day FROM auto_plans WHERE planned IS NOT NULL AND note IS NULL")}
    taken = set(used)
    for p in db.q("""SELECT a.source_id, a.day, s.status FROM auto_plans a JOIN sources s ON s.id=a.source_id
                     WHERE a.planned IS NULL AND a.day IS NOT NULL AND a.day<=? ORDER BY a.day, s.created_at""", (horizon,)):
        day = max(p["day"], today.isoformat())
        if day in taken:  # déjà une vidéo ce jour-là : premier jour libre suivant
            claimed = {r["day"] for r in db.q("SELECT day FROM auto_plans WHERE planned IS NULL AND day IS NOT NULL AND source_id<>?",
                                              (p["source_id"],))}
            d = date.fromisoformat(day) + timedelta(days=1)
            while d.isoformat() in taken or d.isoformat() in claimed:
                d += timedelta(days=1)
            day = d.isoformat()
            db.x("UPDATE auto_plans SET day=? WHERE source_id=?", (day, p["source_id"]))
        taken.add(day)
        if p["status"] != "done" or day > horizon:
            continue  # encore en découpe : programmée dès qu'elle est prête
        if day == today.isoformat() and datetime.now().hour >= LAST_SLOT - 1:
            continue  # trop tard aujourd'hui
        run_plan(p["source_id"], get_plan(p["source_id"]), day)
        return  # une vidéo par passage (toutes les 10 min) : les envois TikTok Studio partent un par un


def _online(clip_id, acc_id):
    return db.q("SELECT 1 FROM publications WHERE clip_id=? AND account_id=? AND remote_id IS NOT NULL",
                (clip_id, acc_id), one=True)


def _give_up(r, why):
    db.update("studio_queue", r["id"], status="failed", error=why)
    notify.send("failed", "TikTok Studio : clip non programmé",
                f"{MAX_ATTEMPTS} essais automatiques sans succès ({why}). Relance-le depuis Publications.",
                "#/publications", "warning")


def _heal(now):
    """Pilote automatique : un clip raté est retenté tout seul 30 min plus tard (4 essais au total),
    après avoir vérifié sur le compte qu'il n'est pas déjà en ligne (pas de doublon)."""
    rows = db.q("""SELECT * FROM studio_queue WHERE status='failed' AND COALESCE(attempts,0)<? AND COALESCE(sent_at,created)<?
                   AND COALESCE(error,'') NOT LIKE 'pas de navigateur%'""", (MAX_ATTEMPTS, now - RETRY_DELAY))
    if not rows:
        return
    import platforms
    for aid in {r["account_id"] for r in rows}:
        try:
            platforms.tt_sync(db.q("SELECT * FROM accounts WHERE id=?", (aid,), one=True))
        except Exception as e:
            print("relevé TikTok:", e)
    for r in rows:
        if _online(r["clip_id"], r["account_id"]):
            db.update("studio_queue", r["id"], status="sent", error="trouvé en ligne sur le compte")
        else:
            db.update("studio_queue", r["id"], status="waiting", error=f"nouvel essai automatique ({(r['attempts'] or 0) + 1}/{MAX_ATTEMPTS})")


MONTHS_FR = {"janv": 1, "févr": 2, "fevr": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "août": 8, "aout": 8,
             "sept": 9, "oct": 10, "nov": 11, "déc": 12, "dec": 12}
VERIFY_WAIT = 15 * 60         # la liste des publications TikTok doit arriver en 15 min, sinon on te prévient (pas de renvoi)


def _norm(s):
    import re, unicodedata
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _row_when(text):
    """« 23 nov., 21:00 » (liste TikTok Studio) → (mois, jour, heure, minute)."""
    import re
    m = re.search(r"(\d{1,2})\s+([a-zéû]+)\.?,?\s+(\d{1,2})[:h](\d{2})", str(text or "").lower())
    mon = m and (MONTHS_FR.get(m.group(2)[:4]) or MONTHS_FR.get(m.group(2)[:3]))
    return (mon, int(m.group(1)), int(m.group(3)), int(m.group(4))) if mon else None


def _scheduled():
    try:
        return json.loads(db.get_setting("studio_scheduled") or "null") or {}
    except Exception:
        return {}


def on_scheduled(rows):
    """Liste des publications lue par l'extension sur TikTok Studio (titres + dates programmées)."""
    raw = rows or []
    rows = [{"text": str(r.get("text") or "")[:400], "date": str(r.get("date") or "")[:60]} for r in raw][:200]
    db.set_setting("studio_scheduled", db.dumps({"at": time.time(), "rows": rows}))
    try:
        _studio_stats(raw[:200])
    except Exception as e:
        print("stats TikTok Studio:", e)
    return len(rows)


def _num(s):
    """« 1,2 k » / « 12,5 M » / « 1 234 » (TikTok Studio) → nombre."""
    import re
    s = str(s or "").replace(" ", "").replace("\xa0", "").replace(" ", "")
    m = re.fullmatch(r"([\d.,]+)([kKmM]?)\.?", s)
    if not m:
        return None
    if m.group(2):
        try:
            return int(float(m.group(1).replace(",", ".")) * (1000 if m.group(2) in "kK" else 1_000_000))
        except ValueError:
            return None
    return int(re.sub(r"[.,]", "", m.group(1)) or 0)


def _studio_stats(rows):
    """Vues / likes / commentaires des posts déjà publiés, lus dans la liste TikTok Studio : gardés par post
    (avec le créateur crédité « Source : … ») pour choisir les prochains clips, et ajoutés aux stats du clip."""
    import re, platforms
    st = json.loads(db.get_setting("tt_post_stats") or "{}")
    now = datetime.now()
    pubs = db.q("""SELECT p.id, c.title FROM publications p JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id
                   WHERE a.platform='tiktok' AND p.mode='studio' AND p.status IN ('draft_sent','published')""")
    n = 0
    for r in rows:
        nums = [x for x in (_num(v) for v in (r.get("nums") or [])) if x is not None]
        w = _row_when(r.get("date") or r.get("text"))
        if not nums or not w:
            continue
        mon, day, hh, mm = w
        year = now.year - (1 if mon > now.month + 1 else 0)
        when = datetime(year, mon, day, hh, mm)
        if when > now:
            continue  # programmé, pas encore en ligne
        text = str(r.get("text") or "")
        m = re.search(r"Source\s*:\s*(.+?)\s*(?:\(|#|$)", text)
        title = re.sub(r"^\d{1,2}:\d{2}", "", text).split(" Source")[0][:80]
        key = f"{when:%Y%m%d%H%M}|{_norm(title)[:28]}"
        st[key] = {"title": title, "creator": (m.group(1).strip() if m else ""), "when": when.timestamp(),
                   "views": nums[0], "likes": nums[1] if len(nums) > 1 else None,
                   "comments": nums[2] if len(nums) > 2 else None, "at": time.time()}
        n += 1
        k = _norm(title)[:28]
        p = next((p for p in pubs if len(k) >= 8 and _norm(p["title"])[:28] == k), None)
        if p:
            platforms.add_stat(p["id"], nums[0], st[key]["likes"], st[key]["comments"], None)
    if n:
        keep = sorted(st.items(), key=lambda kv: -kv[1]["when"])[:300]
        db.set_setting("tt_post_stats", json.dumps(dict(keep), ensure_ascii=False))
        db.set_setting("tt_stats_at", str(time.time()))


STATS_EVERY = 4 * 3600   # relevé des vues dans TikTok Studio (onglet ouvert puis refermé tout seul)


def _stats_refresh(now):
    """Toutes les 4 h en journée : ouvre la liste TikTok Studio du compte des clips auto, l'extension lit les vues
    et referme l'onglet. Jamais pendant un envoi ou une vérification."""
    import edits_api, subprocess
    if not 9 <= datetime.now().hour < 23 or now - float(db.get_setting("tt_stats_open") or 0) < STATS_EVERY:
        return
    if now - float(db.get_setting("tt_stats_at") or 0) < STATS_EVERY:
        return
    if db.q("SELECT 1 FROM studio_queue WHERE status IN ('sending','verify')", one=True) or edits_api._pending():
        return
    accs = set(default_accounts())
    for k in edits_api.STUDIO_TARGETS:
        a = edits_api.studio_account(k)
        br = edits_api.BROWSERS.get(edits_api.STUDIO_TARGETS[k].get("browser") or "")
        if a and a["id"] in accs and br and br[1].exists():
            db.set_setting("tt_stats_open", str(now))
            subprocess.Popen([str(br[1]), CONTENT_URL + "?cm=stats"], close_fds=True)
            return


def _on_tiktok(clip_id, when_ts=None):
    """Ce clip est-il déjà dans la liste TikTok Studio (même titre, et même jour/heure si connus) ?"""
    c = db.q("SELECT title FROM clips WHERE id=?", (clip_id,), one=True)
    key = _norm(c["title"] if c else "")[:28]
    if len(key) < 8:
        return False
    d = datetime.fromtimestamp(when_ts) if when_ts else None
    for r in _scheduled().get("rows") or []:
        if key not in _norm(r["text"]):
            continue
        w = _row_when(r["date"] or r["text"])
        if not d or not w or w == (d.month, d.day, d.hour, d.minute):
            return True
    return False


def on_clicked():
    """L'extension va cliquer sur « Programmer » : à partir de là, jamais de renvoi sans vérification."""
    r = db.q("SELECT * FROM studio_queue WHERE status='sending' ORDER BY sent_at DESC LIMIT 1", one=True)
    if r:
        db.update("studio_queue", r["id"], clicked_at=time.time())


def _to_verify(r, why):
    db.update("studio_queue", r["id"], status="verify", verify_at=None, error=why)


def _verify(now):
    """Envois incertains (clic fait mais pas de confirmation, programme relancé, extension muette) :
    ClipMaker ouvre la liste des publications TikTok Studio, et ne renvoie le clip que s'il n'y est pas."""
    import edits_api
    for r in db.q("SELECT * FROM studio_queue WHERE status='verify' ORDER BY sent_at"):
        if _online(r["clip_id"], r["account_id"]) or _on_tiktok(r["clip_id"], r["when_ts"]):
            db.update("studio_queue", r["id"], status="sent", error="vérifié : bien programmé sur TikTok")
            continue
        if not r["verify_at"]:
            if now - (r["sent_at"] or 0) < 120:
                continue  # laisse à TikTok le temps de l'afficher dans la liste
            target = _target(r["account_id"])
            br = edits_api.STUDIO_TARGETS.get(target or "", {}).get("browser")
            if br not in edits_api.BROWSERS or not edits_api.BROWSERS[br][1].exists():
                db.update("studio_queue", r["id"], status="failed", attempts=MAX_ATTEMPTS,
                          error="à vérifier à la main sur TikTok (navigateur introuvable)")
                continue
            import subprocess
            subprocess.Popen([str(edits_api.BROWSERS[br][1]), CONTENT_URL], close_fds=True)
            db.update("studio_queue", r["id"], verify_at=now)
            return True  # une vérification à la fois
        sch = _scheduled()
        fut = [w for w in (_row_when(x["date"] or x["text"]) for x in sch.get("rows") or []) if w]
        now_d = datetime.now()
        has_future = any((m, d) >= (now_d.month, now_d.day) or m < now_d.month - 6 for m, d, *_ in fut)
        if (sch.get("at") or 0) > r["verify_at"] + 5 and not has_future:
            # la liste lue ne montre aucun post programmé : pas fiable (autre compte, page incomplète) → jamais de renvoi
            db.update("studio_queue", r["id"], status="failed", attempts=MAX_ATTEMPTS,
                      error="à vérifier à la main : la liste TikTok ne montre pas les posts programmés")
            notify.send("failed", "TikTok Studio : clip à vérifier",
                        "Je n'ai pas pu confirmer qu'un clip est bien programmé (je ne le renvoie pas pour éviter un doublon).",
                        "#/publications", "warning")
            continue
        if (sch.get("at") or 0) > r["verify_at"] + 5:
            # liste fraîche reçue et clip absent : il n'est vraiment pas parti, on peut le renvoyer
            db.x("UPDATE publications SET status='cancelled' WHERE clip_id=? AND account_id=? AND status='draft_sent' AND mode='studio'",
                 (r["clip_id"], r["account_id"]))
            if (r["attempts"] or 0) < MAX_ATTEMPTS:
                db.update("studio_queue", r["id"], status="waiting", verify_at=None, clicked_at=None,
                          error="vérifié : absent de TikTok, nouvel essai")
            else:
                _give_up(r, "absent de TikTok après plusieurs essais")
            continue
        if now - r["verify_at"] > VERIFY_WAIT:
            db.update("studio_queue", r["id"], status="failed", attempts=MAX_ATTEMPTS,
                      error="à vérifier à la main : la liste TikTok n'a pas pu être lue")
            notify.send("failed", "TikTok Studio : clip à vérifier",
                        "Je n'ai pas pu confirmer qu'un clip est bien programmé. Regarde la liste TikTok Studio "
                        "(je ne le renvoie pas pour éviter un doublon).", "#/publications", "warning")
            continue
        return True  # en attente de la liste
    return False


CONTENT_URL = "https://www.tiktok.com/tiktokstudio/content"


def fb_mirror(now):
    """Page Facebook (demande du 18/11) : chaque clip programmé sur Instagram part aussi en reel Facebook à la même heure
    (décalé de 30 min si un autre reel de la Page tombe à moins de 30 min). Setting fb_mirror = "0" pour arrêter."""
    if db.get_setting("fb_mirror", "1") != "1":
        return
    fb = db.q("SELECT * FROM accounts WHERE platform='facebook' ORDER BY id LIMIT 1", one=True)
    if not fb:
        return
    import app
    rows = db.q("""SELECT p.clip_id, p.scheduled_at FROM publications p JOIN accounts a ON a.id=p.account_id
                   WHERE a.platform='instagram' AND p.status='scheduled' AND p.scheduled_at>? AND p.scheduled_at<?
                   AND NOT EXISTS (SELECT 1 FROM publications f WHERE f.clip_id=p.clip_id AND f.account_id=?
                                   AND f.status NOT IN ('failed','cancelled','removed'))
                   ORDER BY p.scheduled_at LIMIT 6""", (now + 25 * 60, now + 8 * 86400, fb["id"]))
    for r in rows:
        ts = r["scheduled_at"]
        taken = [x["t"] for x in db.q("""SELECT scheduled_at AS t FROM publications WHERE account_id=? AND scheduled_at
                 BETWEEN ? AND ? AND status NOT IN ('failed','cancelled','removed')""", (fb["id"], ts - 7200, ts + 7200))]
        while any(abs(ts - t) < 1800 for t in taken):
            ts += 1800
        try:
            app.publish_clip(r["clip_id"], {"account_id": fb["id"], "privacy": "public",
                                            "when": datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M")})
        except HTTPException as e:
            print("relais Facebook", r["clip_id"], ":", e.detail)


def tick():
    now = time.time()
    # envoi en cours sans nouvelles de l'extension (programme relancé, page rechargée…) : on vérifie sur TikTok avant tout renvoi
    for r in db.q("SELECT * FROM studio_queue WHERE status='sending' AND sent_at<?", (now - SEND_TIMEOUT,)):
        _to_verify(r, "pas de réponse de l'extension : vérification sur TikTok")
    try:
        _heal(now)
    except Exception as e:
        print("reprise auto TikTok:", e)
    busy = False
    if not db.q("SELECT 1 FROM studio_queue WHERE status='sending'", one=True):
        try:
            busy = _verify(now)
        except Exception as e:
            print("vérification TikTok:", e)
    if now - _last["fill"] > 180:  # programmation à l'avance des vidéos prêtes, revue toutes les 3 min
        _last["fill"] = now
        try:
            daily_fill()
        except Exception as e:
            print("planning TikTok:", e)
        try:
            fb_mirror(now)
        except Exception as e:
            print("relais Facebook:", e)
    if busy or db.q("SELECT 1 FROM studio_queue WHERE status='sending'", one=True):
        return  # un clip à la fois (et pas pendant une vérification)
    import edits_api
    if edits_api._pending():
        return  # un envoi manuel vers TikTok Studio est en cours
    try:
        _stats_refresh(now)
    except Exception as e:
        print("relevé stats TikTok:", e)
    for r in db.q("SELECT * FROM studio_queue WHERE status='waiting' ORDER BY when_ts"):
        c = db.q("SELECT * FROM clips WHERE id=?", (r["clip_id"],), one=True)
        if not c:
            db.update("studio_queue", r["id"], status="cancelled", error="clip supprimé")
            continue
        if c.get("rendering"):
            continue  # modifié : on attend la fin du nouveau rendu, la version à jour partira
        acc = db.q("SELECT * FROM accounts WHERE id=?", (r["account_id"],), one=True) if r["account_id"] else None
        if not acc or acc["platform"] != "tiktok":
            db.update("studio_queue", r["id"], status="cancelled", error="compte TikTok retiré")
            continue
        target = _target(acc["id"])
        if not target:
            db.update("studio_queue", r["id"], status="failed", error="pas de navigateur TikTok Studio pour ce compte")
            continue
        if _online(c["id"], acc["id"]) or _on_tiktok(c["id"]):  # déjà sur TikTok (liste Studio relevée) : jamais deux fois
            db.update("studio_queue", r["id"], status="sent", error="déjà programmé sur TikTok")
            continue
        when = r["when_ts"]
        while when < now + 20 * 60:  # créneau passé (PC éteint, clip modifié longtemps) : même heure le lendemain
            when += 86400
        try:
            edits_api.studio_publication(c["id"], None, {"target": target, "when": datetime.fromtimestamp(when).strftime("%Y-%m-%dT%H:%M"),
                                                          "privacy": "public", "caption": _caption(c), "auto": True,
                                                          "force": (r["attempts"] or 0) > 0})  # nouvel essai : pas un doublon
        except HTTPException as e:
            if e.status_code == 409:  # déjà publié ou programmé sur ce compte
                db.update("studio_queue", r["id"], status="skipped", error=str(e.detail)[:200])
                continue
            db.update("studio_queue", r["id"], status="failed", error=str(e.detail)[:200])
            continue
        db.update("studio_queue", r["id"], status="sending", when_ts=when, sent_at=now, account_id=acc["id"],
                  attempts=(r["attempts"] or 0) + 1, error=None)
        return


def on_report(ok, auto):
    """Bilan de l'extension pour le clip en cours d'envoi."""
    r = db.q("SELECT * FROM studio_queue WHERE status='sending' ORDER BY sent_at DESC LIMIT 1", one=True)
    if not r:
        return
    if ok and auto:
        db.update("studio_queue", r["id"], status="sent", error=None)
        return False
    if r.get("clicked_at"):  # « Programmer » a été cliqué : peut-être déjà sur TikTok, on vérifie avant de renvoyer
        _to_verify(r, "clic fait sans confirmation : vérification sur TikTok")
        return True
    if (r["attempts"] or 0) < MAX_ATTEMPTS:
        db.update("studio_queue", r["id"], status="failed", error="TikTok Studio n'a pas fini, nouvel essai auto dans 30 min")
        return True  # pas d'alerte : ClipMaker réessaie tout seul
    _give_up(r, "TikTok Studio n'a pas pu finir")
    return False


@router.post("/api/studio/clicked")
def studio_clicked(request: Request):
    import auth
    if not auth.is_remote(request):
        on_clicked()
    return {"ok": True}


@router.post("/api/studio/scheduled")
def studio_scheduled(request: Request, body: dict = Body(...)):
    import auth
    if auth.is_remote(request):
        raise HTTPException(403)
    return {"count": on_scheduled(body.get("rows"))}


DELETE_TAG = "retiré pour GTA 6"


@router.get("/api/studio/delete-list")
def studio_delete_list(request: Request):
    """Posts TikTok Studio programmés à supprimer (anciens clips remplacés par GTA 6), pour l'extension.
    Repérés par le début du titre ET la date/heure exacte de programmation. dry : repérage seul, rien supprimé."""
    import auth
    if auth.is_remote(request):
        raise HTTPException(403)
    items = []
    for r in db.q("""SELECT q.id, q.when_ts, q.error, c.title FROM studio_queue q JOIN clips c ON c.id=q.clip_id
                     WHERE q.status='cancelled' AND q.error LIKE ? AND q.when_ts>?""", (DELETE_TAG + "%", time.time() + 600)):
        d = datetime.fromtimestamp(r["when_ts"])
        # clip retitré depuis l'envoi : le post TikTok porte l'ANCIEN titre, noté après « |old: » (24/11)
        title = r["error"].split("|old:", 1)[1] if "|old:" in (r["error"] or "") else r["title"]
        items.append({"id": r["id"], "key": _norm(title)[:28], "title": title,
                      "month": d.month, "day": d.day, "hour": d.hour, "minute": d.minute})
    return {"items": items, "dry": db.get_setting("studio_delete_dry", "1") == "1"}


@router.post("/api/studio/deleted")
def studio_deleted(request: Request, body: dict = Body(...)):
    import auth
    if auth.is_remote(request):
        raise HTTPException(403)
    qid = int(body.get("id") or 0)
    if body.get("ok") and qid:
        db.update("studio_queue", qid, error="supprimé de TikTok Studio ✓")
        db.x("UPDATE publications SET status='removed' WHERE mode='studio' AND clip_id=(SELECT clip_id FROM studio_queue WHERE id=?)", (qid,))
    return {"ok": True}


@router.get("/api/autopost")
def queue():
    rows = db.q("""SELECT q.*, c.title, c.score, c.rendering, a.name AS account FROM studio_queue q
                   LEFT JOIN clips c ON c.id=q.clip_id LEFT JOIN accounts a ON a.id=q.account_id
                   WHERE q.status IN ('waiting','sending','verify') OR q.created>? ORDER BY q.when_ts""", (time.time() - 7 * 86400,))
    return rows


@router.get("/api/autopost/plans")
def plans():
    """Script du jour de chaque vidéo (pour la Bibliothèque et Créer) + comptes proposés."""
    from datetime import date
    out = {}
    for p in db.q("SELECT source_id FROM auto_plans"):
        out[p["source_id"]] = get_plan(p["source_id"])
    accs = [{"id": a["id"], "name": a["name"], "platform": a["platform"]}
            for a in db.q("SELECT * FROM accounts ORDER BY platform, name") if a["platform"] in AUTO_PLATFORMS]
    today = date.today().isoformat()
    done_today = bool(db.q("SELECT 1 FROM auto_plans WHERE planned_day=? AND note IS NULL", (today,), one=True))
    return {"plans": out, "accounts": accs, "defaults": default_accounts(), "today": today,
            "tomorrow": (date.today() + timedelta(days=1)).isoformat(), "done_today": done_today, "morning": MORNING}


@router.post("/api/autopost/plan/{sid}")
def plan_set(sid: str, body: dict = Body(...)):
    if not db.q("SELECT 1 FROM sources WHERE id=?", (sid,), one=True):
        raise HTTPException(404, "Vidéo introuvable.")
    return set_plan(sid, str(body.get("day") or ""), body.get("accounts") or [])


@router.post("/api/autopost/source/{sid}")
def plan_now(sid: str):
    return {"count": plan_source(sid, manual=True)}


@router.post("/api/autopost/{qid}/retry")
def retry(qid: int):
    r = db.q("SELECT status FROM studio_queue WHERE id=?", (qid,), one=True)
    if not r or r["status"] not in ("failed", "cancelled", "skipped"):
        raise HTTPException(400, "Ce clip n'est pas à réessayer.")
    db.update("studio_queue", qid, status="waiting", attempts=1, error=None)  # attempts=1 : envoi forcé (pas un doublon)
    return {"ok": True}


@router.post("/api/autopost/{qid}/cancel")
def cancel(qid: int):
    r = db.q("SELECT status FROM studio_queue WHERE id=?", (qid,), one=True)
    if not r or r["status"] != "waiting":
        raise HTTPException(400, "Seul un clip en attente peut être retiré de la file.")
    db.update("studio_queue", qid, status="cancelled", error="retiré à la main")
    return {"ok": True}


init()
