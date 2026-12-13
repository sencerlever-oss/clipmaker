"""Reels politiques pour la Page Facebook, en pilote automatique.

1. Veille : recherche YouTube des vidéos du mois les plus vues sur les sujets suivis (élus de gauche, manifestations,
   immigration, insécurité…), UNIQUEMENT sur les chaînes officielles du Parlement (LCP – Assemblée nationale,
   Public Sénat, Sénat) : séances et questions au gouvernement, discours dans une assemblée politique (diffusion
   libre pour l'information d'actualité, art. L122-5 du Code de la propriété intellectuelle). Pas de chaînes TV.
2. Clips : chaque vidéo est importée dans ClipMaker avec une consigne éditoriale (les propos d'élus de gauche
   qui font réagir, présentés de façon critique, citations mot pour mot seulement).
3. Programmation : 3 reels par jour, toujours 7 jours à l'avance, programmés CHEZ FACEBOOK (ils sortent même
   PC éteint), avec le lien de la vidéo complète dans la légende."""
import json, threading, time
from datetime import datetime, timedelta

from fastapi import APIRouter, Body

import db, notify

router = APIRouter()

CHANNELS = {"LCP - Assemblée nationale", "LCP", "Public Sénat", "Sénat"}
QUERIES = ["LFI assemblée nationale", "Mathilde Panot", "Manuel Bompard", "Mélenchon", "Sandrine Rousseau",
           "insoumis hémicycle", "questions au gouvernement", "Louis Boyard", "Thomas Portes", "Éric Coquerel",
           "écologistes assemblée", "socialistes assemblée", "manifestation", "immigration assemblée",
           "insécurité assemblée", "Retailleau LFI", "Nuñez LFI", "Lecornu LFI", "Bardella LFI", "Sénat LFI"]
SLOTS = [(11, 0), (17, 0), (21, 0)]   # 3 reels par jour
# écart minimum entre deux reels d'une même Page, toutes sources confondues (thèmes, IA, reels) : 3 h (24/11)
FB_GAP = 3 * 3600
DAYS_AHEAD = 7
PER_VIDEO = 2                          # clips gardés par vidéo
MAX_PER_PASS = 6                       # reels envoyés à Facebook par passage (toutes les 30 min)
ANGLE = """Consigne éditoriale pour cette vidéo : les clips seront publiés en reels sur une Page Facebook d'actualité
engagée à droite, suivie surtout par des plus de 60 ans.
- Choisis en priorité les moments où un élu ou un militant de gauche (LFI, PS, écologistes, communistes) tient des
  propos qui vont faire réagir ce public (choquants, contradictoires, excessifs), ou se fait recadrer / contredire.
  Le moment doit se comprendre seul, sans avoir vu le reste.
- "title" et "description" présentent ces propos de façon critique et accrocheuse (ex. « Panot ose dire ça en
  pleine Assemblée », « Le recadrage cinglant de… »), en français simple pour des seniors.
- Une citation entre guillemets doit être COPIÉE MOT POUR MOT de la transcription, avec le bon auteur. N'invente
  aucun propos, chiffre ou fait, ne déforme pas le sens.
- Critique les propos et les positions politiques, jamais l'origine, la religion, l'apparence ou la vie privée ;
  pas d'insulte ni d'appel à la violence.
- "hashtags" : 3 à 5, ex. #Assemblée #LFI #Politique.
- Si aucun moment ne correspond, prends le passage le plus polémique de l'échange."""
_busy = {"on": False, "msg": ""}
_last = {"discover": 0.0, "plan": 0.0, "force": False}


def fb_account():
    try:
        import news
        aid = news.settings().get("account_id")
    except Exception:
        aid = None
    return (db.q("SELECT * FROM accounts WHERE id=? AND platform='facebook'", (aid,), one=True) if aid else None) or \
        db.q("SELECT * FROM accounts WHERE platform='facebook' ORDER BY id LIMIT 1", one=True)


def enabled():
    return db.get_setting("reels_on", "1") == "1"


# ---------------- 1. veille ----------------
CHANNEL_PAGES = ["https://www.youtube.com/channel/UCHGFbA0KWBgf6gMbyUCZeCQ/videos",   # LCP – Assemblée nationale
                 "https://www.youtube.com/@publicsenat/videos"]
TOPIC_WORDS = ["lfi", "insoumis", "panot", "bompard", "mélenchon", "rousseau", "boyard", "portes", "coquerel", "caron",
               "sebaihi", "écologiste", "socialiste", "communiste", "gauche", "delogu", "faure", "glucksmann", "chikirou",
               "hassan", "obono", "garrido", "tondelier", "autain", "ruffin", "clouet", "soudais", "guetté", "léaument",
               "bernalicis", "manifestation", "manifestant", "émeute", "pillage", "nuñez", "retailleau", "immigration",
               "insécurité", "wokisme", "nouveau front populaire", "nfp", "clash", "recadre", "tacle", "vif échange"]
YDL = {"quiet": True, "extract_flat": True, "skip_download": True,
       "http_headers": {"Accept-Language": "fr-FR,fr;q=0.9"}, "extractor_args": {"youtube": {"lang": ["fr"]}}}


def search(q, limit=15):
    import yt_dlp
    url = f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}&sp=CAMSBAgEEAE"  # du mois, par vues
    with yt_dlp.YoutubeDL(dict(YDL, playlistend=limit)) as y:
        r = y.extract_info(url, download=False)
    return r.get("entries") or []


def channel_videos(url, limit=150):
    """Dernières vidéos d'une chaîne du Parlement (en français), gardées si elles parlent des sujets suivis."""
    import yt_dlp
    with yt_dlp.YoutubeDL(dict(YDL, playlistend=limit)) as y:
        r = y.extract_info(url, download=False)
    ch = r.get("channel") or r.get("uploader") or ""
    out = []
    for e in r.get("entries") or []:
        if any(w in (e.get("title") or "").lower() for w in TOPIC_WORDS):
            out.append(dict(e, channel=e.get("channel") or ch))
    return out


def _imported_ids():
    return {(s["url"] or "").split("v=")[-1].split("&")[0] for s in db.q("SELECT url FROM sources WHERE url IS NOT NULL")}


def discover(n_videos):
    """Les n vidéos du Parlement les plus vues du mois sur les sujets suivis, pas encore importées."""
    seen, found = _imported_ids(), {}
    jobs = [("q", q) for q in QUERIES] + [("ch", u) for u in CHANNEL_PAGES]
    for kind, q in jobs:
        _busy["msg"] = f"Recherche : {q if kind == 'q' else 'chaîne ' + q.split('/')[-2]}"
        try:
            entries = search(q) if kind == "q" else channel_videos(q)
        except Exception as e:
            print("reels recherche:", q, e)
            continue
        for e in entries:
            vid, ch, d = e.get("id"), (e.get("channel") or "").strip(), e.get("duration") or 0
            title = e.get("title") or ""
            if not vid or vid in seen or ch not in CHANNELS:
                continue
            if any(w in title.lower() for w in ("blessé", "soutien à", "hommage", "décès", "décédé", "minute de silence",
                                                 "agressé", "menacé", "menaces de mort", "victime", "obsèques", "condoléances")):
                continue  # jamais de reel critique sur une personne blessée, menacée ou un hommage
            if not 45 <= d <= 900 or any(w in title.lower() for w in ("intégrale", "[direct]", "🔴", "en direct")):
                continue  # séances entières (trop longues) et directs
            if any(w in title.lower() for w in ("hebdo", "conférence de presse", "interview", "émission", "ça vous regarde",
                                                 "politique matin", "débat", "invité", "podcast")):
                continue  # émissions de la chaîne (pas des propos tenus en séance)
            found[vid] = {"id": vid, "title": title, "channel": ch, "views": e.get("view_count") or 0, "duration": d}
    return sorted(found.values(), key=lambda v: -v["views"])[:n_videos]


def import_video(v):
    import app
    acc = fb_account()
    return app._new_source(v["title"][:120] + ".mp4", {"n": PER_VIDEO, "dmin": 20, "dmax": 75, "mode": "fit",
                                                         "account_id": acc["id"] if acc else None,
                                                         "reels": True, "angle": ANGLE},
                           url=f"https://www.youtube.com/watch?v={v['id']}")


# ---------------- 2. programmation ----------------
def _reel_sources():
    out = []
    for s in db.q("SELECT id, status, opts, url, COALESCE(title, filename) name FROM sources ORDER BY created_at"):
        try:
            if json.loads(s["opts"] or "{}").get("reels"):
                out.append(s)
        except Exception:
            pass
    return out


def _taken(acc_id):
    """Heures déjà occupées par un reel sur la Page (programmé, en cours, publié)."""
    out = []
    for r in db.q("""SELECT id, status, COALESCE(scheduled_at, published_at) t FROM publications
                     WHERE account_id=? AND status IN ('scheduled','uploading','published','failed')
                     AND COALESCE(scheduled_at, published_at) IS NOT NULL""", (acc_id,)):
        if r["status"] == "failed":  # raté (ex. limite anti-spam de Facebook) : créneau gardé pour les nouveaux essais auto
            try:
                n = json.loads(db.get_setting(f"pubretry_{r['id']}") or "{}").get("n", 0)
            except Exception:
                n = 0
            if n >= 3 or r["t"] < time.time():
                db.update("publications", r["id"], status="removed")  # abandonné : le créneau se libère
                continue
        out.append(float(r["t"]))
    return out


def free_slots(acc_id):
    now, taken = time.time(), _taken(acc_id)
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for k in range(DAYS_AHEAD + 1):
        for h, m in SLOTS:
            ts = (base + timedelta(days=k)).replace(hour=h, minute=m).timestamp()
            if now + 20 * 60 <= ts <= now + DAYS_AHEAD * 86400 and not any(abs(ts - t) < FB_GAP for t in taken):
                out.append(ts)
    return out


def ready_clips():
    """Clips de reels prêts et jamais publiés, les meilleurs d'abord, en alternant les vidéos."""
    import autopost
    used = autopost._used()
    by_src = []
    for s in _reel_sources():
        if s["status"] != "done":
            continue
        cl = [c for c in db.q("SELECT * FROM clips WHERE source_id=? AND file IS NOT NULL ORDER BY COALESCE(score,0) DESC", (s["id"],))
              if c["id"] not in used and not c.get("rendering") and autopost.good(c)]  # pas de note = choisi sans Gemini (sans l'angle) : écarté
        if cl:
            by_src.append(cl)
    out = []
    by_src.sort(key=lambda cl: -(cl[0]["score"] or 0))
    while any(by_src):  # une vidéo différente à chaque reel tant que possible
        for cl in by_src:
            if cl:
                out.append(cl.pop(0))
    return out


def _quotes_ok(c):
    """Dernière vérification avant l'envoi : les citations du titre (incrusté dans la vidéo) et de la légende sont
    les mots exacts de la transcription. Titre corrigé = nouveau rendu, le clip partira au passage suivant."""
    import pipeline
    try:
        segs = json.load(open(pipeline.JOBS_DIR / c["source_id"] / "segs.json", encoding="utf-8"))
        segs = segs.get("segments", segs) if isinstance(segs, dict) else segs
    except Exception:
        return True
    words = " ".join(s["t"] for s in segs if s["e"] > c["start"] - 1 and s["s"] < c["end"] + 1)
    title, desc = pipeline.exact_quotes(c["title"], words), pipeline.exact_quotes(c["description"] or "", words)
    if desc != (c["description"] or ""):
        db.update("clips", c["id"], description=desc)
    if title != c["title"]:
        db.update("clips", c["id"], title=title, updated_at=db.now())
        pipeline.queue_rerender(c["id"])
        return False
    return True


def plan():
    """Remplit les créneaux libres des 7 prochains jours avec les clips prêts (reels programmés chez Facebook)."""
    acc = fb_account()
    if not acc:
        return 0
    import app
    slots, n = free_slots(acc["id"]), 0
    clips = [c for c in ready_clips() if _quotes_ok(c)]
    for ts, c in list(zip(slots, clips))[:MAX_PER_PASS]:  # Facebook limite les envois rapprochés (anti-spam)
        try:
            app.publish_clip(c["id"], {"account_id": acc["id"], "privacy": "public",
                                       "when": datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M")})
            n += 1
            time.sleep(60)  # un envoi par minute vers Facebook
        except Exception as e:
            print("reel:", c["id"], getattr(e, "detail", e))
    if n:
        last = datetime.fromtimestamp(slots[n - 1])
        notify.send("published", f"{n} reel{'s' if n > 1 else ''} programmé{'s' if n > 1 else ''} sur Facebook",
                    f"3 par jour, jusqu'au {last:%A %d/%m}. Ils sortent tout seuls, même PC éteint.", "#/actu", "film")
    return n


def run():
    """Une passe complète : importe ce qu'il faut de vidéos pour couvrir 7 jours, puis programme ce qui est prêt."""
    if _busy["on"]:
        return
    _busy.update(on=True, msg="Préparation des reels…")
    try:
        acc = fb_account()
        if not acc:
            return
        need = len(free_slots(acc["id"])) - len(ready_clips())
        pending = sum(1 for s in _reel_sources() if s["status"] in ("queued", "running", "paused"))
        need -= pending * PER_VIDEO
        import autoclips  # nouvelles vidéos : le lundi seulement (ou lancement à la main) ; sinon on programme ce qui est prêt
        if need > 0 and (autoclips.prep_day() or _last["force"]) and time.time() - _last["discover"] > 3 * 3600:
            _last["discover"] = time.time()
            _last["force"] = False
            vids = discover(-(-need // PER_VIDEO) + 1)
            for v in vids:
                try:
                    import_video(v)
                except Exception as e:
                    print("reel import:", e)
            if vids:
                notify.send("trend", f"Reels : {len(vids)} vidéo{'s' if len(vids) > 1 else ''} du Parlement en préparation",
                            " · ".join(v["title"][:40] for v in vids[:4]), "#/actu", "film")
        _busy["msg"] = "Programmation des reels…"
        plan()
    finally:
        _busy.update(on=False, msg="")
        _last["plan"] = time.time()


def tick():
    """Toutes les 30 min : garde toujours 7 jours de reels programmés (3 par jour)."""
    if enabled() and not _busy["on"] and time.time() - _last["plan"] > 1800:
        _last["plan"] = time.time()
        threading.Thread(target=run, daemon=True).start()


@router.get("/api/reels")
def reels_list():
    acc = fb_account()
    srcs = {s["id"]: s for s in _reel_sources()}
    rows = []
    if acc and srcs:
        for p in db.q("""SELECT p.*, c.title, c.source_id FROM publications p JOIN clips c ON c.id=p.clip_id
                         WHERE p.account_id=? ORDER BY COALESCE(p.scheduled_at, p.published_at) DESC LIMIT 80""", (acc["id"],)):
            if p["source_id"] in srcs:
                s = srcs[p["source_id"]]
                rows.append({"id": p["id"], "title": p["title"], "when": p["scheduled_at"] or p["published_at"], "status": p["status"],
                             "url": p["url"], "error": p["error"], "source": s["name"], "source_url": s["url"]})
    return {"on": enabled(), "busy": _busy, "reels": rows, "slots": len(free_slots(acc["id"])) if acc else 0,
            "videos": [{"name": s["name"], "url": s["url"], "status": s["status"]} for s in srcs.values()][-20:]}


@router.post("/api/reels/settings")
def reels_settings(body: dict = Body(...)):
    db.set_setting("reels_on", "1" if body.get("on") else "0")
    if body.get("on"):
        _last["plan"] = 0
    return reels_list()


@router.post("/api/reels/run")
def reels_run():
    _last["discover"] = 0
    _last["force"] = True
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}
