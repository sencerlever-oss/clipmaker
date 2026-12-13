"""Studio IA : une idée, une actu ou une photo → storyboard (modifiable) → images 9:16 (Agnes AI) → plans animés
(option, Agnes vidéo) → voix off française (Windows, hors ligne) → vidéo source, que le pipeline habituel
transforme en clip (titre, sous-titres mot à mot, rendu) dans la Bibliothèque.

Repris des outils Agnes AI de Laurent Vo Anh (film maker, Style Forge, NewsReel, storyboard Google Flow) :
mêmes appels d'API (/chat/completions, /images/generations, /videos + suivi), réécrits côté serveur.
Sans clé Agnes : texte par Gemini, images par Pollinations (gratuit, sans clé), pas d'animation."""
import base64, json, queue, re, shutil, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid, wave
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse

import db, pipeline

router = APIRouter()
DIR = pipeline.JOBS_DIR / "_studio_ia"
DIR.mkdir(exist_ok=True)
FFMPEG = pipeline.FFMPEG
FONT = Path(__file__).parent / "fonts" / "Poppins-ExtraBold.ttf"

AGNES = "https://apihub.agnes-ai.com/v1"
AGNES_POLL = "https://apihub.agnes-ai.com/agnesapi"
TXT_MODELS = ["agnes-3.0-flash", "agnes-2.5-flash"]
IMG_MODEL = "agnes-image-2.5-flash"
VID_MODELS = {"free": "agnes-video-v2.0", "plan": "agnes-video-2.5-flash"}
UA = {"User-Agent": "ClipMaker/1.0"}

STYLES = {  # styles repris des dépôts (Moebius, Egon Schiele, Style Forge, NewsReel…)
    "cinema": "cinematic film still, realistic, anamorphic lens, dramatic lighting, shallow depth of field, rich color grading",
    "moebius": "in the style of Moebius (Jean Giraud) ligne claire comic art, clean ink lines, flat pastel colors, vast surreal landscapes",
    "schiele": "in the expressionist style of Egon Schiele, angular contorted lines, raw ink contours, muted ochre and earthy palette",
    "affiche": "editorial poster illustration, symbolic and conceptual, flat bold shapes, deep red, ink black and off-white, paper texture",
    "anime": "high quality anime key visual, vibrant colors, detailed background, dynamic composition",
    "mode": "high fashion editorial photography, studio lighting, magazine cover quality, sharp details",
}
STYLE_LABELS = {"cinema": "Cinéma réaliste", "moebius": "BD Moebius", "schiele": "Egon Schiele",
                "affiche": "Affiche éditoriale", "anime": "Anime", "mode": "Photo de mode"}


def init():
    with db.conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS ai_projects(
            id TEXT PRIMARY KEY, created_at REAL, status TEXT, stage TEXT, progress REAL, error TEXT,
            brief TEXT, board TEXT, source_id TEXT)""")
    # rendu coupé par un redémarrage : on le signale, l'utilisateur relance (les images déjà faites sont gardées)
    db.x("UPDATE ai_projects SET status='error', stage='Interrompu', error='Interrompu par un redémarrage : relance la génération.' "
         "WHERE status IN ('queued','running')")


init()


def agnes_key():
    return db.get_setting("agnes_api_key")


# ---------- appels réseau ----------
def _http(url, body=None, headers=None, timeout=120, tries=4):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(UA, **(headers or {}))
    if data is not None:
        h["Content-Type"] = "application/json"
    last = None
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = RuntimeError(f"HTTP {e.code} {e.read().decode('utf-8', 'ignore')[:200]}")
            if e.code in (401, 402, 403):
                raise RuntimeError("Clé Agnes refusée (HTTP %d) : vérifie-la dans Studio IA." % e.code) if "agnes" in url else last
            if e.code not in (408, 429, 500, 502, 503, 504):
                raise last
            wait = int(e.headers.get("Retry-After") or 0) or 6 * (attempt + 1)
            time.sleep(min(wait, 60))
        except Exception as e:  # réseau
            last = e
            time.sleep(4 * (attempt + 1))
    raise last


def _agnes(path, body, timeout=180):
    return json.loads(_http(AGNES + path, body, {"Authorization": "Bearer " + agnes_key()}, timeout))


def _json_from(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


def ask_json(prompt):
    """Texte → JSON : Agnes si une clé est enregistrée, sinon Gemini (clé déjà utilisée par ClipMaker)."""
    errs = []
    if agnes_key():
        for model in TXT_MODELS:
            try:
                d = _agnes("/chat/completions", {"model": model, "temperature": 0.9, "max_tokens": 3500,
                                                 "messages": [{"role": "user", "content": prompt}],
                                                 "chat_template_kwargs": {"enable_thinking": False}})
                return _json_from(d["choices"][0]["message"]["content"])
            except Exception as e:
                errs.append(f"{model} : {e}")
    if pipeline.gemini_key():
        import meta
        try:
            return _json_from(meta.gemini_json(prompt))
        except Exception as e:
            errs.append(f"Gemini : {e}")
    try:  # secours gratuit, sans clé (déjà utilisé par ClipMaker pour les images d'Actu)
        d = json.loads(_http("https://text.pollinations.ai/openai", {
            "model": "openai", "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}}, timeout=120, tries=2))
        return _json_from(d["choices"][0]["message"]["content"])
    except Exception as e:
        errs.append(f"Pollinations : {e}")
    raise RuntimeError("IA de texte indisponible pour l'instant, réessaie dans quelques minutes. (" + " ; ".join(errs)[:300] + ")")


# ---------- storyboard ----------
def write_board(brief):
    mode, n = brief["mode"], brief["shots"]
    if mode == "news":
        row = db.q("SELECT title, summary, link, source FROM news WHERE id=?", (brief.get("news_id"),), one=True)
        if not row:
            raise HTTPException(400, "Actu introuvable.")
        brief["news"] = {"title": row["title"], "link": row["link"], "source": row["source"]}
        subject = (f"Actualité à raconter (ne rien inventer au-delà de ce texte) :\nTitre : {row['title']}\n"
                   f"Résumé : {row['summary'] or ''}\nSource : {row['source']}\n"
                   "Règles : narration factuelle, au conditionnel si incertain. Images SYMBOLIQUES uniquement : "
                   "aucun visage de personne réelle reconnaissable, aucune fausse « photo » de l'événement, pas de texte dans l'image.")
    else:
        subject = "Idée du clip : " + (brief.get("idea") or "").strip()
    if brief.get("character"):
        subject += ("\nPersonnages présents dans les plans (mêmes visages partout, d'après une image de référence) : "
                    + brief["character"])
    if brief.get("fb"):  # leçons des stats de nos Pages : ce qui retient les 25-55 ans sur Facebook
        subject += """
Règles Facebook (ce qui fait des vues et des réactions sur nos Pages) :
- Une situation que TOUT LE MONDE a vécue, racontée comme une petite HISTOIRE avec une chute, pas une liste de faits.
- Plan 1 : on est DÉJÀ dans la situation (« Quand ta mère… », « Ce moment où… »), compréhensible sans le son.
- Une émotion claire : rire de reconnaissance (« c'est tellement moi »), tendresse ou surprise. Jamais méchant.
- La chute arrive au DERNIER plan, elle est drôle ou touchante, et donne envie de taguer quelqu'un.
- Légende : 1 phrase complice + un appel à taguer (« Tag celui/celle qui fait ça 😂👇 »).
- Les personnages sont TOUJOURS les mêmes d'un plan à l'autre (décris-les pareil dans chaque image_prompt)."""
    prompt = f"""Tu écris le storyboard d'un clip vertical 9:16 pour TikTok, Instagram Reels et Facebook Reels, en français.
{subject}

Contraintes :
- {n} plans, environ {brief['secs']} secondes chacun.
- Le plan 1 est une ACCROCHE qui donne envie de rester dans les 2 premières secondes.
- Chaque plan a une narration en voix off (1 à 2 phrases courtes, à l'oral, {max(8, brief['secs'] * 3)} mots maximum).
- Le dernier plan finit sur une question ou une chute qui pousse à commenter.
- Titre, narration, légende : en FRANÇAIS correct et naturel (accords, tutoiement cohérent), aucun mot anglais.
- "title" : 50 caractères max, 1 emoji, clair même sans le son (il est incrusté en haut de la vidéo).
- image_prompt en ANGLAIS, très visuel et précis (sujet, action, décor, lumière, cadrage vertical), sans texte dans l'image.
- motion en ANGLAIS : mouvement de caméra court pour animer le plan (ex. "slow push-in", "pan left").

Réponds en JSON uniquement :
{{"title": "titre court et accrocheur (max 70 caractères)",
  "caption": "légende du post (2 phrases max)",
  "hashtags": "#tag1 #tag2 #tag3 #tag4",
  "shots": [{{"narration": "...", "image_prompt": "...", "motion": "..."}}]}}"""
    b = ask_json(prompt)
    shots = [{"narration": str(s.get("narration") or "")[:400], "image_prompt": str(s.get("image_prompt") or "")[:1500],
              "motion": str(s.get("motion") or "slow push-in")[:200], "secs": brief["secs"]}
             for s in (b.get("shots") or [])][:n]
    if not shots:
        raise RuntimeError("L'IA n'a pas renvoyé de plans, réessaie.")
    return {"title": str(b.get("title") or "Clip IA")[:120], "caption": str(b.get("caption") or "")[:600],
            "hashtags": str(b.get("hashtags") or "")[:200], "shots": shots}


# ---------- images ----------
def _save_image(raw, out):
    from PIL import Image
    import io
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    W, H = 1080, 1920
    r = max(W / img.width, H / img.height)
    img = img.resize((int(img.width * r) + 1, int(img.height * r) + 1), Image.LANCZOS)
    x, y = (img.width - W) // 2, (img.height - H) // 2
    img.crop((x, y, x + W, y + H)).save(out, "JPEG", quality=92)


def make_image(prompt, out, ref=None):
    """Renvoie l'URL distante de l'image (utile pour l'animation Agnes) ou None si elle vient de Pollinations."""
    if agnes_key():
        body = {"model": IMG_MODEL, "prompt": prompt[:1900], "n": 1, "size": "1K", "ratio": "9:16",
                "extra_body": {"response_format": "url"}}
        if ref:
            body["extra_body"]["image"] = [ref]
        try:
            d = _agnes("/images/generations", body)
            it = (d.get("data") or [{}])[0]
            if it.get("url"):
                _save_image(_http(it["url"], timeout=120), out)
                return it["url"]
            if it.get("b64_json"):
                _save_image(base64.b64decode(it["b64_json"]), out)
                return None
            raise RuntimeError("pas d'image dans la réponse Agnes")
        except Exception as e:
            print("studio ia image agnes:", e)
            if ref:  # avec photo de référence, Pollinations ne garderait pas le visage : on préfère s'arrêter
                raise
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:1500])
           + f"?width=1080&height=1920&nologo=true&seed={uuid.uuid4().int % 99999}")
    for attempt in range(6):  # offre gratuite : 1 image toutes les 45 s par adresse IP → on attend le délai indiqué
        try:
            _save_image(_http(url, timeout=180, tries=2), out)
            return None
        except RuntimeError as e:
            m = re.search(r"Retry after (\d+)", str(e))
            if "402" not in str(e) or attempt == 5:
                raise
            time.sleep(int(m.group(1)) + 3 if m else 46)


# ---------- animation (Agnes vidéo) ----------
def animate(image_url, prompt, out, plan="free"):
    if plan == "plan":
        body = {"model": VID_MODELS["plan"], "prompt": prompt, "seconds": "10", "mode": "keyframe", "size": "720P",
                "aspect_ratio": "9:16", "first_frame": image_url}
    else:
        body = {"model": VID_MODELS["free"], "prompt": prompt, "num_frames": 97, "frame_rate": 12,
                "width": 480, "height": 854, "image": image_url}
    d = _agnes("/videos", body)
    vid = d.get("video_id") or d.get("id") or d.get("task_id") or (d.get("data") or {}).get("video_id") or (d.get("data") or {}).get("id")
    if not vid:
        raise RuntimeError("pas de video_id")
    ids = [vid]
    if vid.startswith("video_"):  # l'identifiant contient parfois l'identifiant interne, encodé en base64
        try:
            b = vid[6:] + "=" * (-len(vid[6:]) % 4)
            m = re.search(r"video_id:([^;]+)", base64.b64decode(b).decode("utf-8", "ignore"))
            if m and m.group(1).strip() != vid:
                ids.append(m.group(1).strip())
        except Exception:
            pass
    time.sleep(30 if plan != "plan" else 8)
    end, n = time.time() + 20 * 60, 0
    while time.time() < end:
        for i in ids:
            try:
                d = json.loads(_http(f"{AGNES_POLL}?video_id={urllib.parse.quote(i)}&model_name={VID_MODELS[plan]}",
                                     headers={"Authorization": "Bearer " + agnes_key()}, timeout=60, tries=2))
            except Exception:
                continue
            s = str(d.get("status") or d.get("state") or "").lower()
            if s in ("completed", "succeeded", "done", "success", "finished", "ready"):
                u = next((x for x in [(d.get(k) or {}).get(f) if isinstance(d.get(k), dict) else None
                                      for k in ("metadata", "output", "data") for f in ("url", "video_url")]
                          + [d.get("url"), d.get("video_url")] if x), None)
                if not u:
                    raise RuntimeError("vidéo terminée sans adresse")
                out.write_bytes(_http(u, timeout=300))
                return
            if s in ("failed", "error", "cancelled", "canceled", "rejected"):
                raise RuntimeError(str(d.get("error") or "échec de la génération")[:120])
            break
        n += 1
        time.sleep(min(20, 6 + n * 1.5))
    raise RuntimeError("animation trop longue (20 min)")


# ---------- voix off (Windows, hors ligne) ----------
def voices(items, folder):
    """items : [(texte, chemin_wav)]. Voix française « Hortense » de Windows, sinon la voix par défaut."""
    todo = [{"text": t, "out": str(p)} for t, p in items if t.strip()]
    if not todo:
        return
    lst = folder / "voix.json"
    lst.write_text(json.dumps(todo, ensure_ascii=False), encoding="utf-8")
    ps = folder / "voix.ps1"
    ps.write_text(
        "Add-Type -AssemblyName System.Speech\n"
        f"$j = Get-Content -Raw -Encoding UTF8 '{lst}' | ConvertFrom-Json\n"
        "foreach ($x in $j) {\n"
        "  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "  $fr = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'fr*' } | Select-Object -First 1\n"
        "  if ($fr) { $s.SelectVoice($fr.VoiceInfo.Name) }\n"
        "  $s.Rate = 1\n"
        "  $s.SetOutputToWaveFile($x.out)\n"
        "  $s.Speak($x.text)\n"
        "  $s.Dispose()\n"
        "}\n", encoding="utf-8-sig")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps)],
                       capture_output=True, text=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError("Voix off impossible : " + (r.stderr or r.stdout)[-200:])


def wav_len(p):
    try:
        with wave.open(str(p)) as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return 0.0


# ---------- montage ----------
def _label(folder):
    """Mention « Contenu généré par IA » (obligatoire sur TikTok, Meta et YouTube pour ce type d'images)."""
    from PIL import Image, ImageDraw, ImageFont
    p = folder / "label.png"
    f = ImageFont.truetype(str(FONT), 26)
    txt = "CONTENU GÉNÉRÉ PAR IA"
    w = int(ImageDraw.Draw(Image.new("RGBA", (1, 1))).textlength(txt, font=f)) + 36
    img = Image.new("RGBA", (w, 46), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, 45], radius=10, fill=(14, 14, 18, 200))
    d.text((18, 23), txt, font=f, fill=(255, 255, 255, 255), anchor="lm")
    img.save(p)
    return p


def _ff(args):
    r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", *args], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError("ffmpeg : " + r.stderr[-300:])


def segment(i, img, vid, wav, dur, label, out):
    """Un plan : 1080x1920, 30 i/s, son AAC stéréo (voix ou silence), mention IA en bas à gauche."""
    fr = int(round(dur * 30))
    if vid and vid.exists():
        inp = ["-stream_loop", "-1", "-i", str(vid)]
        v = "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1"
    else:  # effet Ken Burns : zoom avant / arrière en alternance, image agrandie d'abord (pas de tremblement)
        inp = ["-loop", "1", "-framerate", "30", "-i", str(img)]
        z = f"min(1+0.10*on/{fr},1.10)" if i % 2 == 0 else f"max(1.10-0.10*on/{fr},1)"
        v = (f"[0:v]scale=2160:3840,zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={fr}:s=1080x1920:fps=30,"
             "setsar=1")
    if wav and wav.exists():
        inp += ["-i", str(wav)]
        a = "[1:a]aresample=44100,aformat=channel_layouts=stereo,apad[a]"
    else:
        inp += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        a = "[1:a]anull[a]"
    inp += ["-i", str(label)]
    # mention en haut à gauche : en bas, la légende de TikTok / Reels la cacherait
    _ff([*inp, "-filter_complex", f"{v}[b];[b][2:v]overlay=36:36,format=yuv420p[v];{a}",
         "-map", "[v]", "-map", "[a]", "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-c:a", "aac", "-b:a", "160k", "-ar", "44100", str(out)])


# ---------- génération complète ----------
_q = queue.Queue()


def _set(pid, **f):
    db.update("ai_projects", pid, **f)


def run(pid):
    row = db.q("SELECT * FROM ai_projects WHERE id=?", (pid,), one=True)
    if not row:
        return
    brief, board = json.loads(row["brief"]), json.loads(row["board"])
    folder = DIR / pid
    shots = board["shots"]
    n = len(shots)
    try:
        style = STYLES.get(brief.get("style"), STYLES["cinema"])
        ref = None
        rf = folder / "ref.jpg" if (folder / "ref.jpg").exists() else Path(brief["cast_ref"]) if brief.get("cast_ref") else None
        if rf and rf.exists():  # photo de l'utilisateur, ou portrait de la famille récurrente du pilote
            ref = "data:image/jpeg;base64," + base64.b64encode(rf.read_bytes()).decode()
        # 1. images (celles déjà faites et inchangées sont gardées)
        for i, s in enumerate(shots):
            p = folder / f"plan{i}.jpg"
            key = s["image_prompt"] + "|" + style
            if p.exists() and s.get("_img_key") == key:
                continue
            _set(pid, status="running", stage=f"Image {i + 1}/{n}", progress=i / n * 0.5)
            s["_url"] = make_image(f"{s['image_prompt']}. Style: {style}. Vertical 9:16 composition, no text, no watermark.", p, ref)
            s["_img_key"] = key
            (folder / f"plan{i}.mp4").unlink(missing_ok=True)  # nouvelle image : ancienne animation périmée
            _set(pid, board=db.dumps(board))
        # 2. animation (option, clé Agnes et image hébergée chez Agnes)
        warn = []
        if brief.get("animate") and agnes_key():
            for i, s in enumerate(shots):
                mp4 = folder / f"plan{i}.mp4"
                if mp4.exists():
                    continue
                if not s.get("_url"):
                    warn.append(f"plan {i + 1} non animé (image hors Agnes)")
                    continue
                _set(pid, stage=f"Animation du plan {i + 1}/{n} (quelques minutes)", progress=0.5 + i / n * 0.3)
                for attempt in range(8):  # « video queue is full » (24/11) : on patiente au lieu d'abandonner
                    try:
                        animate(s["_url"], f"{s['image_prompt']}. Camera: {s['motion']}. {style}. No speech, no music, "
                                           "no on-screen text. Keep identity and style of the first frame.",
                                mp4, db.get_setting("agnes_video_plan") or "free")
                        break
                    except Exception as e:
                        busy = "queue" in str(e) or "503" in str(e) or "429" in str(e)
                        if not busy or attempt == 7:  # pas bloquant ici : le plan garderait l'effet de zoom
                            warn.append(f"plan {i + 1} non animé ({str(e)[:80]})")
                            break
                        _set(pid, stage=f"Animation du plan {i + 1}/{n} : file Agnes pleine, nouvel essai dans 3 min")
                        time.sleep(180)
            # pilote Facebook : jamais de diaporama d'images (demande du 24/11) ; le projet sera relancé plus tard,
            # images et plans déjà animés gardés
            if brief.get("pilot") and any(not (folder / f"plan{i}.mp4").exists() for i in range(n)):
                raise RuntimeError("Animation incomplète : " + " ; ".join(warn)[:300])
        # 3. voix off
        _set(pid, stage="Voix off", progress=0.82)
        for w in folder.glob("voix*.wav"):
            w.unlink()
        if brief.get("voice", True):
            voices([(s["narration"], folder / f"voix{i}.wav") for i, s in enumerate(shots)], folder)
        # 4. montage
        label = _label(folder)
        parts, total = [], 0.0
        for i, s in enumerate(shots):
            _set(pid, stage=f"Montage du plan {i + 1}/{n}", progress=0.85 + i / n * 0.1)
            wav = folder / f"voix{i}.wav"
            dur = max(float(s.get("secs") or 4), wav_len(wav) + 0.5 if wav.exists() else 0, 2.0)
            seg = folder / f"seg{i}.mp4"
            segment(i, folder / f"plan{i}.jpg", folder / f"plan{i}.mp4", wav, dur, label, seg)
            parts.append(seg)
            total += dur
        lst = folder / "concat.txt"
        lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
        final = folder / "montage.mp4"
        _ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)])
        for p in parts:
            p.unlink(missing_ok=True)
        # 5. le pipeline habituel en fait un clip : transcription de la voix → sous-titres mot à mot, titre, rendu
        #    titre, légende et hashtags du storyboard écrits d'avance (plan.json) : pas de nouvel appel à Gemini
        _set(pid, stage="Envoi dans ClipMaker", progress=0.97)
        sid = uuid.uuid4().hex[:10]
        sdir = pipeline.JOBS_DIR / sid
        sdir.mkdir()
        shutil.copy(final, sdir / "source.mp4")
        shutil.copy(folder / "plan0.jpg", sdir / "thumb.jpg")
        desc = board["caption"]
        if brief.get("news"):
            desc += f"\nSource : {brief['news']['source']} {brief['news']['link']}".rstrip()
        (sdir / "plan.json").write_text(json.dumps([{
            "start": 0.0, "end": round(total, 2), "title": board["title"], "titles": [board["title"]],
            "description": desc.strip(), "hashtags": board["hashtags"], "score": 8.0, "hook": "", "keywords": []}],
            ensure_ascii=False), encoding="utf-8")
        opts = {"n": 1, "dmin": 3, "dmax": 600, "mode": "crop", "lang": "fr", "fixed": [[0.0, round(total, 2), 8.0]],
                "account_id": brief.get("account_id") or None, "reels": False, "autoclips": False, "auto_tiktok": False,
                "angle": None, "credits": None, "ai_project": pid}
        db.x("INSERT INTO sources(id,filename,status,stage,progress,opts,created_at,title,creator,people,thumb) "
             "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
             (sid, f"IA - {board['title']}.mp4", "queued", "En attente", 0, db.dumps(opts), db.now(),
              board["title"], "Studio IA", db.dumps([]), "thumb.jpg"))
        pipeline.enqueue_source(sid)
        _set(pid, status="done", stage="Terminé", progress=1, source_id=sid,
             error=("Attention : " + " ; ".join(warn)) if warn else None)
    except Exception as e:
        _set(pid, status="error", stage="Erreur", error=str(e)[-600:])


def _worker():
    while True:
        pid = _q.get()
        try:
            run(pid)
        except Exception as e:
            print("studio ia:", e)


threading.Thread(target=_worker, daemon=True).start()


# ---------- Facebook d'abord : programmation des reels IA + pilote automatique ----------
# Créneaux à part de ceux des Pages à thème (12 h 30, 18 h 30, 21 h) : les reels IA ne prennent pas leur place.
# 19 h 45 : soirée (forte audience), à 1 h 15 des reels de 18 h 30 et de 21 h
# 24/11 : 1 vraie vidéo IA par jour à 15 h 45 (entre les 2 clips humour de 12 h 30 et 19 h, 3 h 15 d'écart)
FB_SLOTS = [(15, 45), (10, 0), (21, 45)]
FB_DAYS = 2
_tick = {"last": 0.0, "busy": False}
# Famille récurrente : les mêmes visages dans chaque reel, on s'y attache et on revient (format « série »).
DEFAULT_CAST = ("La famille Martin, Français de classe moyenne : Sophie (la mère, 42 ans, cheveux châtains en carré, "
                "pull beige), Karim (le père, 44 ans, barbe courte poivre et sel, chemise à carreaux bleue), Léa (15 ans, "
                "longs cheveux bruns, sweat à capuche violet, toujours sur son téléphone), Hugo (8 ans, cheveux roux en "
                "bataille, t-shirt rayé jaune) et Mamie Jacqueline (72 ans, cheveux blancs courts, lunettes rondes, "
                "gilet rouge).")


def cast_ref(text):
    """Portrait de référence de la famille (fait une fois avec Agnes, refait si la description change)."""
    import hashlib
    if not (text.strip() and agnes_key()):
        return None
    p = DIR / f"_famille_{hashlib.md5(text.encode()).hexdigest()[:8]}.jpg"
    if not p.exists():
        make_image("Cinematic family portrait, all characters standing side by side facing the camera, full faces clearly "
                   f"visible, neutral cozy living room, soft natural light, photorealistic. Characters: {text}", p)
    return str(p)


def fb_settings():
    try:
        s = json.loads(db.get_setting("ia_fb") or "{}")
    except Exception:
        s = {}
    return {"on": bool(s.get("on")), "account_id": s.get("account_id"), "theme": s.get("theme") or "",
            "cast": s.get("cast") if s.get("cast") is not None else DEFAULT_CAST,
            "per_day": max(1, min(int(s.get("per_day") or 1), len(FB_SLOTS))), "style": s.get("style") or "cinema",
            "animate": bool(s.get("animate")), "shots": max(3, min(int(s.get("shots") or 5), 8))}


def fb_free_slots(acc_id, per_day):
    """Créneaux IA libres sur la Page (aucun reel à moins d'une heure, quelle que soit son origine)."""
    import reels
    from datetime import datetime, timedelta
    now, taken = time.time(), reels._taken(acc_id)
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for k in range(FB_DAYS + 1):
        for h, m in FB_SLOTS[:per_day]:
            ts = (base + timedelta(days=k)).replace(hour=h, minute=m).timestamp()
            # 3 h mini avec TOUT autre reel de la Page (demande du 24/11 : posts bien espacés)
            if now + 30 * 60 <= ts <= now + FB_DAYS * 86400 and not any(abs(ts - t) < reels.FB_GAP for t in taken):
                out.append(ts)
    return out


def _clip_of(row):
    if not row.get("source_id"):
        return None
    s = db.q("SELECT status FROM sources WHERE id=?", (row["source_id"],), one=True)
    if not s or s["status"] != "done":
        return None
    return db.q("SELECT * FROM clips WHERE source_id=? AND file IS NOT NULL AND COALESCE(rendering,0)=0 ORDER BY idx LIMIT 1",
                (row["source_id"],), one=True)


def schedule_fb(pid, acc_id, when=None):
    """Programme le clip du projet en reel sur la Page (chez Facebook : il sort même PC éteint).
    Renvoie l'heure choisie, ou None si le clip n'est pas encore prêt (il partira dès qu'il l'est)."""
    import app
    from datetime import datetime
    row = db.q("SELECT * FROM ai_projects WHERE id=?", (pid,), one=True)
    acc = db.q("SELECT * FROM accounts WHERE id=? AND platform='facebook'", (acc_id,), one=True)
    if not row or not acc:
        raise HTTPException(400, "Projet ou Page Facebook introuvable.")
    brief = json.loads(row["brief"])
    clip = _clip_of(row)
    if not clip:
        brief.update(fb_auto=True, account_id=acc["id"])
        db.update("ai_projects", pid, brief=db.dumps(brief))
        return None
    if not when:
        free = fb_free_slots(acc["id"], len(FB_SLOTS))
        if not free:
            raise HTTPException(409, "Aucun créneau IA libre sur cette Page dans les 2 prochains jours.")
        when = free[0]
    db.update("clips", clip["id"], account_id=acc["id"])
    r = app.publish_clip(clip["id"], {"account_id": acc["id"], "privacy": "public",
                                      "when": datetime.fromtimestamp(when).strftime("%Y-%m-%dT%H:%M")})
    brief.update(fb_auto=False, fb_pub=r["id"], fb_when=when, account_id=acc["id"])
    db.update("ai_projects", pid, brief=db.dumps(brief))
    return when


def _pilot_titles(n=15):
    return [json.loads(r["board"]).get("title", "") for r in
            db.q("SELECT board FROM ai_projects ORDER BY created_at DESC LIMIT ?", (n,))]


def pilot_once():
    """Un reel IA de plus pour la Page si un créneau IA reste libre (un projet du pilote à la fois)."""
    s = fb_settings()
    acc = db.q("SELECT * FROM accounts WHERE id=? AND platform='facebook'", (s["account_id"],), one=True) if s["account_id"] else None
    if not (s["on"] and acc and s["theme"].strip()):
        return None
    pend = [r for r in db.q("SELECT id, status, brief FROM ai_projects WHERE status NOT IN ('error')")
            if json.loads(r["brief"]).get("pilot") and json.loads(r["brief"]).get("fb_auto")]
    if pend or not fb_free_slots(acc["id"], s["per_day"]):
        return None
    # projet dont l'animation n'a pas pu finir (file Agnes pleine) : on le relance toutes les 30 min pendant 24 h,
    # plutôt que d'en refaire un (les images sont déjà payées)
    for r in db.q("SELECT id, created_at, brief, error FROM ai_projects WHERE status='error' AND error LIKE 'Animation incomplète%' "
                  "AND created_at > ? ORDER BY created_at", (time.time() - 86400,)):
        b = json.loads(r["brief"])
        if b.get("pilot") and time.time() - b.get("_retry_at", 0) > 1800:
            b["_retry_at"] = time.time()
            db.update("ai_projects", r["id"], brief=db.dumps(b), status="queued", stage="Nouvel essai d'animation", error=None)
            _q.put(r["id"])
            return r["id"]
        if b.get("pilot"):
            return None  # un projet attend son prochain essai : pas de nouveau projet en attendant
    last = db.q("SELECT status, created_at, brief FROM ai_projects ORDER BY created_at DESC LIMIT 1", one=True)
    if last and last["status"] == "error" and json.loads(last["brief"]).get("pilot") and time.time() - last["created_at"] < 3600:
        return None  # dernier essai du pilote en échec (IA indisponible…) : on attend une heure avant de réessayer
    brief = {"mode": "idea", "pilot": True, "fb": True, "fb_auto": True, "account_id": acc["id"], "style": s["style"],
             "shots": s["shots"], "secs": 4, "voice": True, "animate": s["animate"], "character": s["cast"],
             "cast_ref": cast_ref(s["cast"]),
             "idea": (f"Thème de la Page Facebook : {s['theme']}\n"  # sans le nom de la Page (« GTA 6 FR » finissait en hashtag)
                      "Choisis toi-même UN sujet précis, nouveau, qui marche en reel Facebook (public 25-55 ans, souvent "
                      "sans le son, qui partage ce qui est surprenant, émouvant ou drôle). Rien de politique, aucune "
                      "personne réelle, aucun fait inventé présenté comme vrai.\nSujets déjà faits (à ne pas refaire) : "
                      + " | ".join(t for t in _pilot_titles() if t))}
    board = write_board(brief)
    if not board.get("title") or board["title"] == "Clip IA":  # titre de secours : on ne publie pas « Clip IA »
        return None
    pid = uuid.uuid4().hex[:10]
    (DIR / pid).mkdir()
    db.x("INSERT INTO ai_projects(id,created_at,status,stage,progress,brief,board) VALUES(?,?,?,?,?,?,?)",
         (pid, db.now(), "queued", "En attente", 0, db.dumps(brief), db.dumps(board)))
    _q.put(pid)
    return pid


def _tick_run():
    try:
        # clips IA prêts dont la programmation Facebook est demandée
        for r in db.q("SELECT * FROM ai_projects WHERE status='done'"):
            b = json.loads(r["brief"])
            if b.get("fb_auto") and b.get("account_id") and _clip_of(r):
                try:
                    when = schedule_fb(r["id"], b["account_id"])
                    import notify
                    from datetime import datetime
                    notify.send("published", "Reel IA programmé sur Facebook",
                                f"{json.loads(r['board'])['title'][:80]} · {datetime.fromtimestamp(when):%d/%m %H:%M}",
                                "#/ia", "film")
                except Exception as e:
                    print("studio ia facebook:", getattr(e, "detail", e))
                    b["fb_auto"] = False
                    db.update("ai_projects", r["id"], brief=db.dumps(b),
                              error="Programmation Facebook impossible : " + str(getattr(e, "detail", e))[:200])
        pilot_once()
    except Exception as e:
        print("studio ia pilote:", e)
    finally:
        _tick["busy"] = False


def tick():
    """Appelé par le planificateur toutes les 30 s ; travaille au plus toutes les 2 min."""
    if _tick["busy"] or time.time() - _tick["last"] < 120:
        return
    _tick.update(busy=True, last=time.time())
    threading.Thread(target=_tick_run, daemon=True).start()


# ---------- API ----------
def _out(r):
    r = dict(r)
    r["brief"] = json.loads(r["brief"] or "{}")
    board = json.loads(r["board"] or "{}")
    v = int(r.get("created_at") or 0)
    for i, s in enumerate(board.get("shots") or []):
        p = DIR / r["id"] / f"plan{i}.jpg"
        s["img"] = f"/api/ia/{r['id']}/media/plan{i}.jpg?v={int(p.stat().st_mtime)}" if p.exists() else None
        m = DIR / r["id"] / f"plan{i}.mp4"
        s["video"] = f"/api/ia/{r['id']}/media/plan{i}.mp4?v={int(m.stat().st_mtime)}" if m.exists() else None
        for k in [k for k in s if k.startswith("_")]:
            s.pop(k)
    r["board"] = board
    r["has_ref"] = (DIR / r["id"] / "ref.jpg").exists()
    r["montage"] = f"/api/ia/{r['id']}/media/montage.mp4?v={v}" if (DIR / r["id"] / "montage.mp4").exists() else None
    return r


@router.get("/api/ia")
def overview():
    news = db.q("SELECT id, title, source, published FROM news WHERE status != 'ignored' ORDER BY published DESC LIMIT 40")
    pages = db.q("SELECT id, name, followers FROM accounts WHERE platform='facebook' ORDER BY followers DESC")
    upcoming = db.q("""SELECT p.id, p.status, p.scheduled_at, p.error, p.url, c.title, a.name AS page
                       FROM publications p JOIN clips c ON c.id=p.clip_id JOIN sources s ON s.id=c.source_id
                       JOIN accounts a ON a.id=p.account_id
                       WHERE a.platform='facebook' AND s.creator='Studio IA' ORDER BY COALESCE(p.scheduled_at, p.created_at) DESC LIMIT 20""")
    s = fb_settings()
    return {"projects": [_out(r) for r in db.q("SELECT * FROM ai_projects ORDER BY created_at DESC LIMIT 30")],
            "agnes": bool(agnes_key()), "gemini": bool(pipeline.gemini_key()), "news": news,
            "styles": [{"id": k, "label": v} for k, v in STYLE_LABELS.items()],
            "video_plan": db.get_setting("agnes_video_plan") or "free",
            "fb": dict(s, pages=pages, reels=upcoming, slots=[f"{h} h {m:02d}" for h, m in FB_SLOTS],
                       free=len(fb_free_slots(s["account_id"], s["per_day"])) if s["account_id"] else 0)}


@router.post("/api/ia/fb")
def fb_save(body: dict = Body(...)):
    s = fb_settings()
    for k in ("on", "animate"):
        if k in body:
            s[k] = bool(body[k])
    if "account_id" in body:
        acc = db.q("SELECT id FROM accounts WHERE id=? AND platform='facebook'", (body["account_id"],), one=True)
        s["account_id"] = acc["id"] if acc else None
    if "theme" in body:
        s["theme"] = str(body["theme"])[:600]
    if "cast" in body:
        s["cast"] = str(body["cast"])[:800]
    if body.get("style") in STYLES:
        s["style"] = body["style"]
    for k, lo, hi in (("per_day", 1, len(FB_SLOTS)), ("shots", 3, 8)):
        if k in body:
            s[k] = max(lo, min(int(body[k] or lo), hi))
    if s["on"] and not (s["account_id"] and s["theme"].strip()):
        raise HTTPException(400, "Choisis la Page et écris le thème avant d'activer le pilote.")
    db.set_setting("ia_fb", db.dumps(s))
    if s["on"]:
        _tick["last"] = 0  # premier passage tout de suite
    return fb_settings()


@router.post("/api/ia/{pid}/facebook")
def fb_schedule(pid: str, body: dict = Body(...)):
    when = None
    if body.get("when"):  # « 2026-11-25T18:30 » (heure locale du PC)
        from datetime import datetime
        when = datetime.fromisoformat(body["when"]).timestamp()
        if when < time.time() + 15 * 60:
            raise HTTPException(400, "Choisis une heure au moins 15 minutes plus tard.")
    w = schedule_fb(pid, int(body.get("account_id") or 0), when)
    return {"when": w, "waiting": w is None}


@router.post("/api/ia/settings")
def ia_settings(body: dict = Body(...)):
    if "agnes_api_key" in body and not str(body["agnes_api_key"]).startswith("••••"):
        db.set_setting("agnes_api_key", str(body["agnes_api_key"]).strip())
    if body.get("video_plan") in VID_MODELS:
        db.set_setting("agnes_video_plan", body["video_plan"])
    return {"ok": True}


@router.post("/api/ia")
def create(body: dict = Body(...)):
    mode = body.get("mode") if body.get("mode") in ("idea", "news", "photo") else "idea"
    brief = {"mode": mode, "idea": str(body.get("idea") or "")[:2000], "news_id": body.get("news_id"),
             "character": str(body.get("character") or "")[:500],
             "style": body.get("style") if body.get("style") in STYLES else "cinema",
             "shots": max(2, min(int(body.get("shots") or 5), 10)), "secs": max(3, min(int(body.get("secs") or 4), 10)),
             "voice": bool(body.get("voice", True)), "animate": bool(body.get("animate")),
             "account_id": int(body["account_id"]) if body.get("account_id") else None}
    # Page Facebook choisie + case cochée : le reel est programmé dès que le clip est prêt
    if brief["account_id"] and body.get("fb_auto") and db.q("SELECT 1 FROM accounts WHERE id=? AND platform='facebook'",
                                                            (brief["account_id"],), one=True):
        brief["fb_auto"] = brief["fb"] = True
    if mode in ("idea", "photo") and not brief["idea"].strip():
        raise HTTPException(400, "Écris d'abord l'idée du clip.")
    if mode == "photo" and not body.get("photo"):
        raise HTTPException(400, "Choisis une photo de référence.")
    try:
        board = write_board(brief)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Storyboard impossible : {str(e)[:300]}")
    pid = uuid.uuid4().hex[:10]
    folder = DIR / pid
    folder.mkdir()
    if mode == "photo":
        try:
            raw = base64.b64decode(str(body["photo"]).split(",", 1)[-1])
            _save_ref(raw, folder / "ref.jpg")
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(400, "Photo illisible (JPG ou PNG).")
    db.x("INSERT INTO ai_projects(id,created_at,status,stage,progress,brief,board) VALUES(?,?,?,?,?,?,?)",
         (pid, db.now(), "draft", "Storyboard à relire", 0, db.dumps(brief), db.dumps(board)))
    return _out(db.q("SELECT * FROM ai_projects WHERE id=?", (pid,), one=True))


def _save_ref(raw, out):
    from PIL import Image
    import io
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img.thumbnail((1024, 1024))
    img.save(out, "JPEG", quality=88)


@router.patch("/api/ia/{pid}")
def edit(pid: str, body: dict = Body(...)):
    row = db.q("SELECT * FROM ai_projects WHERE id=?", (pid,), one=True)
    if not row:
        raise HTTPException(404)
    if row["status"] in ("queued", "running"):
        raise HTTPException(409, "Génération en cours : attends la fin pour modifier.")
    old = json.loads(row["board"])
    new = body.get("board") or {}
    board = {"title": str(new.get("title", old["title"]))[:120], "caption": str(new.get("caption", old["caption"]))[:600],
             "hashtags": str(new.get("hashtags", old["hashtags"]))[:200], "shots": []}
    olds = old.get("shots") or []
    folder = DIR / pid
    moves = []  # plans déplacés, ajoutés ou supprimés : chaque image suit son plan (« from » = ancienne place)
    for i, s in enumerate((new.get("shots") or olds)[:12]):
        f = s.get("from", i if not new.get("shots") else None)
        o = olds[f] if isinstance(f, int) and 0 <= f < len(olds) else {}
        keep = {k: v for k, v in o.items() if k.startswith("_")}  # image déjà faite : gardée si le prompt ne change pas
        if keep:
            moves.append((f, i))
        board["shots"].append(dict(keep, narration=str(s.get("narration") or "")[:400],
                                   image_prompt=str(s.get("image_prompt") or "")[:1500],
                                   motion=str(s.get("motion") or "slow push-in")[:200],
                                   secs=max(2, min(float(s.get("secs") or 4), 12))))
    for f, i in moves:
        for ext in (".jpg", ".mp4"):
            if (folder / f"plan{f}{ext}").exists():
                shutil.copy(folder / f"plan{f}{ext}", folder / f"tmp{i}{ext}")
    for p in list(folder.glob("plan*.jpg")) + list(folder.glob("plan*.mp4")):
        p.unlink()
    for p in list(folder.glob("tmp*.jpg")) + list(folder.glob("tmp*.mp4")):
        p.rename(folder / ("plan" + p.name[3:]))
    brief = json.loads(row["brief"])
    for k in ("voice", "animate"):
        if k in body:
            brief[k] = bool(body[k])
    if body.get("style") in STYLES:
        brief["style"] = body["style"]
    db.update("ai_projects", pid, board=db.dumps(board), brief=db.dumps(brief))
    return _out(db.q("SELECT * FROM ai_projects WHERE id=?", (pid,), one=True))


@router.post("/api/ia/{pid}/render")
def render(pid: str):
    row = db.q("SELECT status FROM ai_projects WHERE id=?", (pid,), one=True)
    if not row:
        raise HTTPException(404)
    if row["status"] in ("queued", "running"):
        return {"ok": True}
    db.update("ai_projects", pid, status="queued", stage="En attente", progress=0, error=None, source_id=None)
    _q.put(pid)
    return {"ok": True}


@router.post("/api/ia/{pid}/reimage/{i}")
def reimage(pid: str, i: int):
    """Refaire une seule image (au prochain « Générer le clip »)."""
    for ext in (".jpg", ".mp4"):
        (DIR / pid / f"plan{i}{ext}").unlink(missing_ok=True)
    return {"ok": True}


@router.get("/api/ia/{pid}/media/{name}")
def media(pid: str, name: str):
    p = (DIR / pid / name).resolve()
    if DIR.resolve() not in p.parents or not re.fullmatch(r"(plan\d+\.(jpg|mp4)|montage\.mp4|ref\.jpg)", name) or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="video/mp4" if p.suffix == ".mp4" else "image/jpeg")


@router.delete("/api/ia/{pid}")
def delete(pid: str):
    row = db.q("SELECT status FROM ai_projects WHERE id=?", (pid,), one=True)
    if row and row["status"] in ("queued", "running"):
        raise HTTPException(409, "Génération en cours : attends la fin pour supprimer.")
    db.x("DELETE FROM ai_projects WHERE id=?", (pid,))
    shutil.rmtree(DIR / pid, ignore_errors=True)  # le clip déjà envoyé dans la Bibliothèque reste
    return {"ok": True}
