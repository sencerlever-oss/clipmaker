"""Fonctions avancées : import par lien, découpe à la main, titres, notifications, planning, statistiques utiles,
espace disque, export et sauvegarde."""
import csv, io, json, re, shutil, sqlite3, statistics, tempfile, threading, time, zipfile
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

import auth, db, importer, notify, pipeline, styles

router = APIRouter()
JOBS_DIR = pipeline.JOBS_DIR
ROOT = Path(__file__).parent
BACKUPS = ROOT / "backups"


def _src(sid):
    s = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
    if not s:
        raise HTTPException(404, "Vidéo introuvable.")
    return s


def _local_only(request: Request):
    if auth.is_remote(request):
        raise HTTPException(403, "Réservé au PC où tourne ClipMaker.")


def _source_file(sid):
    return next((p for p in (JOBS_DIR / sid).glob("source.*") if p.suffix not in (".part", ".ytdl")), None)


# =============== import par lien ===============
URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.I)


@router.post("/api/imports/probe")
def import_probe(body: dict = Body(...)):
    url = str(body.get("url", "")).strip()
    if not URL_RE.match(url):
        raise HTTPException(400, "Lien invalide.")
    try:
        return importer.probe(url)
    except Exception as e:
        raise HTTPException(400, f"Lien illisible : {str(e)[:200]}")


@router.post("/api/imports")
def import_url(body: dict = Body(...)):
    from app import _new_source
    url = str(body.get("url", "")).strip()
    if not URL_RE.match(url):
        raise HTTPException(400, "Lien invalide.")
    return {"id": _new_source(body.get("title") or "Vidéo en ligne.mp4", body, url=url)}


# =============== découpe à la main ===============
@router.get("/api/sources/{sid}/media")
def source_media(sid: str):
    _src(sid)
    f = _source_file(sid)
    if not f:
        raise HTTPException(404, "La vidéo d'origine n'est plus sur le PC.")
    return FileResponse(f, media_type="video/mp4")


@router.get("/api/sources/{sid}/wave")
def source_wave(sid: str, start: float, end: float):
    """Forme d'onde (énergie toutes les 50 ms, de 0 à 1) et mots horodatés entre start et end."""
    _src(sid)
    out = JOBS_DIR / sid
    start, end = max(0.0, start), max(start + 1, end)
    env = pipeline.montage._rms(out, start, end)
    vals = []
    if env is not None and len(env):
        peak = float(env.max()) or 1.0
        vals = [round(float(v) / peak, 3) for v in env]
    words = [{"w": w["w"], "s": round(w["s"] + start, 2), "e": round(w["e"] + start, 2)}
             for w in pipeline.clip_words(out, start, end)]
    return {"start": start, "end": end, "step": 0.05, "rms": vals, "words": words}


@router.get("/api/sources/{sid}/transcript")
def source_transcript(sid: str):
    _src(sid)
    f = JOBS_DIR / sid / "segs.json"
    if not f.exists():
        raise HTTPException(404, "Transcription pas encore disponible.")
    return [{"s": round(s["s"], 2), "e": round(s["e"], 2), "t": s["t"]}
            for s in json.loads(f.read_text(encoding="utf-8"))]


@router.post("/api/sources/{sid}/clips")
def create_clip(sid: str, body: dict = Body(...)):
    s = _src(sid)
    if s.get("source_deleted") or not _source_file(sid):
        raise HTTPException(400, "La vidéo d'origine a été supprimée : impossible de créer un nouveau clip.")
    start, end = float(body["start"]), float(body["end"])
    if start < 0 or end - start < 3 or end - start > 180 or (s.get("duration") and end > s["duration"] + 0.5):
        raise HTTPException(400, "Le clip doit durer entre 3 s et 3 min, dans la vidéo.")
    out = JOBS_DIR / sid
    title = str(body.get("title") or "").strip()
    sug = {"titles": [], "description": "", "hashtags": ""}
    if pipeline.gemini_key():
        try:
            sug = pipeline.suggest_texts(out, start, end, s.get("title") or "")
        except Exception as e:
            print("titres:", e)
    if not title:
        title = (sug["titles"] or [pipeline.range_text(out, start, end)[:55].rsplit(" ", 1)[0] + "…"])[0]
    idx = (db.q("SELECT MAX(idx) m FROM clips WHERE source_id=?", (sid,), one=True) or {}).get("m") or 0
    c = {"start": round(start, 2), "end": round(end, 2), "title": title, "titles": sug["titles"],
         "description": sug["description"], "hashtags": sug["hashtags"], "score": None}
    pipeline.insert_clip(sid, idx + 1, c, json.loads(s["opts"]).get("account_id"))
    cid = db.q("SELECT id FROM clips WHERE source_id=? AND idx=?", (sid, idx + 1), one=True)["id"]
    pipeline.queue_rerender(cid)
    return {"id": cid}


@router.post("/api/clips/{cid}/suggest")
def suggest_clip(cid: int):
    c = pipeline.get_clip(cid)
    if not c:
        raise HTTPException(404)
    if not pipeline.gemini_key():
        raise HTTPException(400, "Ajoute une clé Gemini dans Réglages pour proposer des titres.")
    s = _src(c["source_id"])
    try:
        sug = pipeline.suggest_texts(JOBS_DIR / c["source_id"], c["start"], c["end"], s.get("title") or "")
    except Exception as e:
        raise HTTPException(502, f"Gemini indisponible : {str(e)[:150]}")
    old = json.loads(c["title_options"]) if c.get("title_options") else [c["title"]]
    opts = []
    for t in [c["title"]] + sug["titles"] + old:
        if t and t not in opts:
            opts.append(t)
    db.update("clips", cid, title_options=db.dumps(opts[:6]))
    return {**sug, "title_options": opts[:6]}


@router.get("/api/qr")
def qr(text: str):
    import qrcode
    buf = io.BytesIO()
    qrcode.make(text[:500], box_size=8, border=2).save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


# =============== notifications ===============
@router.get("/api/events")
def events(since: int = 0):
    return db.q("SELECT * FROM events WHERE id>? ORDER BY id LIMIT 30", (since,))


@router.get("/api/notify")
def notify_get():
    return {"on": db.get_setting("ntfy_on") == "1", "topic": notify.topic()}


@router.post("/api/notify")
def notify_set(request: Request, body: dict = Body(...)):
    _local_only(request)
    if body.get("regenerate") or not notify.topic():
        notify.new_topic()
    if "on" in body:
        db.set_setting("ntfy_on", "1" if body["on"] else "0")
    return notify_get()


@router.post("/api/notify/test")
def notify_test(request: Request):
    _local_only(request)
    if not notify.topic():
        raise HTTPException(400, "Active d'abord les notifications.")
    notify.test()
    return {"ok": True}


# =============== sons d'intro ===============
@router.get("/api/sfx/{name}")
def sfx_file(name: str):
    import sfx
    p = sfx.path(name)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, media_type="audio/wav")


# =============== mail de la nouvelle adresse (Gmail) ===============
@router.get("/api/mail")
def mail_get(request: Request):
    _local_only(request)
    import mailer
    return mailer.config()


@router.post("/api/mail")
def mail_set(request: Request, body: dict = Body(...)):
    _local_only(request)
    import mailer
    if "address" in body:
        a = str(body["address"]).strip().lower()
        if a and not re.fullmatch(r"[^@\s]+@(gmail|googlemail)\.com", a):
            raise HTTPException(400, "Il faut une adresse Gmail (…@gmail.com).")
        db.set_setting("mail_address", a)
    if body.get("password"):
        db.set_setting("mail_app_password", str(body["password"]).replace(" ", ""))
    if "on" in body:
        db.set_setting("mail_on", "1" if body["on"] else "0")
        db.set_setting("mail_last_url", "")  # renvoie l'adresse actuelle tout de suite
    return mailer.config()


@router.post("/api/mail/test")
def mail_test(request: Request):
    _local_only(request)
    import mailer, tunnel
    url = tunnel.status().get("url") or "http://127.0.0.1:8000"
    try:
        mailer.send(url, test=True)
        n = mailer.cleanup()  # vérifie aussi l'accès IMAP utilisé pour la suppression
    except Exception as e:
        msg = str(e)
        if "Username and Password not accepted" in msg or "AUTHENTICATIONFAILED" in msg or "535" in msg:
            msg = "Gmail refuse la connexion : vérifie l'adresse et le mot de passe d'application (16 lettres)."
        raise HTTPException(400, msg[:200])
    return {"ok": True, "deleted": n}


# =============== statistiques : données de base ===============
def _latest():
    return {r["publication_id"]: r for r in db.q("""
        SELECT s.* FROM stats s JOIN (SELECT publication_id, MAX(fetched_at) m FROM stats GROUP BY publication_id) l
        ON l.publication_id=s.publication_id AND l.m=s.fetched_at""")}


def _pubs(account=0):
    rows = db.q("""SELECT p.*, c.title, c.start, c.end, c.style, a.platform, a.name AS account
                   FROM publications p JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id
                   WHERE p.status='published' AND p.published_at IS NOT NULL""")
    return [r for r in rows if not account or r["account_id"] == account]


def _gain_24h(pub_id):
    snaps = db.q("SELECT fetched_at, views FROM stats WHERE publication_id=? ORDER BY fetched_at", (pub_id,))
    if len(snaps) < 2:
        return None
    last = snaps[-1]
    ref = next((s for s in reversed(snaps) if s["fetched_at"] <= last["fetched_at"] - 20 * 3600), snaps[0])
    if last["fetched_at"] - ref["fetched_at"] < 3600:
        return None
    return (last["views"] or 0) - (ref["views"] or 0)


# =============== planning ===============
@router.get("/api/best-hours")
def best_hours(account: int = 0):
    """Heures de publication qui ont le mieux marché POUR TOI (vues médianes par heure de mise en ligne)."""
    lat = _latest()
    by_h = {}
    pubs = [p for p in _pubs(account) if p["id"] in lat]
    for p in pubs:
        h = datetime.fromtimestamp(p["published_at"]).hour
        by_h.setdefault(h, []).append(lat[p["id"]]["views"] or 0)
    hours = sorted(({"hour": h, "n": len(v), "median": int(statistics.median(v))} for h, v in by_h.items()),
                   key=lambda x: -x["median"])
    return {"enough": len(pubs) >= 5, "n": len(pubs), "hours": hours,
            "suggested": [h["hour"] for h in hours[:3]] if len(pubs) >= 5 else []}


@router.post("/api/sources/{sid}/schedule")
def schedule_source(sid: str, body: dict = Body(...)):
    """Programme tous les clips d'une vidéo : les meilleurs d'abord, N par jour aux heures choisies."""
    _src(sid)
    acc = db.q("SELECT * FROM accounts WHERE id=?", (body.get("account_id"),), one=True)
    if not acc:
        raise HTTPException(400, "Choisis un compte.")
    hours = sorted({int(h) for h in body.get("hours") or [18] if 0 <= int(h) <= 23})
    per_day = max(1, min(int(body.get("per_day", 1)), len(hours) if hours else 1))
    hours = hours[:per_day] if len(hours) >= per_day else hours
    day = datetime.fromisoformat(body.get("start") or datetime.now().strftime("%Y-%m-%d"))
    clips = db.q("SELECT * FROM clips WHERE source_id=? ORDER BY COALESCE(score,0) DESC, idx", (sid,))
    if body.get("skip_published", True):
        done = {r["clip_id"] for r in db.q("SELECT clip_id FROM publications WHERE account_id=? AND status IN "
                                           "('published','scheduled','uploading','draft_sent')", (acc["id"],))}
        clips = [c for c in clips if c["id"] not in done]
    slots, d = [], day
    while len(slots) < len(clips):
        for h in hours:
            t = d.replace(hour=h, minute=0, second=0, microsecond=0)
            if t.timestamp() > time.time() + 300:
                slots.append(t)
        d += timedelta(days=1)
        if d - day > timedelta(days=365):
            break
    made = []
    for c, t in zip(clips, slots):
        pid = db.x("""INSERT INTO publications(clip_id,account_id,status,mode,privacy,scheduled_at,created_at)
                      VALUES(?,?,?,?,?,?,?)""", (c["id"], acc["id"], "scheduled", body.get("mode") or "inbox",
                                                 body.get("privacy"), t.timestamp(), db.now()))
        made.append({"id": pid, "clip_id": c["id"], "at": t.isoformat()})
    return {"count": len(made), "items": made}


@router.patch("/api/publications/{pid}")
def move_publication(pid: int, body: dict = Body(...)):
    p = db.q("SELECT * FROM publications WHERE id=?", (pid,), one=True)
    if not p or p["status"] != "scheduled":
        raise HTTPException(400, "Seule une publication programmée peut être déplacée.")
    t = datetime.fromisoformat(body["when"]).timestamp()
    if t < time.time():
        raise HTTPException(400, "Choisis une date à venir.")
    db.update("publications", pid, scheduled_at=t)
    return {"ok": True}


# =============== statistiques utiles ===============
def _bucket_dur(d):
    return "< 30 s" if d < 30 else "30–45 s" if d < 45 else "45–60 s" if d < 60 else "> 60 s"


@router.get("/api/insights")
def insights(account: int = 0):
    lat = _latest()
    pubs = [p for p in _pubs(account) if p["id"] in lat]
    groups = {"Durée": {}, "Montage": {}, "Titre": {}, "Heure de mise en ligne": {}}
    lv = {"off": "Aucun", "light": "Léger", "normal": "Normal", "dynamic": "Dynamique"}
    for p in pubs:
        v = lat[p["id"]]["views"] or 0
        groups["Durée"].setdefault(_bucket_dur(p["end"] - p["start"]), []).append(v)
        m = styles.effective(p["style"]).get("montage", {}).get("level", "off")
        groups["Montage"].setdefault(lv.get(m, m), []).append(v)
        t = p["title"] or ""
        kind = "Question" if "?" in t else ("Avec emoji" if re.search(r"[\U0001F300-\U0001FAFF]", t) else "Affirmation")
        groups["Titre"].setdefault(kind, []).append(v)
        h = datetime.fromtimestamp(p["published_at"]).hour
        groups["Heure de mise en ligne"].setdefault(f"{h // 3 * 3:02d} h – {h // 3 * 3 + 3:02d} h", []).append(v)
    out = []
    for name, g in groups.items():
        rows = sorted(({"label": k, "n": len(v), "median": int(statistics.median(v))} for k, v in g.items()),
                      key=lambda r: -r["median"])
        out.append({"name": name, "rows": rows})
    gains = [(p, _gain_24h(p["id"])) for p in pubs]
    gains = [(p, g) for p, g in gains if g is not None]
    med = statistics.median([g for _, g in gains]) if gains else 0
    trending = [{"clip_id": p["clip_id"], "title": p["title"], "account": p["account"], "platform": p["platform"],
                 "gain": g, "url": p["url"]} for p, g in gains if g >= max(500, 2 * med)]
    return {"enough": len(pubs) >= 5, "n": len(pubs), "groups": out,
            "trending": sorted(trending, key=lambda t: -t["gain"])[:10]}


def _title_kind(t):
    t = t or ""
    return "Question" if "?" in t else ("Avec emoji" if re.search(r"[\U0001F300-\U0001FAFF]", t) else "Affirmation")


def account_profile(acc_id):
    """Ce qui marche sur un compte : vues médianes, meilleure durée, type de titre et créneau (min. 2 clips par case)."""
    lat = _latest()
    pubs = [p for p in _pubs(acc_id) if p["id"] in lat]
    views = [lat[p["id"]]["views"] or 0 for p in pubs]
    likes = [lat[p["id"]]["likes"] or 0 for p in pubs]

    def best(keyf):
        g = {}
        for p in pubs:
            g.setdefault(keyf(p), []).append(lat[p["id"]]["views"] or 0)
        rows = [(k, statistics.median(v), len(v)) for k, v in g.items() if len(v) >= 2]
        return max(rows, key=lambda r: r[1]) if len(rows) >= 2 else None

    def hour(p):
        h = datetime.fromtimestamp(p["published_at"]).hour
        return f"{h // 3 * 3:02d} h – {h // 3 * 3 + 3:02d} h"
    top = sorted(pubs, key=lambda p: -(lat[p["id"]]["views"] or 0))[:5]
    return {"n": len(pubs), "median": int(statistics.median(views)) if views else 0, "total": sum(views),
            "like_rate": round(100 * sum(likes) / sum(views), 1) if sum(views) else None,
            "duration": best(lambda p: _bucket_dur(p["end"] - p["start"])),
            "title": best(lambda p: _title_kind(p["title"])),
            "hour": best(hour),
            "top": [{"title": p["title"], "views": lat[p["id"]]["views"] or 0, "clip_id": p["clip_id"]} for p in top]}


@router.get("/api/insights/accounts")
def insights_accounts():
    out = []
    for a in db.q("SELECT id, name, platform FROM accounts ORDER BY platform, name"):
        pr = account_profile(a["id"])
        for k in ("duration", "title", "hour"):
            pr[k] = {"label": pr[k][0], "median": int(pr[k][1]), "n": pr[k][2]} if pr[k] else None
        out.append(dict(a, **pr))
    return out


def account_hint(acc_id):
    """Pour Gemini : ce qui a le mieux marché sur le compte où les clips seront publiés."""
    if not acc_id:
        return ""
    a = db.q("SELECT name, platform FROM accounts WHERE id=?", (acc_id,), one=True)
    pr = account_profile(acc_id)
    if not a or pr["n"] < 3:
        return ""
    lines = [f"\nCes clips sont pour le compte {a['name']} ({a['platform']}). Ce qui y marche le mieux d'après ses {pr['n']} clips :"]
    if pr["duration"]:
        lines.append(f"- durée {pr['duration'][0]} ({int(pr['duration'][1])} vues médianes) : vise cette durée quand le moment s'y prête ;")
    if pr["title"]:
        lines.append(f"- titres de type « {pr['title'][0]} » ({int(pr['title'][1])} vues médianes) ;")
    if pr["top"]:
        lines.append("- ses meilleurs titres : " + " | ".join(f"{t['title']} ({t['views']} vues)" for t in pr["top"][:4]))
    return "\n".join(lines) + "\n"


@router.get("/api/clips/{cid}/history")
def clip_history(cid: int):
    rows = db.q("""SELECT s.fetched_at, s.views, s.publication_id FROM stats s JOIN publications p ON p.id=s.publication_id
                   WHERE p.clip_id=? ORDER BY s.fetched_at""", (cid,))
    last, out = {}, []
    for r in rows:
        last[r["publication_id"]] = r["views"] or 0
        out.append({"t": r["fetched_at"], "views": sum(last.values())})
    return out


def check_trends():
    """Après chaque relevé : prévient (une seule fois) quand un clip décolle."""
    try:
        seen = set(json.loads(db.get_setting("trend_notified") or "[]"))
        for t in insights()["trending"]:
            key = f"{t['clip_id']}:{t['account']}"
            if key in seen:
                continue
            seen.add(key)
            notify.send("trend", "Un clip décolle 🚀", f"{t['title'][:80]} : +{t['gain']:,} vues en 24 h ({t['account']})".replace(",", " "),
                        f"#/bibliotheque?clip={t['clip_id']}", "rocket")
        db.set_setting("trend_notified", json.dumps(sorted(seen)[-300:]))
    except Exception as e:
        print("tendances:", e)


@router.get("/api/export/stats.csv")
def export_stats():
    lat = _latest()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Clip", "Compte", "Plateforme", "Publié le", "Lien", "Vues", "Likes", "Commentaires", "Partages"])
    for p in db.q("""SELECT p.*, c.title, a.name AS account, a.platform FROM publications p JOIN clips c ON c.id=p.clip_id
                     JOIN accounts a ON a.id=p.account_id ORDER BY p.published_at DESC"""):
        s = lat.get(p["id"]) or {}
        w.writerow([p["title"], p["account"], p["platform"],
                    datetime.fromtimestamp(p["published_at"]).strftime("%d/%m/%Y %H:%M") if p["published_at"] else "",
                    p["url"] or "", s.get("views", ""), s.get("likes", ""), s.get("comments", ""), s.get("shares", "")])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="clipmaker-stats.csv"'})


# =============== espace disque ===============
def _size(p: Path):
    try:
        return p.stat().st_size if p.is_file() else sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    except Exception:
        return 0


@router.get("/api/storage")
def storage():
    rows = []
    for s in db.q("SELECT id, filename, title, created_at, status, source_deleted FROM sources ORDER BY created_at DESC"):
        d = JOBS_DIR / s["id"]
        src = _source_file(s["id"])
        clips = sum(_size(f) for f in d.glob("clip*.mp4"))
        total = _size(d)
        rows.append({"id": s["id"], "name": s["title"] or Path(s["filename"] or "").stem, "created_at": s["created_at"],
                     "status": s["status"], "source_deleted": bool(s["source_deleted"]),
                     "source": _size(src) if src else 0, "clips": clips, "other": max(0, total - clips - (_size(src) if src else 0)),
                     "total": total})
    du = shutil.disk_usage(JOBS_DIR)
    return {"total": _size(JOBS_DIR), "disk_free": du.free, "disk_total": du.total, "sources": rows,
            "auto_days": int(db.get_setting("auto_clean_days") or 0),
            "backups": _size(BACKUPS) if BACKUPS.exists() else 0}


def purge_source(sid):
    """Supprime la vidéo d'origine (gros fichier) en gardant les clips, la transcription et le son."""
    for p in (JOBS_DIR / sid).glob("source.*"):
        p.unlink(missing_ok=True)
    db.update("sources", sid, source_deleted="1")


@router.post("/api/sources/{sid}/purge")
def purge(sid: str, request: Request):
    _local_only(request)
    s = _src(sid)
    if s["status"] in ("queued", "running"):
        raise HTTPException(400, "Attends la fin du traitement.")
    if db.q("SELECT id FROM clips WHERE source_id=? AND rendering=1", (sid,)):
        raise HTTPException(400, "Un rendu est en cours pour cette vidéo.")
    purge_source(sid)
    return {"ok": True}


@router.post("/api/storage/auto")
def storage_auto(request: Request, body: dict = Body(...)):
    _local_only(request)
    db.set_setting("auto_clean_days", str(max(0, int(body.get("days") or 0))))
    return {"ok": True}


def auto_clean():
    days = int(db.get_setting("auto_clean_days") or 0)
    if not days:
        return
    limit = time.time() - days * 86400
    for s in db.q("SELECT id FROM sources WHERE status IN ('done','error') AND created_at<? "
                  "AND (source_deleted IS NULL OR source_deleted='')", (limit,)):
        if not db.q("SELECT id FROM clips WHERE source_id=? AND rendering=1", (s["id"],)):
            purge_source(s["id"])


# =============== export ===============
def _legend(c):
    import extras
    return extras.caption(c)


def _zip_source(z: zipfile.ZipFile, sid, prefix=""):
    s = _src(sid)
    rows = db.q("SELECT * FROM clips WHERE source_id=? ORDER BY idx", (sid,))
    lines = []
    for c in rows:
        f = JOBS_DIR / sid / c["file"]
        safe = re.sub(r'[\\/:*?"<>|]+', "", c["title"])[:60].strip() or f"clip{c['idx']}"
        if f.exists():
            z.write(f, f"{prefix}{c['idx']:02d} - {safe}.mp4")
        lines.append(f"===== Clip {c['idx']} ({pipeline_dur(c)}) =====\n{_legend(c)}\n")
    z.writestr(f"{prefix}legendes.txt", "﻿" + f"{s.get('title') or s['filename']}\n\n" + "\n".join(lines))


def pipeline_dur(c):
    d = int(round(c["end"] - c["start"]))
    return f"{d // 60}:{d % 60:02d}"


def _zip_response(build, name):
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    tmp.close()
    with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_STORED) as z:  # les mp4 ne se compressent pas
        build(z)
    return FileResponse(tmp.name, media_type="application/zip", filename=name,
                        background=BackgroundTask(lambda: Path(tmp.name).unlink(missing_ok=True)))


@router.get("/api/export/source/{sid}")
def export_source(sid: str):
    s = _src(sid)
    name = re.sub(r'[\\/:*?"<>|]+', "", s.get("title") or Path(s["filename"] or "").stem)[:60].strip() or sid
    return _zip_response(lambda z: _zip_source(z, sid), f"{name}.zip")


@router.get("/api/export/all")
def export_all():
    def build(z):
        for s in db.q("SELECT id, title, filename FROM sources ORDER BY created_at"):
            name = re.sub(r'[\\/:*?"<>|]+', "", s["title"] or Path(s["filename"] or "").stem)[:50].strip() or s["id"]
            _zip_source(z, s["id"], f"{name}/")
    return _zip_response(build, f"clipmaker-{datetime.now():%Y-%m-%d}.zip")


# =============== sauvegarde ===============
def make_backup(tag="manuelle"):
    BACKUPS.mkdir(exist_ok=True)
    dest = BACKUPS / f"clipmaker-{datetime.now():%Y-%m-%d_%H%M}-{tag}.db"
    src = sqlite3.connect(db.DB_PATH)
    dst = sqlite3.connect(dest)
    with dst:
        src.backup(dst)  # copie cohérente même si l'app écrit en même temps
    src.close(); dst.close()
    autos = sorted(BACKUPS.glob("clipmaker-*-auto.db"))
    for old in autos[:-7]:  # on garde 7 sauvegardes automatiques
        old.unlink(missing_ok=True)
    return dest


@router.get("/api/backups")
def list_backups(request: Request):
    _local_only(request)
    files = sorted(BACKUPS.glob("*.db"), reverse=True) if BACKUPS.exists() else []
    return [{"name": f.name, "size": f.stat().st_size, "t": f.stat().st_mtime} for f in files]


@router.post("/api/backups")
def create_backup(request: Request):
    _local_only(request)
    return {"name": make_backup().name}


@router.get("/api/backups/{name}")
def get_backup(name: str, request: Request):
    _local_only(request)
    f = (BACKUPS / name).resolve()
    if BACKUPS.resolve() not in f.parents or f.suffix != ".db" or not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="application/octet-stream", filename=name)


# =============== tâches quotidiennes (appelées par le planificateur) ===============
def daily():
    # mémorisé dans la base : un redémarrage ne déclenche pas une sauvegarde de plus
    if time.time() - float(db.get_setting("last_daily") or 0) < 86400:
        return
    db.set_setting("last_daily", str(time.time()))
    try:
        make_backup("auto")
    except Exception as e:
        print("sauvegarde:", e)
    try:
        auto_clean()
    except Exception as e:
        print("nettoyage:", e)
