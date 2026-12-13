"""Import d'une vidéo par lien (YouTube, Twitch VOD, etc.) avec yt-dlp.
À utiliser pour tes vidéos, celles de tes clients, ou des contenus dont tu as l'autorisation de faire des clips."""
import io, json, urllib.request
from pathlib import Path

import db

BIN = Path(__file__).parent / "bin"  # contient ffmpeg.exe (copie de celui d'imageio-ffmpeg)


def _ensure_ffmpeg(ffmpeg):
    BIN.mkdir(exist_ok=True)
    dst = BIN / "ffmpeg.exe"
    if not dst.exists():
        import shutil
        shutil.copy(ffmpeg, dst)


def probe(url):
    """Infos sans téléchargement (titre, chaîne, durée) pour vérifier le lien avant de lancer."""
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
                           "js_runtimes": {"node": {}}}) as y:
        i = y.extract_info(url, download=False)
    return {"title": i.get("title"), "creator": i.get("channel") or i.get("uploader"), "duration": i.get("duration"),
            "thumbnail": i.get("thumbnail"), "url": i.get("webpage_url") or url}


def find_creator(title, duration=None):
    """Vidéo ajoutée en fichier : retrouve sa chaîne en cherchant le titre sur YouTube.
    Ne garde le résultat que si le titre correspond presque mot pour mot (et la durée, si connue)."""
    import re, difflib, yt_dlp
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    t = norm(title)
    if len(t) < 8:
        return None
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True,
            "extractor_args": {"youtube": {"lang": ["fr"]}},  # titres d'origine, pas traduits en anglais
            "http_headers": {"Accept-Language": "fr-FR,fr;q=0.9"}}
    with yt_dlp.YoutubeDL(opts) as y:
        res = y.extract_info(f"ytsearch5:{title}", download=False) or {}
    entries = res.get("entries") or []
    for e in entries:
        ratio = difflib.SequenceMatcher(None, t, norm(e.get("title"))).ratio()
        same_len = not duration or not e.get("duration") or abs(e["duration"] - duration) <= max(5, duration * 0.03)
        if ratio >= 0.85 and same_len:
            return e.get("channel") or e.get("uploader")
    # titre traduit ou retouché : une seule vidéo de même durée à 2 s près parmi les résultats suffit
    if duration and duration > 60:
        same = [e for e in entries if e.get("duration") and abs(e["duration"] - duration) <= 2]
        if len(same) == 1:
            return same[0].get("channel") or same[0].get("uploader")
    return None


def download(sid, url, outdir: Path, ffmpeg):
    import yt_dlp
    _ensure_ffmpeg(ffmpeg)

    def hook(d):
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                db.update("sources", sid, progress=min(0.99, d.get("downloaded_bytes", 0) / tot))

    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "progress_hooks": [hook],
            "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b",
            "merge_output_format": "mp4", "outtmpl": str(outdir / "source.%(ext)s"),
            "ffmpeg_location": str(BIN), "js_runtimes": {"node": {}}, "continuedl": True,
            "retries": 10, "fragment_retries": 10}
    import time as _t
    for attempt in range(4):  # YouTube renvoie parfois un 403 passager : nouvel essai avec des liens tout neufs
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(url, download=True)
            break
        except Exception as e:
            if attempt == 3 or not any(w in str(e) for w in ("403", "Forbidden", "timed out", "Connection")):
                raise
            print("téléchargement, nouvel essai:", str(e)[:120])
            _t.sleep(30 * (attempt + 1))
    keep = {k: info.get(k) for k in ("title", "channel", "uploader", "description", "duration", "webpage_url",
                                     "upload_date", "view_count", "tags")}
    (outdir / "info.json").write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
    fields = {"title": info.get("title"), "creator": info.get("channel") or info.get("uploader"),
              "filename": (info.get("title") or "video") + ".mp4", "duration": info.get("duration")}
    try:  # miniature officielle
        from PIL import Image
        raw = urllib.request.urlopen(info["thumbnail"], timeout=30).read()
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.thumbnail((960, 960))
        img.save(outdir / "thumb.jpg", "JPEG", quality=88)
        fields["thumb"] = "thumb.jpg"
    except Exception as e:
        print("miniature:", e)
    db.update("sources", sid, **{k: v for k, v in fields.items() if v})
