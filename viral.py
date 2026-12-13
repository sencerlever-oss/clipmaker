"""Clipping automatique par THÈME (onglet « Thème / IA »).

1. Veille : vidéos YouTube des chaînes préférées du thème, puis recherches YouTube (semaine / mois / année triées par
   vues) filtrées sur les mots-clés du thème.
2. Clips : consigne éditoriale tirée du profil (theme.angle) : style des titres, séries « Partie 1/2 ».
3. Programmation : par_jour clips par jour (créneaux libres, 3 jours d'avance) sur les comptes cochés par défaut,
   les parties d'une même vidéo à la suite.
Tout le réglage vient du profil de thème (theme.get()). Désactivé tant que « Clipping auto » n'est pas allumé."""
import json, random, threading, time
from datetime import datetime, timedelta

from fastapi import APIRouter

import db, notify, theme

router = APIRouter()

SLOTS = [(12, 0), (15, 0), (18, 30), (21, 30), (9, 0)]  # 3 h minimum entre deux posts (autopost.MIN_GAP)
DAYS_AHEAD = 3
PER_VIDEO = 2         # histoires demandées à Gemini par vidéo (chacune en 2-3 parties si séries)
CLIPS_PER_VIDEO = 5   # clips attendus par vidéo (pour savoir combien de vidéos chercher)
FAV_BOOST = 50        # les chaînes préférées passent devant les vidéos trouvées par recherche
PERIODS = (("CAMSBAgDEAE", 3, 1), ("CAMSBAgEEAE", 1.5, 3), ("CAMSBAgFEAE", 0.5, 15))  # semaine, mois, année
EXCLUDE = ("unboxing", "clip officiel", "official video", "music video", "lyrics", "🔴", "en direct", "#shorts",
           "replay", "trailer", "bande annonce")
_busy = {"on": False, "msg": ""}
_last = {"tick": 0.0, "disc": 0.0}


def enabled():
    return db.get_setting("viral_off", "1") != "1"


def accounts():
    import autopost
    ids = autopost.default_accounts() or [a["id"] for a in db.q("SELECT id, platform FROM accounts")
                                          if a["platform"] in autopost.AUTO_PLATFORMS]
    return [a for a in (db.q("SELECT * FROM accounts WHERE id=?", (i,), one=True) for i in ids) if a]


def _low(*s):
    return " " + " ".join(x.lower() for x in s if x) + " "


def _blocked(low, p):
    import autoclips
    if any(x in low for x in EXCLUDE) or any(x.lower() in low for x in p["exclus"]):
        return True
    return p["sans_politique"] and (any(x in low for x in theme.POLITICS_OFF) or any(x in low for x in autoclips.POLITICS))


def _on_theme(low, p):
    """Un mot-clé compte au début d'un mot seulement (« mer » ne doit pas trouver « filmer »)."""
    import re
    return not p["mots_cles"] or any(re.search(r"(?<!\w)" + re.escape(k.lower().strip()), low) for k in p["mots_cles"] if k.strip())


# ---------------- 1. veille ----------------
def search(q, limit=15, period="CAMSBAgDEAE"):
    """Recherche YouTube (France) SANS traduction : titres d'origine et vues bien lues."""
    import yt_dlp
    url = f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}&sp={period}&gl=FR"
    opts = {"quiet": True, "extract_flat": True, "skip_download": True, "playlistend": limit,
            "http_headers": {"Accept-Language": "en-US,en;q=0.9"}}
    with yt_dlp.YoutubeDL(opts) as y:
        return y.extract_info(url, download=False).get("entries") or []


def channel_url(ch):
    """Adresse de la chaîne : donnée (lien, @pseudo, UC…) ou trouvée par son nom (chaîne la plus suivie)."""
    u = (ch.get("url") or "").strip()
    if u.startswith("http"):
        return u.rstrip("/")
    if u.startswith("@"):
        return f"https://www.youtube.com/{u}"
    if u.startswith("UC") and len(u) == 24:
        return f"https://www.youtube.com/channel/{u}"
    import yt_dlp
    name = ch["name"]
    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "playlistend": 5}) as y:
        r = y.extract_info(f"https://www.youtube.com/results?search_query={name.replace(' ', '+')}&sp=EgIQAg%253D%253D",
                           download=False)
    ents = [e for e in (r.get("entries") or []) if e.get("url")]
    if not ents:
        return ""
    words = [w for w in name.lower().split() if len(w) > 2] or [name.lower()]
    good = [e for e in ents if all(w in (e.get("title") or "").lower() for w in words)] or ents
    best = max(good, key=lambda e: e.get("channel_follower_count") or 0)
    p = theme.get()  # mémorise l'adresse trouvée : plus de recherche la prochaine fois
    for c in p["chaines"]:
        if c["name"] == name and not c.get("url"):
            c["url"] = best["url"]
    theme.save(p)
    return best["url"]


def _recent_channels(days=4):
    out = set()
    for s in db.q("SELECT creator, opts FROM sources WHERE created_at>?", (time.time() - days * 86400,)):
        try:
            if json.loads(s["opts"] or "{}").get("viral"):
                out.add((s["creator"] or "").lower())
        except Exception:
            pass
    return out


def _fav_candidates(seen, p, status, quick=False):
    import yt_dlp
    out = []
    for ch in p["chaines"]:
        name = ch["name"]
        status["msg"] = f"Vidéos de la chaîne {name}"
        try:
            url = channel_url(ch)
            if not url:
                continue
            with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "playlistend": 40 if quick else 120,
                                   "http_headers": {"Accept-Language": "fr-FR,fr;q=0.9"},
                                   "extractor_args": {"youtube": {"lang": ["fr"]}}}) as y:
                entries = y.extract_info(url + "/videos", download=False).get("entries") or []
        except Exception as e:
            print("viral chaîne:", name, e)
            continue
        for e in entries:
            vid, title, d = e.get("id"), e.get("title") or "", e.get("duration") or 0
            low = _low(title)
            if not vid or vid in seen or not 300 <= d <= 3 * 3600 or _blocked(low, p):
                continue
            if ch.get("filtre") and not _on_theme(low, p):  # chaîne qui parle de tout : thème obligatoire
                continue
            out.append({"id": vid, "title": title, "channel": name, "views": e.get("view_count") or 0,
                        "score": (e.get("view_count") or 0) * FAV_BOOST, "fav": True})
    return out


def discover(n, quick=False, status=None):
    """Vidéos à clipper pour le thème. quick=True (aperçu) : moins de recherches, sans vérifier la langue."""
    import autoclips, fbthemes
    status = status if status is not None else _busy
    p = theme.get()
    seen, found = fbthemes._imported(), {}
    recent = _recent_channels()
    for v in _fav_candidates(seen, p, status, quick):
        if v["channel"].lower() in recent:
            v["score"] *= 0.3  # on alterne entre les chaînes préférées
        found[v["id"]] = v
    queries = p["recherches"] or [p["name"]]
    # pas toutes les recherches à chaque passage : YouTube bloque (« not a bot ») quand on enchaîne trop
    for q in random.sample(queries, min(5 if quick else 14, len(queries))):
        status["msg"] = f"Recherche « {q} »"
        for period, w, mult in (PERIODS[:2] if quick else PERIODS):
            try:
                entries = search(q, limit=15, period=period)
            except Exception as e:
                print("viral recherche:", q, e)
                continue
            for e in entries:
                vid, title, d = e.get("id"), e.get("title") or "", e.get("duration") or 0
                ch = (e.get("channel") or e.get("uploader") or "").strip()
                views = e.get("view_count") or 0
                low = _low(title, ch)
                if not vid or vid in seen or not 300 <= d <= 3 * 3600 or views < p["vues_min"] * mult:
                    continue
                if _blocked(low, p) or any(x in low for x in autoclips.SKIP_CREATORS) or not _on_theme(low, p):
                    continue
                score = views * w * (2 if any(b.lower() in low for b in p["bonus"]) else 1)
                score *= autoclips.perf_factor(ch)
                if ch.lower() in recent:
                    score *= 0.3  # chaîne déjà reprise ces derniers jours : on varie
                if vid not in found or found[vid]["score"] < score:
                    found[vid] = {"id": vid, "title": title, "channel": ch, "score": score, "views": views, "query": q}
    picked, chans = [], set()
    for v in sorted(found.values(), key=lambda v: -v["score"]):
        if v["channel"].lower() in chans or (not quick and not _really_fr(v, p)) or (quick and not v.get("fav") and not _fr(v["title"])):
            continue
        picked.append(v)
        chans.add(v["channel"].lower())
        if len(picked) >= n:
            break
    return picked


def _fr(title):
    """Titre en français ? (aperçu rapide ; la vraie vérification regarde la langue de l'audio)"""
    t = f" {title.lower()} "
    return any(w in t for w in (" le ", " la ", " les ", " des ", " je ", " j'ai ", " il ", " elle ", " c'est ", " pour ",
                                " avec ", " mon ", " sur ", " qui ", " pas ", " à ", "é", "è", "ç", " un ", " une ", " est "))


def _really_fr(v, p):
    """YouTube traduit les titres : on regarde la piste audio d'origine (sous-titres auto « -orig ») : en français."""
    import yt_dlp
    _busy["msg"] = f"Vérification de {v['channel']}"
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "http_headers": {"Accept-Language": "fr-FR,fr;q=0.9"},
                               "extractor_args": {"youtube": {"lang": ["fr"]}}}) as y:
            i = y.extract_info(f"https://www.youtube.com/watch?v={v['id']}", download=False, process=False)
    except Exception as e:
        print("viral vérif:", v["id"], str(e)[:80])
        return False
    orig = [k for k in (i.get("automatic_captions") or {}) if k.endswith("-orig")]
    title = i.get("title") or v["title"]
    low = _low(title, (i.get("description") or "")[:400])
    ok = "fr-orig" in orig and (len(orig) <= 2 or v.get("fav")) and not _blocked(low, p)
    if ok:
        v["title"] = title
    else:
        print("viral écarté (pas FR ou sensible):", v["channel"], "|", title[:70], "|", orig[:3])
    return ok


def import_video(v):
    import app, autoclips
    p = theme.get()
    tag = autoclips._tag(v["channel"])
    sid = app._new_source(v["title"][:120] + ".mp4",
                          {"n": PER_VIDEO, "dmin": p["duree_min"], "dmax": p["duree_max"], "mode": "fit",
                           "angle": theme.angle(p), "autoclips": True, "tags": p["hashtags"],
                           "clip_tags": [tag] * 6 if tag else []},
                          url=f"https://www.youtube.com/watch?v={v['id']}")
    o = json.loads(db.q("SELECT opts FROM sources WHERE id=?", (sid,), one=True)["opts"])
    o.update(viral=True, channel=v["channel"], theme=p["name"])
    db.x("UPDATE sources SET opts=?, creator=COALESCE(creator, ?) WHERE id=?", (db.dumps(o), v["channel"], sid))
    autoclips._set_kind(sid, "viral")
    return sid


# ---------------- 2. programmation ----------------
def _sources():
    out = []
    for s in db.q("SELECT id, status, opts FROM sources ORDER BY created_at"):
        try:
            if json.loads(s["opts"] or "{}").get("viral"):
                out.append(s)
        except Exception:
            pass
    return out


def _mine(ts):
    """Clips du thème déjà programmés ce jour-là."""
    d0 = datetime.fromtimestamp(ts).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    ids = {s["id"] for s in _sources()}
    rows = db.q("""SELECT DISTINCT q.clip_id, q.source_id FROM studio_queue q WHERE q.when_ts>=? AND q.when_ts<?
                   AND q.status IN ('waiting','sending','verify','sent')""", (d0, d0 + 86400))
    rows += db.q("""SELECT DISTINCT p.clip_id, c.source_id FROM publications p JOIN clips c ON c.id=p.clip_id
                    WHERE p.status NOT IN ('failed','cancelled','removed') AND p.scheduled_at>=? AND p.scheduled_at<?""",
                 (d0, d0 + 86400))
    return len({r["clip_id"] for r in rows if r["source_id"] in ids})


def free_slots(accs):
    import autopost
    if not accs:
        return []
    per_day = theme.get()["par_jour"]
    slots = sorted(SLOTS[:max(per_day, 3)])
    now, out = time.time(), []
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for k in range(DAYS_AHEAD + 1):
        day = base + timedelta(days=k)
        taken = [t for a in accs for t in autopost._day_taken(a["id"], day.timestamp())]
        left = per_day - _mine(day.timestamp())
        for h, m in slots:
            if left <= 0:
                break
            ts = day.replace(hour=h, minute=m).timestamp()
            if ts < now + 45 * 60 or any(abs(ts - t) < autopost.MIN_GAP for t in taken):
                continue
            out.append(ts)
            taken.append(ts)
            left -= 1
    return sorted(out)


def ready_clips():
    import autopost
    by_src = []
    for s in _sources():
        if s["status"] == "done":
            cl = autopost._source_clips(s["id"])
            if cl:
                by_src.append((s["id"], cl))
    by_src.sort(key=lambda x: -max(c["score"] or 0 for c in x[1]))
    # séries « partie 1/2/3 » : les clips d'une vidéo partent À LA SUITE, dans l'ordre de la vidéo
    return [(sid, c) for sid, cl in by_src for c in sorted(cl, key=lambda c: c["start"] or 0)]


def plan():
    import autopost
    accs = accounts()
    if not accs:
        return 0
    n, lines = 0, []
    for ts, (sid, c) in zip(free_slots(accs), ready_clips()):
        if autopost._send(sid, accs, [c], [ts]):
            n += 1
            lines.append(f"{datetime.fromtimestamp(ts):%d/%m %H h%M} « {c['title'][:40]} »")
    if n:
        notify.send("published", f"{n} clip{'s' if n > 1 else ''} « {theme.get()['name']} » programmé{'s' if n > 1 else ''}",
                    " · ".join(lines[:4]), "#/publications", "calendar")
    return n


def _heal():
    """Vidéo en erreur (YouTube « not a bot », souvent passager) : relancée jusqu'à 3 fois, 2 h d'écart."""
    import pipeline
    for s in _sources():
        if s["status"] != "error":
            continue
        key = f"viral_heal_{s['id']}"
        n, last = (db.get_setting(key) or "0:0").split(":")
        if int(n) >= 3 or time.time() - float(last) < 2 * 3600:
            continue
        db.set_setting(key, f"{int(n) + 1}:{time.time()}")
        try:
            pipeline.enqueue_source(s["id"])
        except Exception as e:
            print("viral relance:", e)


def run(force=False):
    if _busy["on"]:
        return
    _busy.update(on=True)
    try:
        _heal()
        accs = accounts()
        need = (len(free_slots(accs)) if accs else theme.get()["par_jour"]) - len(ready_clips())
        need -= sum(1 for s in _sources() if s["status"] in ("queued", "running", "paused")) * CLIPS_PER_VIDEO
        if need > 0 and (force or time.time() - _last["disc"] > 6 * 3600):
            _last["disc"] = time.time()
            vids = discover(-(-need // CLIPS_PER_VIDEO))
            for v in vids:
                try:
                    import_video(v)
                except Exception as e:
                    print("viral import:", e)
            if vids:
                notify.send("trend", f"Clipping « {theme.get()['name']} » : {len(vids)} vidéo{'s' if len(vids) > 1 else ''} en préparation",
                            " · ".join(f"{v['channel']} : {v['title'][:40]}" for v in vids[:3]), "#/creer", "film")
        _busy["msg"] = "Programmation"
        plan()
    except Exception as e:
        print("viral:", e)
    finally:
        _busy.update(on=False, msg="")


def tick():
    """Toutes les 30 min : garde 3 jours de clips du thème programmés."""
    if enabled() and not _busy["on"] and time.time() - _last["tick"] > 1800:
        _last["tick"] = time.time()
        threading.Thread(target=run, daemon=True).start()


@router.get("/api/viral")
def viral_state():
    accs = accounts()
    return {"busy": _busy, "on": enabled(), "accounts": [a["name"] for a in accs],
            "free_slots": [datetime.fromtimestamp(t).strftime("%d/%m %H:%M") for t in free_slots(accs)],
            "ready": len(ready_clips()), "videos": [{"id": s["id"], "status": s["status"]} for s in _sources()][-10:]}


@router.post("/api/viral/run")
def viral_run():
    _last["tick"] = time.time()
    threading.Thread(target=run, kwargs={"force": True}, daemon=True).start()
    return {"ok": True}
