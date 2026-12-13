"""Infos d'une vidéo importée : miniature, titre propre, créateur, personnes présentes."""
import json, os, re, subprocess, tempfile, time, urllib.error, urllib.request
from pathlib import Path

from PIL import Image, ImageStat

import db


def gemini_key():
    return os.environ.get("GEMINI_API_KEY") or db.get_setting("gemini_api_key")


def gemini_json(prompt, timeout=180):
    """Appelle Gemini et renvoie le texte JSON ; réessaie si surchargé, puis modèle de secours."""
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"responseMimeType": "application/json"}}).encode()
    models = [os.environ.get("GEMINI_MODEL", "gemini-3.5-flash"), "gemini-3.1-flash-lite"]
    last = None
    for model in models:
        for attempt in range(3):
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", data=body,
                headers={"Content-Type": "application/json", "x-goog-api-key": gemini_key()})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return json.loads(resp.read())["candidates"][0]["content"]["parts"][0]["text"]
            except urllib.error.HTTPError as e:
                last = e
                if e.code not in (429, 500, 503):
                    raise
                time.sleep(4 * (attempt + 1))
    raise last


# ---------- miniature ----------
FACE_MODEL = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"


def _faces(path):
    """Visages détectés dans l'image (liste de largeurs relatives). Vide si le détecteur est indisponible."""
    try:
        import cv2
        img = cv2.imread(str(path))
        h, w = img.shape[:2]
        det = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (w, h), 0.75)
        _, faces = det.detect(img)
        return [float(f[2]) / w for f in faces] if faces is not None else []
    except Exception:
        return []


def pick_thumb(ffmpeg, src: Path, duration, out: Path):
    """Choisit la miniature : 10 images réparties dans la vidéo, on garde celle avec le plus de visages bien
    visibles, nette et contrastée (ni noire, ni blanche). Sans détecteur de visages : la plus contrastée."""
    best, best_score = None, -1
    with tempfile.TemporaryDirectory() as tmp:
        for i, frac in enumerate((0.04, 0.08, 0.14, 0.2, 0.28, 0.36, 0.45, 0.55, 0.68, 0.8)):
            p = Path(tmp) / f"{i}.jpg"
            subprocess.run([ffmpeg, "-y", "-ss", f"{max(1.0, (duration or 60) * frac):.1f}", "-i", str(src),
                            "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "3", str(p)], capture_output=True)
            if not p.exists():
                continue
            st = ImageStat.Stat(Image.open(p).convert("L"))
            mean, sd = st.mean[0], st.stddev[0]
            score = sd if 35 < mean < 215 else sd * 0.3
            faces = [f for f in _faces(p) if f > 0.05]  # visages d'au moins 5 % de la largeur
            score += min(len(faces), 3) * 100 + sum(sorted(faces)[-3:]) * 100
            if score > best_score:
                best, best_score = p, score
        if best:
            Image.open(best).convert("RGB").save(out, "JPEG", quality=88)
            return True
    return False


# ---------- métadonnées du fichier et du nom ----------
TAG_KEYS = ("title", "artist", "author", "album_artist", "uploader", "channel", "creator", "comment", "description")


def probe_tags(ffmpeg, src: Path) -> dict:
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", str(src)], capture_output=True, text=True, errors="ignore")
    head = r.stderr.split("Duration:")[0]
    tags = {}
    for m in re.finditer(r"^\s{2,6}([a-z_]+)\s*:\s*(.+)$", head, re.M):
        if m.group(1) in TAG_KEYS:
            tags[m.group(1)] = m.group(2).strip()[:1500]
    return tags


def parse_filename(name: str):
    """« TITRE (…) ft Alice, Bob & Carl.mp4 » -> titre propre + personnes citées."""
    stem = Path(name or "").stem.replace("_", " ").strip()
    m = re.search(r"\s(?:ft\.?|feat\.?|featuring|avec|w/|with)\s+(.+)$", stem, re.I)
    if not m:
        return stem.strip(" -–|:."), []
    people = []
    for p in re.split(r"\s*(?:,|&|\+|\bet\b|\band\b)\s*", m.group(1)):
        p = p.strip(" .…\"'()[]")
        if 1 < len(p) <= 40:
            people.append(p)
    return stem[:m.start()].strip(" -–|:."), people


def _norm_name(n):
    """Forme phonétique grossière : « Inox Tag » = « Inoxtag », « Layla » = « Leila », « Remly » = « Remli »."""
    import unicodedata
    n = unicodedata.normalize("NFD", str(n).lower())
    n = "".join(c for c in n if c.isalnum())
    n = re.sub(r"[^a-z0-9]", "", n.encode("ascii", "ignore").decode())
    for a, b in (("ph", "f"), ("ei", "ai"), ("ay", "ai"), ("y", "i"), ("k", "c"), ("w", "v")):
        n = n.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", n)


def _same_person(a, b):
    from difflib import SequenceMatcher
    na, nb = _norm_name(a), _norm_name(b)
    return bool(na and nb) and (na == nb or SequenceMatcher(None, na, nb).ratio() >= 0.74)


def _dedupe(names):
    """Garde la première orthographe rencontrée (celle du nom de fichier passe en premier), fusionne les variantes."""
    out = []
    for n in names:
        n = re.sub(r"\s+", " ", str(n)).strip(" .…\"'")
        if n and len(n) <= 40 and not any(_same_person(n, o) for o in out):
            out.append(n)
    return out[:20]


def analyze_text(filename, tags, segs, known=()):
    """Gemini lit le nom du fichier, les métadonnées et le début de la transcription."""
    excerpt = " ".join(s["t"] for s in segs[:200])[:7000]
    prompt = f"""Voici les informations d'une vidéo importée (podcast, interview, vidéo YouTube…).
Nom du fichier : {filename}
Métadonnées du fichier : {json.dumps(tags, ensure_ascii=False)}
Personnes déjà identifiées grâce au nom du fichier (orthographe fiable) : {json.dumps(list(known), ensure_ascii=False)}
Début de la transcription (générée automatiquement, les noms propres y sont souvent mal orthographiés) : {excerpt}

IMPORTANT : si une personne de la transcription correspond à quelqu'un de la liste déjà identifiée
(même prononciation, orthographe différente), ne la répète pas. Dans "people", ne mets que les
NOUVELLES personnes présentes dans la vidéo (invités, animateurs, participants), pas celles déjà listées.

Déduis UNIQUEMENT à partir de ces informations (n'utilise pas de connaissances extérieures, n'invente rien) :
- "title" : le titre propre de la vidéo (sans extension, sans la liste d'invités, sans "ft ...") ;
- "creator" : le nom de la chaîne ou du créateur SEULEMENT s'il est écrit dans les métadonnées ou dit
  explicitement dans la transcription (ex. "bienvenue sur la chaîne de ..."), sinon null ;
- "people" : la liste des personnes présentes dans la vidéo (invités, animateurs) citées dans le nom du
  fichier, les métadonnées ou la transcription, avec leur nom tel qu'écrit, sans doublon, 15 maximum.
Réponds UNIQUEMENT avec du JSON : {{"title": "...", "creator": null, "people": ["...", "..."]}}"""
    txt = gemini_json(prompt)
    d = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    return {"title": (d.get("title") or "").strip(), "creator": (d.get("creator") or None),
            "people": d.get("people") or []}


def analyze(ffmpeg, sid, jobs_dir: Path):
    """Remplit titre, créateur, personnes et miniature d'une vidéo. Ne lève jamais d'erreur bloquante."""
    row = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
    d = jobs_dir / sid
    src = next(d.glob("source.*"))
    fields = {}
    try:  # import par lien : la miniature officielle est déjà là
        if not row.get("thumb") and pick_thumb(ffmpeg, src, row.get("duration"), d / "thumb.jpg"):
            fields["thumb"] = "thumb.jpg"
    except Exception as e:
        print("miniature:", e)
    tags = probe_tags(ffmpeg, src)
    if (d / "info.json").exists():  # import par lien : titre, chaîne et description de la plateforme
        try:
            info = json.loads((d / "info.json").read_text(encoding="utf-8"))
            tags.update({k: str(v)[:1500] for k, v in (("title", info.get("title")), ("channel", info.get("channel")),
                                                        ("description", info.get("description"))) if v})
        except Exception:
            pass
    fn_title, fn_people = parse_filename(row["filename"])
    title, creator, people = tags.get("title") or fn_title, None, list(fn_people)
    for k in ("uploader", "channel", "creator", "artist", "author", "album_artist"):
        if tags.get(k):
            creator = tags[k]
            break
    if gemini_key() and (d / "segs.json").exists():
        try:
            segs = json.loads((d / "segs.json").read_text(encoding="utf-8"))
            g = analyze_text(row["filename"], tags, segs, known=fn_people)
            title = g["title"] or title
            creator = creator or g["creator"]
            people += g["people"]
        except Exception as e:
            print("analyse Gemini:", e)
    if not creator and not row.get("creator"):  # fichier sans métadonnées : on cherche le titre sur YouTube
        try:
            import importer
            creator = importer.find_creator(title or fn_title, row.get("duration"))
        except Exception as e:
            print("recherche du créateur:", e)
    # ne remplace pas ce que l'utilisateur a corrigé à la main
    if not row.get("title"):
        fields["title"] = title or Path(row["filename"]).stem
    if not row.get("creator") and creator:
        fields["creator"] = str(creator)[:80]
    if not row.get("people"):
        fields["people"] = db.dumps(_dedupe(people))
    if fields:
        db.update("sources", sid, **fields)
    return fields
