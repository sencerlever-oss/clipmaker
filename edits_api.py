"""API des édits : variantes de titre (A/B), découpe en parties, vidéos satisfaisantes, comparaison des titres."""
import json, re, uuid
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse

import auth, db, edits, pipeline

router = APIRouter()
JOBS_DIR = pipeline.JOBS_DIR


def _clip(cid):
    c = pipeline.get_clip(cid)
    if not c:
        raise HTTPException(404, "Clip introuvable.")
    return c


def _has_source(c):
    return any(p for p in (JOBS_DIR / c["source_id"]).glob("source.*") if p.suffix not in (".part", ".ytdl"))


def _next_idx(sid):
    return ((db.q("SELECT MAX(idx) m FROM clips WHERE source_id=?", (sid,), one=True) or {}).get("m") or 0) + 1


def _copy(c, idx, **over):
    """Nouvelle ligne de clip à partir de `c` (mêmes textes, style et réglages), puis rendu en file."""
    row = {"start": c["start"], "end": c["end"], "title": c["title"], "description": c["description"] or "",
           "hashtags": c["hashtags"] or "", "score": c["score"],
           "titles": json.loads(c["title_options"]) if c.get("title_options") else [c["title"]],
           "extras": edits.load(c.get("extras")), "style": c.get("style")}
    row.update(over)
    pipeline.insert_clip(c["source_id"], idx, row, c.get("account_id"))
    nid = db.q("SELECT id FROM clips WHERE source_id=? AND idx=?", (c["source_id"], idx), one=True)["id"]
    pipeline.queue_rerender(nid)
    return nid


# ---------- variante B : même clip, autre titre ----------
@router.post("/api/clips/{cid}/variant")
def make_variant(cid: int, body: dict = Body(...)):
    c = _clip(cid)
    title = str(body.get("title") or "").strip()
    if not title or title == c["title"]:
        raise HTTPException(400, "Choisis un titre différent de celui du clip.")
    if not _has_source(c):
        raise HTTPException(400, "La vidéo d'origine a été supprimée : impossible de rendre une variante.")
    ex = edits.load(c.get("extras"))
    root = ex.get("variant_of") or cid  # toutes les variantes pointent vers le clip d'origine
    if not ex.get("variant_of"):
        db.update("clips", cid, extras=db.dumps(dict(ex, variant="A")))
    n = sum(1 for r in db.q("SELECT extras FROM clips WHERE source_id=?", (c["source_id"],))
            if edits.load(r["extras"]).get("variant_of") == root)
    nid = _copy(c, _next_idx(c["source_id"]), title=title,
                extras=dict(ex, variant_of=root, variant="ABCDEF"[min(n + 1, 5)]))
    return {"id": nid}


# ---------- découpe en 2 parties ----------
@router.post("/api/clips/{cid}/split")
def split_clip(cid: int):
    c = _clip(cid)
    if not _has_source(c):
        raise HTTPException(400, "La vidéo d'origine a été supprimée : impossible de découper.")
    dur = c["end"] - c["start"]
    if dur < 30:
        raise HTTPException(400, "Le clip est trop court pour être coupé en deux (30 s minimum).")
    words = pipeline.clip_words(JOBS_DIR / c["source_id"], c["start"], c["end"])
    cut = edits.split_point(words, dur)
    if cut is None:
        raise HTTPException(400, "Pas de fin de phrase où couper.")
    t = round(c["start"] + cut + 0.1, 2)
    ex = edits.load(c.get("extras"))
    base = re.sub(r"\s*\((partie|part)\s*\d+(/\d+)?\)\s*$", "", c["title"], flags=re.I)
    hook = ex.get("hook")
    ex1 = dict(ex, part={"n": 1, "of": 2})
    if hook and hook["e"] > t:
        ex1.pop("hook", None)
    db.update("clips", cid, end=t, title=edits.part_title(base, 1, 2), extras=db.dumps(ex1), updated_at=db.now())
    pipeline.queue_rerender(cid)
    ex2 = {k: v for k, v in ex.items() if k not in ("hook", "variant", "variant_of")}
    nid = _copy(c, _next_idx(c["source_id"]), start=t, end=c["end"], title=edits.part_title(base, 2, 2),
                titles=[edits.part_title(base, 2, 2)], extras=dict(ex2, part={"n": 2, "of": 2}))
    return {"ids": [cid, nid]}


# ---------- vidéos satisfaisantes (écran partagé) ----------
@router.get("/api/satisfying")
def list_satisfying():
    files = edits.satisfying_files()
    return {"dir": str(edits.SATISFYING), "files": [{"name": p.name, "size": p.stat().st_size} for p in files]}


@router.post("/api/satisfying")
async def upload_satisfying(request: Request, name: str):
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in edits.VIDEO_EXT:
        raise HTTPException(400, "Format non pris en charge (mp4, mov, mkv, webm).")
    stem = re.sub(r"[^\w\- ]+", "", name.rsplit(".", 1)[0])[:60].strip() or "video"
    edits.SATISFYING.mkdir(parents=True, exist_ok=True)
    dest = edits.SATISFYING / f"{stem}{ext}"
    if dest.exists():
        dest = edits.SATISFYING / f"{stem}-{uuid.uuid4().hex[:4]}{ext}"
    tmp = dest.with_suffix(".part")
    size = 0
    with open(tmp, "wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > 2_000_000_000:
                f.close(); tmp.unlink(missing_ok=True)
                raise HTTPException(400, "Fichier trop gros (2 Go max).")
            f.write(chunk)
    tmp.replace(dest)
    return {"name": dest.name}


@router.delete("/api/satisfying/{name}")
def delete_satisfying(name: str):
    p = edits.SATISFYING / name
    if p.parent != edits.SATISFYING or not p.exists():
        raise HTTPException(404)
    p.unlink()
    return {"ok": True}


# ---------- comparaison des titres ----------
def angle(title):
    t = (title or "").strip()
    if "?" in t:
        return "Question"
    if re.match(r"^(quand|lorsque|le jour où|la fois où|pov|il|elle|ce|cette)\b", t, re.I):
        return "Situation / curiosité"
    return "Affirmation choc"


@router.get("/api/stats/titles")
def title_stats(account: int = 0, platform: str = ""):
    """Vues par type de titre et tests A/B (variantes d'un même clip)."""
    st = {r["publication_id"]: r for r in db.q("""
        SELECT s.* FROM stats s JOIN (SELECT publication_id, MAX(fetched_at) m FROM stats GROUP BY publication_id) l
        ON l.publication_id=s.publication_id AND l.m=s.fetched_at""")}
    pubs = db.q("""SELECT p.id, p.clip_id, p.account_id, COALESCE(p.title, c.title) title, c.extras, a.platform
                   FROM publications p JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id
                   WHERE p.remote_id IS NOT NULL""")
    pubs = [p for p in pubs if (not account or p["account_id"] == account) and (not platform or p["platform"] == platform)]
    angles, groups = {}, {}
    for p in pubs:
        s = st.get(p["id"]) or {}
        v, l = s.get("views") or 0, s.get("likes") or 0
        a = angles.setdefault(angle(p["title"]), {"angle": angle(p["title"]), "clips": 0, "views": 0, "likes": 0})
        a["clips"] += 1; a["views"] += v; a["likes"] += l
        ex = edits.load(p["extras"])
        root = ex.get("variant_of") or (p["clip_id"] if ex.get("variant") else None)
        if root:
            g = groups.setdefault(root, {})
            r = g.setdefault(p["clip_id"], {"clip_id": p["clip_id"], "title": p["title"], "variant": ex.get("variant") or "A",
                                            "views": 0, "likes": 0})
            r["views"] += v; r["likes"] += l
    for a in angles.values():
        a["avg"] = round(a["views"] / a["clips"]) if a["clips"] else 0
    tests = []
    for root, g in groups.items():
        rows = sorted(g.values(), key=lambda r: r["variant"])
        if len(rows) >= 2:
            best = max(rows, key=lambda r: r["views"])
            for r in rows:
                r["best"] = r is best and best["views"] > 0
            tests.append({"root": root, "variants": rows})
    return {"angles": sorted(angles.values(), key=lambda a: -a["avg"]), "tests": tests}


# ---------- TikTok Studio (programmation officielle, sans audit) ----------
@router.post("/api/clips/{cid}/studio")
def studio_publication(cid: int, request: Request, body: dict = Body(...)):
    """Note une publication faite à la main dans TikTok Studio (heure prévue), pour le calendrier et les stats :
    au relevé suivant, la vidéo TikTok est rattachée au clip par son titre."""
    c = _clip(cid)
    target = STUDIO_TARGETS.get(str(body.get("target") or ""))
    if target:  # compte choisi dans la fiche du clip : il est connecté dans un navigateur précis
        acc = studio_account(str(body.get("target")))
        br = target["browser"]
    else:
        acc = db.q("SELECT * FROM accounts WHERE id=?", (body.get("account_id"),), one=True)
        if not acc or acc["platform"] != "tiktok":
            raise HTTPException(400, "Choisis un compte TikTok.")
        br = db.get_setting(f"studio_browser_{acc['id']}") or ""
    when = body.get("when") or None
    from datetime import datetime
    ts = datetime.fromisoformat(when).timestamp() if when else db.now()
    if when and not (db.now() + 15 * 60 <= ts <= db.now() + 10 * 86400):
        raise HTTPException(400, "TikTok accepte une programmation entre 15 minutes et 10 jours à l'avance.")
    privacy = body.get("privacy") if body.get("privacy") in STUDIO_PRIVACY else "public"
    import extras
    dup = extras.duplicate(cid, acc["id"] if acc else None)
    if dup and not body.get("force"):
        raise HTTPException(409, "Ce clip est déjà publié ou programmé sur ce compte.")
    pid = None
    if acc:  # pour le calendrier et les stats (seulement si ce compte est relié à ClipMaker)
        pid = db.x("""INSERT INTO publications(clip_id,account_id,status,mode,privacy,scheduled_at,published_at,created_at,title)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
                   (cid, acc["id"], "draft_sent", "studio", privacy, ts, ts, db.now(), c["title"]))
    # clip en attente pour l'extension « ClipMaker → TikTok Studio » (valable 10 min)
    caption = extras.with_source(str(body.get("caption") or "").strip() or c["title"], c)
    db.set_setting("studio_pending", db.dumps({"clip_id": cid, "caption": caption[:2200], "at": db.now(), "when": when,
                                              "privacy": privacy, "name": "clip",
                                              "auto": bool(body.get("auto"))}))  # l'extension clique elle-même sur Publier / Programmer
    # navigateur où ce compte TikTok est connecté : ouvert par ClipMaker lui-même
    launched = None
    # même depuis un autre appareil (adresse distante, mot de passe) : c'est toujours le PC principal qui l'ouvre
    if br in BROWSERS and BROWSERS[br][1].exists():
        import subprocess
        subprocess.Popen([str(BROWSERS[br][1]), STUDIO_URL], close_fds=True)
        launched = BROWSERS[br][0]
    return {"id": pid, "launched": launched}


# comptes TikTok Studio proposés dans la fiche du clip, et le navigateur où chacun est connecté
STUDIO_TARGETS = {
    "tiktok": {"name": "Mon TikTok", "browser": "edge"},  # navigateur choisi plus bas (premier installé)
}
STUDIO_PRIVACY = ("public", "friends", "self")  # Tout le monde, Amis, Moi uniquement


def studio_account(target_id):
    """Compte TikTok relié à ClipMaker qui correspond à ce compte TikTok Studio (même nom, sans _ ni majuscules)."""
    t = STUDIO_TARGETS.get(target_id)
    if not t:
        return None
    # version partagée : un seul compte TikTok, le premier relié à ClipMaker (s'il y en a un)
    return db.q("SELECT * FROM accounts WHERE platform='tiktok' ORDER BY id LIMIT 1", one=True)


@router.get("/api/studio/targets")
def studio_targets():
    return [{"id": k, "name": t["name"], "browser": BROWSERS[t["browser"]][0],
             "installed": BROWSERS[t["browser"]][1].exists()} for k, t in STUDIO_TARGETS.items()]


STUDIO_URL = "https://www.tiktok.com/tiktokstudio/upload"
BROWSERS = {  # nom affiché, exécutable
    "chrome": ("Chrome", Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")),
    "opera": ("Opera GX", Path.home() / "AppData/Local/Programs/Opera GX/opera.exe"),
    "edge": ("Edge", Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")),
    "chrome_user": ("Chrome", Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe"),
    "opera_std": ("Opera", Path.home() / "AppData/Local/Programs/Opera/opera.exe"),
    "brave": ("Brave", Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe")),
    "vivaldi": ("Vivaldi", Path.home() / "AppData/Local/Vivaldi/Application/vivaldi.exe"),
}
# version partagée : le premier navigateur installé (tous compatibles avec l'extension) ; Edge est toujours là sur Windows
for _b in ("chrome", "chrome_user", "opera", "opera_std", "brave", "vivaldi", "edge"):
    if BROWSERS[_b][1].exists():
        STUDIO_TARGETS["tiktok"]["browser"] = _b
        break


@router.get("/api/studio/browsers")
def studio_browsers():
    """Navigateurs installés + choix enregistré pour chaque compte TikTok."""
    accs = db.q("SELECT id FROM accounts WHERE platform='tiktok'")
    return {"browsers": [{"id": k, "name": v[0]} for k, v in BROWSERS.items() if v[1].exists()],
            "choice": {a["id"]: db.get_setting(f"studio_browser_{a['id']}") or "" for a in accs}}


@router.post("/api/accounts/{aid}/studio-browser")
def set_studio_browser(aid: int, body: dict = Body(...)):
    br = str(body.get("browser") or "")
    if br and br not in BROWSERS:
        raise HTTPException(400)
    db.set_setting(f"studio_browser_{aid}", br)
    return {"ok": True}


def _pending():
    try:
        p = json.loads(db.get_setting("studio_pending") or "null")
    except Exception:
        return None
    return p if p and db.now() - p.get("at", 0) < 600 else None


@router.get("/api/studio/pending")
def studio_pending(request: Request):
    """Lu par l'extension (sur le PC de ClipMaker) : légende du clip à déposer dans TikTok Studio."""
    if auth.is_remote(request):
        raise HTTPException(403, "Réservé au PC où tourne ClipMaker.")
    try:  # version de l'extension sur le disque : l'extension se met à jour toute seule si elle est plus ancienne
        ext = json.loads((Path(__file__).parent / "extension" / "manifest.json").read_text(encoding="utf-8"))["version"]
    except Exception:
        ext = None
    p = _pending()
    if not p:
        return {"pending": False, "ext_version": ext}
    c = pipeline.get_clip(p["clip_id"])
    f = JOBS_DIR / c["source_id"] / c["file"] if c else None
    if not f or not f.exists():
        return {"pending": False, "ext_version": ext}
    return {"pending": True, "ext_version": ext, "caption": p["caption"], "name": p["name"] + ".mp4", "size": f.stat().st_size, "when": p.get("when"),
            "privacy": p.get("privacy") or "public", "auto": bool(p.get("auto")),
            "file": f"/api/studio/file?t={int(p['at'])}"}


@router.get("/api/studio/file")
def studio_file(request: Request, t: int = 0):
    if auth.is_remote(request):
        raise HTTPException(403, "Réservé au PC où tourne ClipMaker.")
    p = _pending()
    if not p or int(p["at"]) != t:
        raise HTTPException(404, "Plus de clip en attente : reclique sur « Programmer via TikTok Studio ».")
    c = pipeline.get_clip(p["clip_id"])
    return FileResponse(JOBS_DIR / c["source_id"] / c["file"], media_type="video/mp4")


@router.post("/api/studio/done")
def studio_done(request: Request):
    if not auth.is_remote(request):
        db.set_setting("studio_pending", "null")  # déposé : on ne le redéposera pas
    return {"ok": True}


# ---------- timeline de découpe : bande de vignettes ----------
@router.get("/api/sources/{sid}/strip")
def source_strip(sid: str, start: float, end: float, n: int = 12):
    """Une image JPEG de n vignettes côte à côte, réparties entre start et end (vidéo d'origine)."""
    import subprocess
    out = JOBS_DIR / sid
    src = next((p for p in out.glob("source.*") if p.suffix not in (".part", ".ytdl")), None)
    if not src:
        raise HTTPException(404, "La vidéo d'origine n'est plus sur le PC.")
    start, end, n = max(0.0, start), max(start + 1, end), max(4, min(int(n), 30))
    cache = out / "strips"
    cache.mkdir(exist_ok=True)
    f = cache / f"{start:.1f}_{end:.1f}_{n}.jpg"
    if not f.exists():
        for old in sorted(cache.glob("*.jpg"), key=lambda p: p.stat().st_mtime)[:-30]:
            old.unlink(missing_ok=True)  # on garde les 30 dernières bandes
        step = (end - start) / n
        r = subprocess.run([pipeline.FFMPEG, "-y", "-ss", f"{start + step / 2:.2f}", "-t", f"{end - start:.2f}", "-i", str(src),
                            "-vf", f"fps=1/{step:.4f},scale=192:108:force_original_aspect_ratio=increase,crop=192:108,tile={n}x1",
                            "-frames:v", "1", "-q:v", "5", str(f)], capture_output=True)
        if r.returncode or not f.exists():
            raise HTTPException(500, "Vignettes impossibles pour cette vidéo.")
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.post("/api/studio/debug")
async def studio_debug(request: Request):
    """Relevé de la page TikTok Studio envoyé par l'extension (structure des réglages, sans données perso)."""
    if auth.is_remote(request):
        raise HTTPException(403)
    data = await request.body()
    (JOBS_DIR / "studio_debug.json").write_bytes(data[:2_000_000])
    with open(JOBS_DIR / "studio_debug_log.jsonl", "ab") as f:  # tous les relevés, pour ajuster l'extension
        f.write(data[:200_000] + b"\n")
    return {"ok": True}


@router.post("/api/client-log")
async def client_log(request: Request):
    """Journal des erreurs de la page ClipMaker (pour comprendre un bouton qui ne réagit pas)."""
    data = (await request.body())[:4000].decode("utf-8", "replace")
    from datetime import datetime
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {'distant' if auth.is_remote(request) else 'local'} {data}\n"
    with open(JOBS_DIR / "client_log.txt", "a", encoding="utf-8") as f:
        f.write(line)
    return {"ok": True}