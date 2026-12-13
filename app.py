"""ClipMaker : serveur local (API + dashboard)."""
import json, re, secrets, shutil, threading, time, uuid
from datetime import datetime, timedelta
from pathlib import Path

import io
from fastapi import Body, FastAPI, HTTPException, Request
from urllib.parse import quote

from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

import auth, db, mailer, meta_api, pipeline, platforms, styles, tunnel

ROOT = Path(__file__).parent
JOBS_DIR = pipeline.JOBS_DIR
db.init()
app = FastAPI(title="ClipMaker")
# pages, scripts et réponses JSON compressés : 3 à 5 fois moins lourds à distance (les vidéos ne sont pas touchées)
from fastapi.middleware.gzip import GZipMiddleware


class _TextGZip(GZipMiddleware):
    """Ne compresse jamais les vidéos, images ni fichiers : la lecture et l'avance rapide (Range) restent intactes."""
    async def __call__(self, scope, receive, send):
        p = scope.get("path", "") if scope["type"] == "http" else ""
        if p.startswith(("/files/", "/api/studio/file", "/api/export")) or re.search(r"/(media|strip|wave|thumb|preview)\b", p):
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


app.add_middleware(_TextGZip, minimum_size=1000)
_oauth_states: dict[str, str] = {}

# ---------- accès à distance : mot de passe obligatoire hors du PC ----------
OPEN_PATHS = {"/login", "/api/login", "/conditions.html", "/confidentialite.html"}  # pages légales publiques
# Comptes (identifiants YouTube/TikTok masqués, connexion, déconnexion) : accessibles à distance.
LOCAL_ONLY = ("/api/tunnel", "/api/password", "/api/styles/default", "/api/backups", "/api/storage/auto", "/api/ia/settings")


@app.middleware("http")
async def guard(request: Request, call_next):
    if auth.is_remote(request):
        p = request.url.path
        # fichiers de vérification de propriété (TikTok « URL properties », Meta…) : publics
        if p not in OPEN_PATHS and not re.fullmatch(r"/(tiktok|facebook|google)[\w-]*\.(txt|html)", p):
            if not auth.valid_token(request.cookies.get(auth.COOKIE)):
                if p.startswith(("/api/", "/files/")):
                    return JSONResponse({"detail": "Connexion requise."}, status_code=401)
                return FileResponse(ROOT / "static" / "login.html", headers={"Cache-Control": "no-store"})
            if p.startswith(LOCAL_ONLY):  # réglages, tunnel, mot de passe, comptes : uniquement depuis le PC
                return JSONResponse({"detail": "Réservé au PC où tourne ClipMaker."}, status_code=403)
    resp = await call_next(request)
    if request.url.path in ("/", "/index.html", "/app.js", "/features.js", "/app.css", "/login.html", "/ia.js"):
        resp.headers["Cache-Control"] = "no-cache"  # toujours revérifier : plus de vieille version après une mise à jour
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp


@app.post("/api/login")
def login(request: Request, body: dict = Body(...)):
    ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")
    if auth.throttled(ip):
        raise HTTPException(429, "Trop d'essais. Réessaie dans 10 minutes.")
    if not auth.check_password(str(body.get("password", ""))):
        auth.fail(ip)
        raise HTTPException(401, "Mot de passe incorrect.")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.COOKIE, auth.make_token(), max_age=auth.MAX_AGE, httponly=True, samesite="lax",
                    secure=request.headers.get("x-forwarded-proto") == "https")
    return resp


@app.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE)
    return resp


@app.get("/api/tunnel")
def tunnel_status(request: Request):
    return {**tunnel.status(), "has_password": auth.has_password(), "auto": db.get_setting("tunnel_auto") == "1"}


@app.post("/api/password")
def set_password(body: dict = Body(...)):
    pw = str(body.get("password", ""))
    if len(pw) < 8:
        raise HTTPException(400, "8 caractères minimum.")
    auth.set_password(pw)
    return {"ok": True}


@app.post("/api/tunnel/start")
def tunnel_start():
    if not auth.has_password():
        raise HTTPException(400, "Définis d'abord un mot de passe.")
    st = tunnel.start()
    if st["status"] != "running":
        raise HTTPException(500, st.get("error") or "Le tunnel n'a pas pu démarrer. Vérifie ta connexion internet.")
    return st


@app.post("/api/tunnel/stop")
def tunnel_stop():
    return tunnel.stop()


@app.post("/api/tunnel/auto")
def tunnel_auto(body: dict = Body(...)):
    db.set_setting("tunnel_auto", "1" if body.get("on") else "0")
    return {"ok": True}


@app.get("/api/tunnel/qr.png")
def tunnel_qr():
    st = tunnel.status()
    if not st["url"]:
        raise HTTPException(404)
    import qrcode
    buf = io.BytesIO()
    qrcode.make(st["url"], box_size=8, border=2).save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


def bg(fn, *a):
    threading.Thread(target=fn, args=a, daemon=True).start()


CATCHUP_GAP = 2 * 3600       # rattrapage (PC éteint à l'heure prévue) : un post toutes les 2 h au plus
CATCHUP_PER_DAY = 4
CATCHUP_MAX_AGE = 7 * 86400  # au-delà d'une semaine de retard, le post est abandonné (la nouvelle semaine a pris le relais)


def _due_publications():
    """Posts programmés par ClipMaker (Instagram surtout : pas de programmation possible chez Meta).
    À l'heure : publiés. Ratés parce que le PC était éteint : rattrapés comme YouTube, dans l'ordre
    (le plus ancien d'abord, même ordre que TikTok), un toutes les 2 h, 4 par jour, jamais en rafale."""
    now = db.now()
    late = []
    for p in db.q("SELECT id, scheduled_at FROM publications WHERE status='scheduled' AND scheduled_at<=? ORDER BY scheduled_at", (now,)):
        delay = now - (p["scheduled_at"] or now)
        if delay <= 2 * 3600:
            db.update("publications", p["id"], status="uploading")
            bg(platforms.publish, p["id"])
        elif delay > CATCHUP_MAX_AGE:
            db.update("publications", p["id"], status="failed", error="PC éteint à l'heure prévue, trop ancien pour être rattrapé")
        else:
            late.append(p)
    if not late:
        return
    from datetime import date
    today = date.today().isoformat()
    try:
        st = json.loads(db.get_setting("catchup") or "{}")
    except Exception:
        st = {}
    n = st.get("n", 0) if st.get("day") == today else 0
    if n >= CATCHUP_PER_DAY or now - float(st.get("at", 0)) < CATCHUP_GAP:
        return
    if db.q("SELECT 1 FROM publications WHERE status='scheduled' AND scheduled_at BETWEEN ? AND ?", (now, now + 3600), one=True):
        return  # un post prévu dans l'heure : le rattrapage attend (pas deux posts collés)
    p = late[0]
    db.set_setting("catchup", json.dumps({"day": today, "n": n + 1, "at": now}))
    db.update("publications", p["id"], status="uploading")
    bg(platforms.publish, p["id"])


# ---------- planificateur : publications programmées + stats ----------
def scheduler():
    last_sync = 0.0
    while True:
        try:
            _due_publications()
            if db.q("SELECT id FROM accounts LIMIT 1") and time.time() - last_sync > 1800:
                last_sync = time.time()
                platforms.sync_all()
                features.check_trends()
            features.daily()  # sauvegarde automatique + nettoyage des vidéos d'origine anciennes
            mailer.tick(tunnel.status().get("url"))  # mail de la nouvelle adresse + suppression après 24 h
            trends_api.trends.tick()  # page Tendances : relevé des chaînes suivies toutes les 3 h
            extras.tick()  # alertes téléphone (paliers de vues, sorties YouTube, TikTok Studio) + bilan du lundi
            # news.tick()  # page Actu : flux RSS relus toutes les heures, brouillons de posts à valider
            autopost.tick()  # file TikTok Studio : les 3 meilleurs clips de chaque vidéo, un envoi à la fois
            # reels.tick()  # reels Facebook : toujours 7 jours programmés, 3 par jour
            autoclips.tick()  # clips TikTok/YouTube/Instagram : une vidéo rattachée à chacun des 7 prochains jours
            # fbthemes.tick()  # Pages Facebook à thème (podcasts…) : 3 reels par jour, 3 jours d'avance
            viral.tick()  # clipping auto du thème choisi (onglet « Thème / IA »), s'il est allumé
            pipeline.retitle_tick()  # clips au titre provisoire (Gemini indisponible) : vrai titre avant publication
            # aistudio.tick()  # Studio IA : reels IA programmés sur Facebook dès qu'ils sont prêts + pilote IA Facebook
            # physvid.tick()  # vidéos satisfaisantes (jeux de physique, en anglais) : rendu auto + TikTok / Insta / Shorts
        except Exception as e:
            print("scheduler:", e)
        time.sleep(30)


@app.on_event("startup")
def _start():
    # reprise : vidéos et rendus interrompus sont relancés là où ils s'étaient arrêtés
    pipeline.resume_all()
    # un envoi coupé en plein milieu a pu aboutir côté plateforme : on ne le renvoie pas tout seul (doublon)
    db.x("UPDATE publications SET status='failed', error='Interrompu par un redémarrage : vérifie sur la plateforme "
         "avant de réessayer.' WHERE status='uploading'")
    for p in UPLOADS.glob("*.part"):  # envois abandonnés
        if time.time() - p.stat().st_mtime > 86400:
            p.unlink(missing_ok=True)
    if db.get_setting("tunnel_auto") == "1" and auth.has_password() and tunnel.available():
        bg(tunnel.start)
    bg(scheduler)


@app.on_event("shutdown")
def _stop():
    tunnel.stop()


# ---------- état général ----------
def public_account(a):
    return {k: a[k] for k in ("id", "platform", "name", "handle", "avatar", "followers", "error", "created_at")}


@app.get("/api/state")
def state(request: Request):
    return {
        "remote": auth.is_remote(request),
        "accounts": [public_account(a) for a in db.q("SELECT * FROM accounts ORDER BY created_at")],
        "configured": {"youtube": platforms.configured("youtube"), "tiktok": platforms.configured("tiktok"),
                       "meta": platforms.configured("meta"),
                       "gemini": bool(pipeline.gemini_key())},
        "running": db.q("SELECT id, COALESCE(title, filename) AS filename, stage, progress FROM sources "
                        "WHERE status IN ('queued','running')"),
        "events_last": (db.q("SELECT MAX(id) m FROM events", one=True) or {}).get("m") or 0,
        "last_sync": float(db.get_setting("last_sync", "0") or 0),
        "redirects": {"youtube": platforms.redirect_uri("youtube"), "tiktok": platforms.redirect_uri("tiktok"),
                      "meta": meta_api.redirect_uri()},
    }


# ---------- sources ----------
def _new_source(filename, opts, move_from=None, url=None):
    sid = uuid.uuid4().hex[:10]
    d = JOBS_DIR / sid
    d.mkdir()
    dest = d / ("source" + (Path(filename or "v.mp4").suffix or ".mp4"))
    raw = dict(opts)
    if move_from:
        shutil.move(str(move_from), dest)
    opts = {"n": max(1, min(int(opts.get("n", 3)), 20)), "dmin": int(opts.get("dmin", 20)),
            "dmax": max(int(opts.get("dmax", 60)), int(opts.get("dmin", 20)) + 5), "mode": opts.get("mode", "fit"),
            "lang": opts.get("lang") or None,
            "account_id": int(opts["account_id"]) if opts.get("account_id") else None,
            "reels": bool(opts.get("reels")), "autoclips": bool(opts.get("autoclips")),
            "fixed": [[float(x) for x in f[:3]] for f in (opts.get("fixed") or [])][:6] or None,
            "angle": str(opts.get("angle") or "")[:3000] or None,
            # compilation Twitch de plusieurs streamers : crédit de chaque moment [début, fin, nom, lien]
            "credits": [[float(c[0]), float(c[1]), str(c[2])[:60], str(c[3])[:200]] for c in (opts.get("credits") or [])][:10] or None,
            "auto_tiktok": str(opts.get("auto_tiktok", "1")) not in ("0", "false", "False", "")}
    # thème (GTA 6) : hashtags imposés, question en fin de légende, hashtag du streamer par clip
    for k in ("tags", "questions", "clip_tags"):
        if raw.get(k):
            opts[k] = raw[k]
    db.x("INSERT INTO sources(id,filename,status,stage,progress,opts,created_at,url) VALUES(?,?,?,?,?,?,?,?)",
         (sid, filename, "queued", "En attente", 0, db.dumps(opts), db.now(), url))
    try:  # script du jour : « demain » (par défaut), « aujourd'hui » ou rien, et les comptes cochés
        if raw.get("auto_day"):
            ids = raw.get("auto_accounts") or []
            if isinstance(ids, str):
                ids = [i for i in ids.split(",") if i.strip()]
            autopost.set_plan(sid, str(raw["auto_day"]), ids)
    except Exception as e:
        print("script du jour:", e)
    pipeline.enqueue_source(sid)
    return sid


# Envoi par morceaux : le tunnel Cloudflare gratuit refuse les requêtes de plus de 100 Mo,
# donc le navigateur découpe la vidéo en morceaux de 32 Mo (marche aussi en local).
UPLOADS = JOBS_DIR / "_uploads"
UPLOADS.mkdir(exist_ok=True)


def _part(uid: str) -> Path:
    if not uid.isalnum():
        raise HTTPException(400)
    return UPLOADS / f"{uid}.part"


@app.post("/api/uploads")
def upload_init():
    uid = uuid.uuid4().hex
    _part(uid).write_bytes(b"")
    return {"id": uid}


@app.put("/api/uploads/{uid}")
async def upload_chunk(uid: str, offset: int, request: Request):
    p = _part(uid)
    if not p.exists():
        raise HTTPException(404, "Envoi introuvable.")
    if p.stat().st_size != offset:  # le navigateur reprend là où le serveur en est
        raise HTTPException(409, str(p.stat().st_size))
    with open(p, "ab") as f:
        async for chunk in request.stream():
            f.write(chunk)
    return {"size": p.stat().st_size}


@app.post("/api/uploads/{uid}/finish")
def upload_finish(uid: str, body: dict = Body(...)):
    p = _part(uid)
    if not p.exists() or p.stat().st_size == 0:
        raise HTTPException(400, "Fichier vide.")
    return {"id": _new_source(body.get("filename"), body, move_from=p)}


def _source_out(s):
    s["people"] = json.loads(s["people"]) if s.get("people") else []
    s["thumb_url"] = f"/files/{s['id']}/{s['thumb']}?v={int(s.get('created_at') or 0)}_{int(_thumb_mtime(s))}" if s.get("thumb") else None
    s["name"] = s.get("title") or Path(s["filename"] or "").stem
    return s


def _thumb_mtime(s):
    try:
        return (JOBS_DIR / s["id"] / s["thumb"]).stat().st_mtime
    except Exception:
        return 0


@app.get("/api/sources")
def list_sources():
    rows = db.q("""SELECT s.*, (SELECT COUNT(*) FROM clips c WHERE c.source_id=s.id) AS clips
                   FROM sources s ORDER BY created_at DESC""")
    return [_source_out(s) for s in rows]


@app.patch("/api/sources/{sid}")
def edit_source(sid: str, body: dict = Body(...)):
    if not db.q("SELECT id FROM sources WHERE id=?", (sid,), one=True):
        raise HTTPException(404)
    f = {}
    if "title" in body:
        f["title"] = str(body["title"]).strip()[:200]
    if "creator" in body:
        f["creator"] = (str(body["creator"]).strip()[:80] or None)
    if "people" in body:
        ppl = body["people"]
        if isinstance(ppl, str):
            ppl = ppl.split(",")
        seen, out = set(), []
        for p in ppl:
            p = " ".join(str(p).split())[:40]
            if p and p.lower() not in seen:
                seen.add(p.lower()); out.append(p)
        f["people"] = db.dumps(out[:30])
    db.update("sources", sid, **f)
    return {"ok": True}


@app.post("/api/sources/{sid}/analyze")
def reanalyze_source(sid: str):
    """Relit le nom du fichier, les métadonnées et la transcription pour remplir (ou compléter) les infos."""
    row = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
    if not row:
        raise HTTPException(404)
    db.update("sources", sid, title=None, creator=None, people=None)  # repart de zéro
    pipeline.meta.analyze(pipeline.FFMPEG, sid, JOBS_DIR)
    return _source_out(db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True))


@app.put("/api/sources/{sid}/thumb")
async def set_thumb(sid: str, request: Request):
    if not db.q("SELECT id FROM sources WHERE id=?", (sid,), one=True):
        raise HTTPException(404)
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(await request.body())).convert("RGB")
    except Exception:
        raise HTTPException(400, "Image illisible (JPG ou PNG).")
    img.thumbnail((960, 960))
    img.save(JOBS_DIR / sid / "thumb.jpg", "JPEG", quality=88)
    db.update("sources", sid, thumb="thumb.jpg")
    return {"ok": True}


@app.get("/api/sources/{sid}")
def get_source(sid: str):
    s = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
    if not s:
        raise HTTPException(404)
    s["clips"] = clips(source=sid)
    return _source_out(s)


@app.post("/api/sources/{sid}/pause")
def pause_source(sid: str):
    src = db.q("SELECT status FROM sources WHERE id=?", (sid,), one=True)
    if not src:
        raise HTTPException(404)
    if src["status"] == "running":  # s'arrête à la prochaine étape (quelques secondes, ou la fin du clip en cours)
        pipeline.PAUSED.add(sid)
        db.update("sources", sid, stage="Mise en pause…")
    elif src["status"] == "queued":
        db.update("sources", sid, status="paused", stage="En pause")
    return {"ok": True}


@app.post("/api/sources/{sid}/resume")
def resume_source(sid: str):
    src = db.q("SELECT status FROM sources WHERE id=?", (sid,), one=True)
    if not src or src["status"] != "paused":
        raise HTTPException(400, "Cette vidéo n'est pas en pause.")
    pipeline.enqueue_source(sid)  # reprend là où elle s'était arrêtée (transcription sauvegardée)
    return {"ok": True}


@app.delete("/api/sources/{sid}")
def delete_source(sid: str):
    src = db.q("SELECT status FROM sources WHERE id=?", (sid,), one=True)
    if src and src["status"] == "running":
        # en plein traitement : il s'arrête à la prochaine étape (quelques secondes, ou la fin du clip en cours)
        # puis efface lui-même la vidéo et ses fichiers
        pipeline.CANCELLED.add(sid)
        db.update("sources", sid, stage="Suppression…")
        for c in db.q("SELECT id FROM clips WHERE source_id=?", (sid,)):
            delete_clip(c["id"])
        return {"ok": True, "cancelling": True}
    for c in db.q("SELECT id FROM clips WHERE source_id=?", (sid,)):
        delete_clip(c["id"])
    db.x("DELETE FROM sources WHERE id=?", (sid,))
    shutil.rmtree(JOBS_DIR / sid, ignore_errors=True)
    return {"ok": True}


# ---------- clips ----------
def latest_stats():
    return {r["publication_id"]: r for r in db.q("""
        SELECT s.* FROM stats s JOIN (SELECT publication_id, MAX(fetched_at) m FROM stats GROUP BY publication_id) l
        ON l.publication_id=s.publication_id AND l.m=s.fetched_at""")}


@app.get("/api/clips")
def clips(source: str = "", account: int = 0):
    sql, args = "SELECT * FROM clips WHERE 1=1", []
    if source:
        sql += " AND source_id=?"; args.append(source)
    if account:
        sql += " AND (account_id=? OR id IN (SELECT clip_id FROM publications WHERE account_id=?))"; args += [account, account]
    rows = db.q(sql + " ORDER BY created_at DESC, idx", args)
    pubs = db.q("SELECT * FROM publications ORDER BY created_at")
    st = latest_stats()
    for c in rows:
        c["url"] = f"/files/{c['source_id']}/{c['file']}?v={int(c['updated_at'] or 0)}"
        c["thumb_url"] = f"/files/{c['source_id']}/{c['thumb']}?v={int(c['updated_at'] or 0)}" if c["thumb"] else None
        c["publications"] = [p for p in pubs if p["clip_id"] == c["id"]]
        c["style_effective"] = styles.effective(c["style"])
        c["style"] = json.loads(c["style"]) if c["style"] else None
        c["title_options"] = json.loads(c["title_options"]) if c.get("title_options") else [c["title"]]
        c["extras"] = json.loads(c["extras"]) if c.get("extras") else {}
        tot ={"views": 0, "likes": 0, "comments": 0, "shares": 0}
        has = False
        for p in c["publications"]:
            s = st.get(p["id"])
            if s:
                has = True
                for k in tot:
                    tot[k] += s[k] or 0
        c["stats"] = tot if has else None
    return rows


@app.patch("/api/clips/{cid}")
def edit_clip(cid: int, body: dict = Body(...)):
    c = db.q("SELECT * FROM clips WHERE id=?", (cid,), one=True)
    if not c:
        raise HTTPException(404)
    fields = {k: body[k] for k in ("title", "description", "hashtags", "account_id") if k in body}
    rerender = "title" in fields and fields["title"] != c["title"]
    if "title_options" in body:
        fields["title_options"] = db.dumps([str(t) for t in body["title_options"] if t][:6])
    if "start" in body or "end" in body:  # ajustement du découpage
        s, e = float(body.get("start", c["start"])), float(body.get("end", c["end"]))
        src = db.q("SELECT duration, source_deleted FROM sources WHERE id=?", (c["source_id"],), one=True) or {}
        if src.get("source_deleted"):
            raise HTTPException(400, "La vidéo d'origine a été supprimée : le découpage ne peut plus changer.")
        if s < 0 or e - s < 3 or e - s > 180 or (src.get("duration") and e > src["duration"] + 0.5):
            raise HTTPException(400, "Découpage invalide (entre 3 s et 3 min, dans la vidéo).")
        if abs(s - c["start"]) > 0.01 or abs(e - c["end"]) > 0.01:
            fields.update(start=round(s, 2), end=round(e, 2))
            rerender = True
    if "style" in body:
        new = db.dumps(body["style"]) if body["style"] else None
        rerender = rerender or new != c["style"]
        fields["style"] = new
    fields["updated_at"] = db.now()
    db.update("clips", cid, **fields)
    if rerender:
        pipeline.queue_rerender(cid)
    return {"ok": True, "rendering": rerender}


@app.get("/api/clips/{cid}/montage")
def montage_plan(cid: int, level: str = "light"):
    """Moments où le montage ajoute un zoom (pour la frise de l'éditeur)."""
    c = pipeline.get_clip(cid)
    if not c:
        raise HTTPException(404)
    out = JOBS_DIR / c["source_id"]
    words = pipeline.clip_words(out, c["start"], c["end"])
    p = pipeline.montage.plan(out, c["start"], c["end"], words, level)
    return {"dur": c["end"] - c["start"], "events": (p or {}).get("events", []), "drift": (p or {}).get("drift", 0)}


@app.post("/api/clips/{cid}/preview")
def preview_clip(cid: int, body: dict = Body(...)):
    c = pipeline.get_clip(cid)
    if not c:
        raise HTTPException(404)
    style = styles.merge(styles.default_style(), body.get("style") or {})
    try:
        img = pipeline.preview_frame(c, style, body.get("title", c["title"]))
    except Exception as e:
        raise HTTPException(500, f"Aperçu impossible : {e}")
    return Response(img, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---------- styles ----------
@app.get("/api/styles")
def get_styles():
    reg = styles.fonts()
    return {"presets": [{"id": k, "label": v["label"], "style": styles.merge(styles.DEFAULT, v["style"])}
                        for k, v in styles.PRESETS.items()],
            "default": styles.default_style(),
            "fonts": [{"name": n, "url": f"/api/fonts/{quote(n)}"} for n in sorted(reg)]}


@app.get("/api/fonts/{name}")
def font_file(name: str):
    f = styles.fonts().get(name)
    if not f:
        raise HTTPException(404)
    return FileResponse(f["file"], media_type="font/otf" if f["file"].suffix == ".otf" else "font/ttf",
                        headers={"Cache-Control": "max-age=86400"})


@app.post("/api/styles/default")
def set_default_style(body: dict = Body(...)):
    db.set_setting("default_style", db.dumps(body.get("style") or {}))
    return {"ok": True}


@app.post("/api/sources/{sid}/style")
def apply_style_to_source(sid: str, body: dict = Body(...)):
    ids = [r["id"] for r in db.q("SELECT id FROM clips WHERE source_id=?", (sid,))]
    for cid in ids:
        db.update("clips", cid, style=db.dumps(body.get("style") or {}), updated_at=db.now())
        pipeline.queue_rerender(cid)
    return {"ok": True, "count": len(ids)}


@app.delete("/api/clips/{cid}")
def delete_clip(cid: int):
    c = db.q("SELECT * FROM clips WHERE id=?", (cid,), one=True)
    if c:
        for ext in (".mp4", ".jpg", ".ass"):
            (JOBS_DIR / c["source_id"] / f"clip{c['idx']}{ext}").unlink(missing_ok=True)
        db.x("DELETE FROM stats WHERE publication_id IN (SELECT id FROM publications WHERE clip_id=?)", (cid,))
        db.x("DELETE FROM publications WHERE clip_id=?", (cid,))
        db.x("DELETE FROM clips WHERE id=?", (cid,))
    return {"ok": True}


# ---------- publications ----------
@app.post("/api/clips/{cid}/publish")
def publish_clip(cid: int, body: dict = Body(...)):
    acc = db.q("SELECT * FROM accounts WHERE id=?", (body.get("account_id"),), one=True)
    if not acc or not db.q("SELECT id FROM clips WHERE id=?", (cid,), one=True):
        raise HTTPException(400, "Compte ou clip introuvable.")
    if acc["platform"] == "tiktok":  # choix de l'utilisateur : TikTok uniquement via TikTok Studio (script du PC)
        raise HTTPException(400, "TikTok passe uniquement par TikTok Studio : choisis le compte dans le groupe « TikTok Studio ».")
    when = body.get("when")
    ts = datetime.fromisoformat(when).timestamp() if when else None
    title = (db.q("SELECT title FROM clips WHERE id=?", (cid,), one=True) or {}).get("title")
    import extras
    if extras.duplicate(cid, acc["id"]) and not body.get("force"):
        raise HTTPException(409, "Ce clip est déjà publié ou programmé sur ce compte.")
    later = bool(ts and ts > db.now())
    # YouTube en public : envoyée tout de suite avec son heure de sortie, YouTube la publie lui-même (PC éteint possible)
    yt_at = later and acc["platform"] == "youtube" and (body.get("privacy") or "public") == "public"
    if yt_at and ts < db.now() + 15 * 60:
        raise HTTPException(400, "Pour une sortie programmée sur YouTube, choisis une heure au moins 15 minutes plus tard.")
    # reel Facebook : envoyé tout de suite, programmé chez Facebook (PC éteint possible) ; trop proche : ClipMaker publie à l'heure
    fb_at = later and acc["platform"] == "facebook" and ts >= db.now() + 15 * 60
    pid = db.x("""INSERT INTO publications(clip_id,account_id,status,mode,privacy,scheduled_at,created_at,title)
                  VALUES(?,?,?,?,?,?,?,?)""",
               (cid, acc["id"], "scheduled" if later and not (yt_at or fb_at) else "uploading",
                "youtube_at" if yt_at else "fb_at" if fb_at else body.get("mode") or "inbox", body.get("privacy"), ts, db.now(), title))
    if not later or yt_at or fb_at:
        bg(platforms.publish, pid)
    return {"id": pid, "youtube_at": yt_at}


@app.get("/api/publications")
def publications():
    st = latest_stats()
    rows = db.q("""SELECT p.*, c.title, c.source_id, c.thumb, c.updated_at, a.name AS account, a.platform
                   FROM publications p JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id
                   ORDER BY COALESCE(p.scheduled_at, p.created_at) DESC""")
    for r in rows:
        r["stats"] = st.get(r["id"])
        r["thumb_url"] = f"/files/{r['source_id']}/{r['thumb']}?v={int(r['updated_at'] or 0)}" if r["thumb"] else None
    return rows


@app.delete("/api/publications/{pid}")
def cancel_publication(pid: int):
    db.x("DELETE FROM publications WHERE id=? AND status IN ('scheduled','failed')", (pid,))
    return {"ok": True}


@app.post("/api/publications/{pid}/retry")
def retry_publication(pid: int):
    db.update("publications", pid, status="uploading", error=None)
    bg(platforms.publish, pid)
    return {"ok": True}


# ---------- statistiques ----------
@app.get("/api/stats")
def stats(days: int = 14, account: int = 0, platform: str = ""):
    pubs = db.q("""SELECT p.id, p.account_id, p.clip_id, a.platform, a.name AS account, c.title
                   FROM publications p JOIN accounts a ON a.id=p.account_id JOIN clips c ON c.id=p.clip_id
                   WHERE p.remote_id IS NOT NULL""")
    if account:
        pubs = [p for p in pubs if p["account_id"] == account]
    if platform:
        pubs = [p for p in pubs if p["platform"] == platform]
    ids = {p["id"] for p in pubs}
    snaps = [s for s in db.q("SELECT * FROM stats ORDER BY fetched_at") if s["publication_id"] in ids]
    st = latest_stats()
    # vues cumulées en fin de journée -> vues gagnées par jour
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    daily, prev_total = [], None
    for i in range(days, -1, -1):
        end = (today - timedelta(days=i - 1)).timestamp()
        last = {}
        for s in snaps:
            if s["fetched_at"] < end:
                last[s["publication_id"]] = s["views"] or 0
        total = sum(last.values())
        if prev_total is not None:
            daily.append({"day": (today - timedelta(days=i)).strftime("%Y-%m-%d"),
                          "views": max(0, total - prev_total), "known": bool(last)})
        prev_total = total
    per_clip, per_account = {}, {}
    for p in pubs:
        s = st.get(p["id"]) or {}
        c = per_clip.setdefault(p["clip_id"], {"clip_id": p["clip_id"], "title": p["title"], "views": 0, "likes": 0,
                                               "comments": 0, "shares": 0, "accounts": set()})
        a = per_account.setdefault(p["account_id"], {"account_id": p["account_id"], "account": p["account"],
                                                     "platform": p["platform"], "views": 0, "likes": 0, "comments": 0,
                                                     "clips": 0})
        for k in ("views", "likes", "comments", "shares"):
            c[k] += s.get(k) or 0
        c["accounts"].add(p["account"])
        a["views"] += s.get("views") or 0
        a["likes"] += s.get("likes") or 0
        a["comments"] += s.get("comments") or 0
        a["clips"] += 1
    for c in per_clip.values():
        c["accounts"] = sorted(c["accounts"])
    accs = {a["id"]: a for a in db.q("SELECT id, followers FROM accounts")}
    for a in per_account.values():
        a["followers"] = accs.get(a["account_id"], {}).get("followers")
    return {"daily": daily, "has_data": bool(snaps),
            "totals": {k: sum(c[k] for c in per_clip.values()) for k in ("views", "likes", "comments", "shares")},
            "clips": sorted(per_clip.values(), key=lambda c: -c["views"]),
            "accounts": sorted(per_account.values(), key=lambda a: -a["views"]),
            "last_sync": float(db.get_setting("last_sync", "0") or 0)}


@app.post("/api/sync")
def sync():
    return {"errors": platforms.sync_all()}


# ---------- réglages ----------
SETTING_KEYS = ["google_client_id", "google_client_secret", "tiktok_client_key", "tiktok_client_secret",
                "meta_app_id", "meta_app_secret", "meta_config_id",
                "gemini_api_key", "public_url"]
SECRET_KEYS = {"google_client_secret", "tiktok_client_secret", "gemini_api_key", "meta_app_secret"}


@app.get("/api/settings")
def get_settings():
    out = {}
    for k in SETTING_KEYS:
        v = db.get_setting(k)
        out[k] = ("••••" + v[-4:]) if (k in SECRET_KEYS and v) else v
    out["public_url"] = out["public_url"] or "http://127.0.0.1:8000"
    out["gemini_from_env"] = bool(pipeline.os.environ.get("GEMINI_API_KEY"))
    return out


REMOTE_KEYS = {"google_client_id", "google_client_secret", "tiktok_client_key", "tiktok_client_secret",
               "meta_app_id", "meta_app_secret", "meta_config_id"}


@app.post("/api/settings")
def save_settings(request: Request, body: dict = Body(...)):
    remote = auth.is_remote(request)  # à distance : seulement les identifiants des comptes (page Comptes)
    for k in SETTING_KEYS:
        if remote and k not in REMOTE_KEYS:
            continue
        if k in body and not str(body[k]).startswith("••••"):
            db.set_setting(k, str(body[k]).strip())
    return {"ok": True}


# ---------- comptes / OAuth ----------
_meta_only = {}  # connexion Meta : « instagram » ou « facebook » seulement, selon le bouton cliqué


@app.get("/oauth/{platform}/start")
def oauth_start(platform: str, only: str = ""):
    if platform not in ("youtube", "tiktok", "meta"):
        raise HTTPException(404)
    if not platforms.configured(platform):
        return RedirectResponse("/#/comptes?err=" + ("Renseigne d'abord les identifiants "
                                                    + {"youtube": "YouTube", "tiktok": "TikTok", "meta": "Instagram / Facebook"}[platform]))
    st = secrets.token_urlsafe(16)
    _oauth_states[st] = platform
    if platform == "meta" and only in ("instagram", "facebook"):
        _meta_only[st] = only
    return RedirectResponse({"youtube": platforms.yt_auth_url, "tiktok": platforms.tt_auth_url,
                             "meta": meta_api.auth_url}[platform](st))


def _finish_oauth(platform, code, state, error=""):
    """Renvoie None si le compte est connecté, sinon le message d'erreur."""
    only = _meta_only.pop(state, None)
    if error or not code:
        return error or "Connexion annulée"
    if _oauth_states.pop(state, None) != platform:
        return "Session de connexion expirée, réessaie."
    try:
        if platform == "meta":
            meta_api.callback(code, only)
        else:
            platforms.yt_callback(code) if platform == "youtube" else platforms.tt_callback(code, state)
    except Exception as e:
        return str(e)[:200]
    bg(platforms.sync_all)
    return None


@app.get("/oauth/{platform}/callback")
def oauth_callback(platform: str, code: str = "", state: str = "", error: str = "", error_description: str = ""):
    from urllib.parse import quote
    err = _finish_oauth(platform, code, state, error_description or error)
    return RedirectResponse("/#/comptes?" + ("err=" + quote(err) if err else "ok=1"))


@app.post("/api/oauth/finish")
def oauth_finish(body: dict = Body(...)):
    """Connexion depuis un autre appareil : Google/TikTok renvoient vers 127.0.0.1 (le PC), page introuvable
    sur le téléphone. On colle ici l'adresse de cette page : elle contient le code de connexion."""
    from urllib.parse import parse_qs, urlparse
    u = urlparse(str(body.get("url", "")).strip())
    m = re.fullmatch(r"/oauth/(youtube|tiktok|meta)/callback/?", u.path or "")
    if not m:
        raise HTTPException(400, "Ce n'est pas l'adresse de retour : elle doit contenir /oauth/…/callback?code=…")
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    err = _finish_oauth(m.group(1), q.get("code", ""), q.get("state", ""), q.get("error_description") or q.get("error", ""))
    if err:
        raise HTTPException(400, err)
    return {"ok": True, "platform": m.group(1)}


@app.delete("/api/accounts/{aid}")
def delete_account(aid: int):
    db.x("DELETE FROM stats WHERE publication_id IN (SELECT id FROM publications WHERE account_id=?)", (aid,))
    db.x("DELETE FROM publications WHERE account_id=?", (aid,))
    db.x("UPDATE clips SET account_id=NULL WHERE account_id=?", (aid,))
    db.x("DELETE FROM accounts WHERE id=?", (aid,))
    return {"ok": True}


# ---------- fichiers ----------
@app.get("/files/{sid}/{name}")
def get_file(sid: str, name: str):
    p = (JOBS_DIR / sid / name).resolve()
    if JOBS_DIR.resolve() not in p.parents or p.suffix not in (".mp4", ".jpg") or p.name.startswith("source") \
            or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="video/mp4" if p.suffix == ".mp4" else "image/jpeg")


import features  # noqa: E402  (import par lien, découpe, planning, stats, stockage, export, notifications)

app.include_router(features.router)
import edits_api  # noqa: E402  (variantes de titre, découpe en parties, vidéos satisfaisantes)

app.include_router(edits_api.router)
import trends_api  # noqa: E402  (page Tendances)

app.include_router(trends_api.router)
import extras  # noqa: E402  (source dans la légende, vérifications, redémarrage, alertes, bilan hebdo)

app.include_router(extras.router)
import news  # noqa: E402  (veille d'actualité → posts Facebook à valider)

app.include_router(news.router)
import autopost  # noqa: E402  (programmation automatique des meilleurs clips sur TikTok)

app.include_router(autopost.router)
import reels  # noqa: E402  (reels politiques Facebook : vidéos du Parlement, 3 par jour, 7 jours à l'avance)

app.include_router(reels.router)
import autoclips  # noqa: E402  (pilote auto des clips TikTok/YouTube/Instagram : une vidéo de créateur autorisé par jour)

app.include_router(autoclips.router)
import gta_insights  # noqa: E402  (tendances GTA 6 + analyse de nos posts TikTok → choix des clips et titres)

app.include_router(gta_insights.router)
import fbthemes  # noqa: E402  (Pages Facebook à thème : podcasts…)

app.include_router(fbthemes.router)
import viral  # noqa: E402  (clipping auto par thème)

app.include_router(viral.router)
import theme  # noqa: E402  (profil de thème + IA Gemini qui le pilote)

app.include_router(theme.router)
import aistudio  # noqa: E402  (Studio IA : idée / actu / photo → storyboard → images Agnes AI → clip)

app.include_router(aistudio.router)
import physvid  # noqa: E402  (vidéos satisfaisantes générées : jeux de physique en anglais, 30/11)

app.include_router(physvid.router)
app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
