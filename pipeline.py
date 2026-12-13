"""Transcription, choix des moments (Gemini), rendu ffmpeg des clips verticaux."""
import json, os, queue, re, shutil, subprocess, threading, time, urllib.error, urllib.request, uuid, wave
from pathlib import Path

import imageio_ffmpeg

import db, edits, importer, meta, montage, notify, sfx, styles, titlecard

ROOT = Path(__file__).parent
JOBS_DIR = ROOT / "jobs"
JOBS_DIR.mkdir(exist_ok=True)
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
FONT_FILE = Path("C:/Windows/Fonts/ariblk.ttf")
FONT = "Arial Black"
_model = None


# ---------- annulation d'une vidéo en cours ----------
CANCELLED = set()
PAUSED = set()                  # pause demandée : le traitement s'arrête à la prochaine étape, tout est gardé


class Cancelled(Exception):
    pass


class Paused(Exception):
    pass


def check_cancel(sid):
    """Arrête le traitement si la vidéo a été supprimée (ou mise en pause) pendant qu'il tournait."""
    if sid in CANCELLED:
        raise Cancelled(sid)
    if sid in PAUSED:
        raise Paused(sid)


def gemini_key():
    return os.environ.get("GEMINI_API_KEY") or db.get_setting("gemini_api_key")


# ---------- transcription ----------
def get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(os.environ.get("WHISPER_MODEL", "small"), device="cpu", compute_type="int8")
    return _model


SR = 16000


def _save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)  # écriture atomique : jamais de fichier à moitié écrit si le PC s'arrête


def transcribe(sid, path, lang):
    """Transcrit la vidéo en sauvegardant l'avancement (segs.partial.json) toutes les ~15 s.
    Après un redémarrage, la transcription reprend à la fin du dernier passage sauvegardé."""
    wav = Path(path).with_name("audio.wav")
    partial = Path(path).with_name("segs.partial.json")
    if not (wav.exists() and partial.exists()):  # le son n'est réutilisé que pour une reprise
        tmp = wav.with_name("audio.tmp.wav")
        subprocess.run([FFMPEG, "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), str(tmp)],
                       capture_output=True, check=True)
        os.replace(tmp, wav)
    import numpy as np
    with wave.open(str(wav)) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    total = len(audio) / SR
    state = {"segs": [], "lang": lang or None}
    if partial.exists():
        try:
            state = json.loads(partial.read_text(encoding="utf-8"))
        except Exception:
            state = {"segs": [], "lang": lang or None}
    out = state["segs"]
    offset = out[-1]["e"] if out else 0.0
    if offset >= total - 1:
        partial.unlink(missing_ok=True)
        return out, total
    db.update("sources", sid, progress=min(0.99, offset / max(total, 1)))
    # contexte : les dernières phrases déjà transcrites, pour garder le même vocabulaire et la ponctuation
    prompt = " ".join(s["t"] for s in out[-3:])[-220:] or None
    segments, info = get_model().transcribe(audio[int(offset * SR):], language=state.get("lang"),
                                            word_timestamps=True, vad_filter=True, initial_prompt=prompt)
    state["lang"] = state.get("lang") or info.language
    last_save = time.time()
    for s in segments:
        words = [{"w": w.word.strip(), "s": w.start + offset, "e": w.end + offset}
                 for w in (s.words or []) if w.word.strip()]
        out.append({"s": s.start + offset, "e": s.end + offset, "t": s.text.strip(), "words": words})
        try:
            check_cancel(sid)
        except Paused:  # pause : on sauvegarde où on en est, la reprise repartira d'ici
            _save_json(partial, state)
            raise
        db.update("sources", sid, progress=min(0.99, (s.end + offset) / max(total, 1)))
        if time.time() - last_save > 15:
            _save_json(partial, state)
            last_save = time.time()
    partial.unlink(missing_ok=True)
    return out, total


# ---------- choix des clips ----------
def _titles_hint():
    """Titres qui ont fait le plus de vues sur tes comptes (rien tant qu'il y en a moins de 3)."""
    try:
        import extras
        return extras.titles_hint()
    except Exception:
        return ""


EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")


def _emoji_hint():
    """Consigne pour varier les emojis : ceux trop utilisés dans les derniers titres sont à éviter."""
    from collections import Counter
    recent = [r["title"] or "" for r in db.q("SELECT title FROM clips ORDER BY id DESC LIMIT 30")]
    used = Counter(e for t in recent for e in EMOJI_RE.findall(t))
    over = [e for e, k in used.most_common(4) if k >= 2]
    return ("Emojis : choisis-le selon l'émotion réelle du moment (choc 😳🤯, rire 🤣💀, malaise 😬🫠, colère 😤, "
            "admiration 🤩🐐, argent 💸, danger ⚠️🚨, mystère 👀🤫, défi 💪, triste 🥲…), un emoji différent pour chaque clip, "
            "et parfois aucun." + (f" Évite {' '.join(over)} : déjà trop utilisés dans mes derniers titres." if over else ""))


def _vary_emojis(clips):
    """Deux clips de la même vidéo ne gardent pas le même emoji : on prend un titre alternatif qui en a un autre."""
    seen = set()
    for c in clips:
        es = EMOJI_RE.findall(c["title"])
        if es and es[0] in seen:
            alt = next((t for t in c.get("titles") or [] if not (set(EMOJI_RE.findall(t)) & seen)), None)
            if alt:
                c["title"] = alt
        seen.update(EMOJI_RE.findall(c["title"]))
    return clips


def _account_hint(account_id):
    try:
        import features
        return features.account_hint(int(account_id)) if account_id else ""
    except Exception:
        return ""


NO_AUTO = ("\nLe titre ne doit JAMAIS ressembler à une étiquette automatique (« moment fort », « moments forts », "
           "« extrait », « clip », « best-of », « compilation », parenthèses) ni recopier une phrase de la transcription : "
           "il raconte ce qui se passe, comme l'écrirait un humain.")


def creator_hint(creator, name_it=None):
    """Demande du 24/11 : le nom du youtubeur / streamer dans une partie des titres, avec ce qui lui arrive.
    name_it=None : un clip sur deux (choix de Gemini) ; True : ce titre-là ; False : pas de nom."""
    if not creator:
        return NO_AUTO
    ex = f"« {creator} se fait courser par toute la police 😭 », « {creator} n'en revient pas de ce qu'il voit 🤯 »"
    if name_it is None:
        return (NO_AUTO + f"\nLe créateur / streamer de la vidéo est {creator}. Pour environ UN CLIP SUR DEUX, le \"title\" "
                f"commence par son nom et dit ce qui lui arrive ou ce qu'il fait (ex. {ex}) ; les autres titres sans son nom.")
    if name_it:
        return (NO_AUTO + f"\nLe créateur / streamer est {creator}. Le PREMIER titre commence par son nom et dit ce qui lui "
                f"arrive ou ce qu'il fait (ex. {ex}) ; les 2 autres sans son nom.")
    return NO_AUTO + f"\nLe créateur / streamer est {creator} : ne mets pas son nom dans les titres."


def pick_clips_gemini(segs, n, dmin, dmax, duration, account_id=None, angle=None, creator=""):
    transcript = "\n".join(f"[{s['s']:.1f}-{s['e']:.1f}] {s['t']}" for s in segs)
    angle_txt = ("\n" + angle + "\n") if angle else ""  # consigne éditoriale de la vidéo (ex. reels politiques)
    angle_txt += creator_hint(creator) + "\n"
    prompt = f"""Tu es un monteur expert en contenus courts viraux (TikTok, YouTube Shorts, Reels).
Voici la transcription horodatée (secondes) d'une vidéo de {duration:.0f}s.
Choisis EXACTEMENT {n} moments différents (moins seulement si la vidéo est trop courte pour en contenir {n})
qui feraient le plus de vues : une idée complète avec une accroche forte
dès les 2 premières secondes (question, affirmation choc, situation drôle ou tendue), puis une chute.
Chaque clip dure entre {dmin} et {dmax} secondes, commence et finit sur des bornes de segments,
sans chevauchement. Ne commence jamais par une phrase molle ("donc", "euh", "en fait").
Pour chaque clip :
- "title" : texte affiché en haut de la vidéo, max 60 caractères, qui décrit la situation et crée la
  curiosité (ex : "Quand le client réalise qu'il a tout cassé"), langue de la vidéo, un emoji max ;
- "titles" : 3 titres alternatifs sur des angles différents (1. curiosité/situation, 2. question,
  3. affirmation choc), mêmes règles ; le premier peut être identique à "title" ;
- "description" : légende de publication, 1 à 2 phrases, qui donne envie de regarder jusqu'au bout ;
- "hashtags" : 3 à 5 hashtags pertinents (avec #), séparés par des espaces ;
- "score" : ton estimation du potentiel viral de 1 à 10 ;
- "hook" : la phrase la plus forte du clip, 5 à 14 mots COPIÉS MOT POUR MOT de la transcription, prise
  après le début du clip : elle sera montrée en ouverture (« cold open ») avant que le clip reprenne du début ;
  "" si rien ne s'y prête ;
- "keywords" : 4 à 8 mots importants du clip (chiffres, noms, mots forts) à colorer dans les sous-titres ;
- "parts" (facultatif, au plus 2 clips par vidéo) : si une histoire vraiment captivante ne tient pas en
  {dmax} s, propose-la en série : "start"/"end" couvrent toute l'histoire et "parts" donne 2 à 3 morceaux
  [[début, fin], ...] de {dmin} à {dmax} s chacun, qui se suivent, chacun coupé sur une phrase qui donne
  envie de voir la suite. Sinon n'ajoute pas "parts".
{_emoji_hint()}
{_titles_hint()}{_account_hint(account_id)}{angle_txt}
Réponds UNIQUEMENT avec du JSON :
[{{"start": 12.0, "end": 55.2, "title": "...", "titles": ["...", "...", "..."], "description": "...", "hashtags": "#a #b", "score": 8, "hook": "...", "keywords": ["...", "..."]}}]

{transcript}"""
    txt = meta.gemini_json(prompt)
    data = json.loads(txt[txt.index("["): txt.rindex("]") + 1])
    out = []
    for c in data:
        base = {"title": str(c["title"]), "titles": [str(t) for t in (c.get("titles") or []) if t][:3],
                "description": str(c.get("description", "")), "hashtags": str(c.get("hashtags", "")),
                "score": float(c.get("score") or 0) or None, "hook": str(c.get("hook") or ""),
                "keywords": [str(k) for k in (c.get("keywords") or []) if k][:10]}
        parts = [p for p in (c.get("parts") or []) if isinstance(p, (list, tuple)) and len(p) in (2, 3)
                 and float(p[1]) - float(p[0]) >= max(10, dmin * 0.6)]
        if len(parts) >= 2:  # série : un clip par partie, titre « (partie n/N) », carte « Partie suivante » à la fin
            parts = sorted(parts, key=lambda p: float(p[0]))[:3]
            for n, p in enumerate(parts, 1):
                own = str(p[2]).strip() if len(p) == 3 and str(p[2]).strip() else ""  # titre propre à la partie (13/12)
                out.append(dict(base, start=float(p[0]), end=float(p[1]), part={"n": n, "of": len(parts)},
                                title=edits.part_title(own or base["title"], n, len(parts)),
                                titles=[edits.part_title(own or t, n, len(parts)) for t in base["titles"]],
                                hook=base["hook"] if n == 1 else ""))
        else:
            out.append(dict(base, start=float(c["start"]), end=float(c["end"])))
    if angle:  # consigne éditoriale (reels politiques) : une citation doit être les mots exacts de la transcription
        for c in out:
            words = " ".join(s["t"] for s in segs if s["e"] > c["start"] - 1 and s["s"] < c["end"] + 1)
            for k in ("title", "description"):
                c[k] = exact_quotes(c[k], words)
            c["titles"] = [exact_quotes(t, words) for t in c["titles"]]
    return _vary_emojis(out)


QUOTE_RE = re.compile(r"«\s*([^»]{6,})\s*»|“([^”]{6,})”|\"([^\"]{6,})\"")


def exact_quotes(text, source):
    """Chaque passage entre guillemets est remplacé par les mots EXACTS de la transcription qui lui ressemblent le
    plus ; si rien ne correspond assez, les guillemets sont retirés (ce n'est alors plus présenté comme une citation)."""
    import difflib
    src = source.split()
    norm = lambda w: re.sub(r"[^\wà-ÿ]", "", w.lower())
    src_n = [norm(w) for w in src]

    def fix(m):
        q = next(g for g in m.groups() if g)
        qn = [norm(w) for w in q.split() if norm(w)]
        best, best_r = None, 0
        for size in range(max(2, len(qn) - 3), len(qn) + 4):
            for i in range(0, max(1, len(src) - size + 1)):
                r = difflib.SequenceMatcher(None, qn, src_n[i:i + size]).ratio()
                if r > best_r:
                    best, best_r = (i, size), r
        if best and best_r >= 0.99:
            return m.group(0)
        if best and best_r >= 0.6:
            exact = " ".join(src[best[0]:best[0] + best[1]]).strip(" ,;:")
            return f"« {exact} »"
        return q
    return QUOTE_RE.sub(fix, text or "")


def range_text(outdir, start, end):
    return " ".join(w["w"] for w in clip_words(outdir, start, end))


def suggest_texts(outdir, start, end, context="", creator="", name_it=None):
    """Pour un clip ajusté ou créé à la main : 3 titres + légende + hashtags (Gemini)."""
    hint = creator_hint(creator, False if name_it is None and creator else name_it) if creator else NO_AUTO
    text = range_text(outdir, start, end)[:6000]
    prompt = f"""Tu es un monteur expert en contenus courts viraux (TikTok, Shorts, Reels).
Voici la transcription d'un extrait de {end - start:.0f} secondes{(' tiré de la vidéo « ' + context + ' »') if context else ''} :
{text}

Propose, dans la langue de l'extrait :
- "titles" : 3 titres à afficher en haut de la vidéo (max 60 caractères, un emoji max), sur des angles
  différents (1. curiosité/situation, 2. question, 3. affirmation choc) ;
- "description" : légende de publication, 1 à 2 phrases qui donnent envie de regarder jusqu'au bout ;
- "hashtags" : 3 à 5 hashtags pertinents séparés par des espaces.
{_emoji_hint()} Les 3 titres n'ont pas le même emoji.
{_titles_hint()}{hint}
Réponds UNIQUEMENT avec du JSON : {{"titles": ["...", "...", "..."], "description": "...", "hashtags": "#a #b"}}"""
    txt = meta.gemini_json(prompt)
    d = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    return {"titles": [str(t) for t in d.get("titles", []) if t][:3], "description": str(d.get("description", "")),
            "hashtags": str(d.get("hashtags", ""))}


def creator_at(sid, start=None, end=None):
    """Nom du youtubeur / streamer : celui du moment pour une compilation (credits), sinon celui de la vidéo."""
    r = db.q("SELECT creator, opts FROM sources WHERE id=?", (sid,), one=True) or {}
    try:
        o = json.loads(r.get("opts") or "{}")
    except Exception:
        o = {}
    if start is not None:
        mid = (start + end) / 2
        for a, b, name, _ in o.get("credits") or []:
            if a <= mid <= b:
                return name
    name = (r.get("creator") or o.get("channel") or "").strip()
    # 25/11 : une chaîne télé / une émission n'est pas une personne (« CANAL+ : quand tes potes… »,
    # « Small Talk - Konbini : Adèle… ») → pas de nom imposé, Gemini nomme la personne à l'écran s'il la reconnaît
    low = f" {name.lower()} "
    if " - " in name or any(w in low for w in CHANNEL_WORDS):
        return ""
    return name


CHANNEL_WORDS = ("canal+", "konbini", "france télévisions", "france 2", "france 3", " tf1", " m6 ", " rtl", " c8 ", " w9 ",
                 "comedy club", "c à vous", "quotidien", "sept à huit", "legend", " ina ", "les grosses têtes", "montreux",
                 "marrakech du rire", "point virgule", "small talk", "officiel", "tv ", " télé", "radio", "podcast",
                 "studio", "media", "média", "production", "les duos impossibles", "un dimanche à la campagne")


_retitle = {"on": False, "t": 0}


def retitle_pending(limit=6):
    """Clips sans note = titre provisoire (Gemini indisponible au moment de la découpe : « … » ou début des sous-titres).
    On redemande les titres à Gemini, on refait le rendu (titre incrusté) et le clip devient publiable."""
    import random
    rows = db.q("""SELECT c.*, s.title stitle, s.opts sopts FROM clips c JOIN sources s ON s.id=c.source_id
                   WHERE c.score IS NULL AND c.file IS NOT NULL AND COALESCE(c.rendering,0)=0
                   AND c.created_at > ? ORDER BY c.created_at DESC LIMIT ?""", (time.time() - 10 * 86400, limit))
    n = 0
    for c in rows:
        o = json.loads(c["sopts"] or "{}")
        try:
            t = suggest_texts(JOBS_DIR / c["source_id"], c["start"], c["end"],
                              (c["stitle"] or "") + ("\n" + o["angle"] if o.get("angle") else ""),
                              creator=creator_at(c["source_id"], c["start"], c["end"]), name_it=random.random() < 0.5)
        except Exception as e:
            print("retitre:", c["id"], str(e)[:80])
            break  # Gemini toujours indisponible : prochain passage
        words = range_text(JOBS_DIR / c["source_id"], c["start"], c["end"])
        titles = [exact_quotes(x, words) for x in t["titles"]]
        if not titles:
            continue
        tags = c["hashtags"] if (c["hashtags"] or "").strip() else t["hashtags"]
        db.update("clips", c["id"], title=titles[0], title_options=json.dumps(titles, ensure_ascii=False),
                  description=exact_quotes(t["description"], words) or c["description"], hashtags=tags, score=6,
                  updated_at=db.now())
        queue_rerender(c["id"])
        n += 1
    return n


def retitle_tick():
    """Toutes les 20 min (planificateur d'app.py)."""
    if _retitle["on"] or time.time() - _retitle["t"] < 1200 or not gemini_key():
        return
    _retitle.update(on=True, t=time.time())

    def run():
        try:
            retitle_pending()
        finally:
            _retitle["on"] = False
    threading.Thread(target=run, daemon=True).start()


def pick_clips_basic(segs, n, dmin, dmax, duration):
    clips, cur = [], None
    for s in segs:
        if cur is None:
            cur = {"start": s["s"], "end": s["e"], "texts": [s["t"]]}
        else:
            cur["end"] = s["e"]; cur["texts"].append(s["t"])
        if cur["end"] - cur["start"] >= dmin and re.search(r"[.!?…]$", s["t"]) or cur["end"] - cur["start"] >= dmax:
            clips.append(cur); cur = None
    if cur and cur["end"] - cur["start"] >= dmin / 2:
        clips.append(cur)
    clips.sort(key=lambda c: -len(" ".join(c["texts"])) / max(c["end"] - c["start"], 1))
    clips = sorted(clips[:n], key=lambda c: c["start"])
    return [{"start": c["start"], "end": c["end"], "description": "", "hashtags": "", "score": None,
             "title": (" ".join(c["texts"])[:55].rsplit(" ", 1)[0] + "…").upper()} for c in clips]


# ---------- rendu ----------
def _punch(w, h, z):
    """Zoom animé qui garde une taille de sortie constante : agrandit l'image puis recadre autour du visage."""
    Z = z["Z"]
    return (f"scale=w='trunc({w}*({Z})/2)*2':h='trunc({h}*({Z})/2)*2':eval=frame:flags=bicubic,"
            f"crop={w}:{h}:'clip({z['fx']:.3f}*iw-{w}/2,0,iw-{w})':'clip({z['fy']:.3f}*ih-{h}/2,0,ih-{h})'")


def _split_filter(vin, zoom, split):
    """Écran partagé : la vidéo en haut (1080x960, cadrée sur le visage), une vidéo satisfaisante en bas."""
    sw, sh = split.get("sw") or 1920, split.get("sh") or 1080
    fx, fy = split["fx"], split["fy"]
    f = max(1080 / sw, 960 / sh)
    W, H = sw * f, sh * f
    x0, y0 = int(min(max(fx * W - 540, 0), max(W - 1080, 0))), int(min(max(fy * H - 480, 0), max(H - 960, 0)))
    top = (f"{vin}scale=1080:960:force_original_aspect_ratio=increase,"
           f"crop=1080:960:'min({x0},iw-1080)':'min({y0},ih-960)'")
    if zoom:
        cz = dict(zoom, fx=min(max((fx * W - x0) / 1080, 0.2), 0.8), fy=min(max((fy * H - y0) / 960, 0.2), 0.8))
        top += "," + _punch(1080, 960, cz)
    return (f"{top},fps=30,setsar=1,format=yuv420p[top];"
            f"[{split['k']}:v]scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960,fps=30,setsar=1,"
            f"format=yuv420p[sat];[top][sat]vstack=shortest=1[v]")


def base_filter(mode, zoom=None, vin="[0:v]", split=None):
    """Vidéo 9:16. `zoom` (montage.zoom_spec) n'agrandit que l'image de la vidéo : fond flou, titre et
    sous-titres ne bougent pas, et la durée / le son restent identiques."""
    if split:
        return _split_filter(vin, zoom, split)
    if mode == "crop":
        if zoom:
            sw, sh = zoom["sw"] or 1920, zoom["sh"] or 1080
            f = max(1080 / sw, 1920 / sh)  # le recadrage plein écran décale le visage dans l'image finale
            cz = dict(zoom, fx=min(max((zoom["fx"] * sw * f - (sw * f - 1080) / 2) / 1080, 0.2), 0.8),
                      fy=min(max((zoom["fy"] * sh * f - (sh * f - 1920) / 2) / 1920, 0.2), 0.8))
            return (f"{vin}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                    + _punch(1080, 1920, cz) + "[v]")
        return f"{vin}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920[v]"
    if zoom and zoom["sw"] and zoom["sh"]:
        H = int(round(1080 * zoom["sh"] / zoom["sw"] / 2)) * 2
        fg = _punch(1080, H, zoom)
    else:
        fg = "scale=1080:-2"
    return (f"{vin}split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"boxblur=40:6,eq=brightness=-0.15[bg];[b]{fg}[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[v]")


def clip_words(outdir, start, end):
    segs = json.loads((outdir / "segs.json").read_text(encoding="utf-8"))
    out = []
    for s in segs:
        for w in s["words"]:
            if not (w["s"] >= start - 0.05 and w["e"] <= end + 0.05):
                continue
            tok = {"w": w["w"], "s": w["s"] - start, "e": w["e"] - start}
            if out and tok["w"][:1] in ("'", "’"):  # Whisper coupe « J'ai » en « J » + « 'ai » : on recolle
                out[-1]["w"] += tok["w"]
                out[-1]["e"] = tok["e"]
            else:
                out.append(tok)
    return out


def write_ass(outdir, name, style, title, words, dur, keywords=None, end_card=None, part_label=None):
    for f in styles.font_files(style):  # libass lit les polices copiées dans le dossier (fontsdir=.)
        if not (outdir / f.name).exists():
            shutil.copy(f, outdir)
    (outdir / name).write_text(styles.build_ass(style, title, words, dur, keywords, end_card, part_label), encoding="utf-8")


def has_audio(src):
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(src)], capture_output=True, text=True,
                       encoding="utf-8", errors="ignore")
    return "Audio:" in r.stderr


SPLIT_SUBS_MARGIN = 880  # écran partagé : sous-titres posés sur la jonction des deux vidéos


def compose(outdir, name, style, title, mode, ass, dur, anim, shift=0.0, scale=None, zoom=None,
            vin="[0:v]", k=1, split=None):
    """Assemble le filtre ffmpeg : fond/vidéo 9:16 (+ zooms) + carte de titre (image arrondie) + sous-titres ASS.
    `vin` : flux vidéo de départ ; `k` : index ffmpeg de la prochaine entrée (l'image du titre)."""
    t = style["title"]
    extra, cur = [], "[v]"
    fc = base_filter(mode, zoom, vin, split)
    if shift:  # aperçu : on décale la vidéo ET la carte au même instant avant de les superposer
        fc += f";{cur}setpts=PTS+{shift:.2f}/TB[vs]"
        cur = "[vs]"
    shown = styles.clean(title)
    if t.get("style") == "card" and shown:
        png = f"{name}_title.png"
        titlecard.render(outdir / png, title.replace("{", "(").replace("}", ")").strip(), t)  # garde les emojis
        top = int(t.get("margin", 210)) - 40  # 40 px de marge d'ombre dans l'image
        extra = ["-loop", "1", "-t", f"{dur + shift:.2f}", "-i", png]
        pre = f"setpts=PTS+{shift:.2f}/TB," if shift else ""
        if anim:  # apparition : fondu + léger glissement vers le bas (0,3 s)
            fc += (f";[{k}:v]format=rgba,{pre}fade=t=in:st=0.12:d=0.3:alpha=1[ti];"
                   f"{cur}[ti]overlay=x=(W-w)/2:y='{top}-26*pow(1-min(max((t-0.12)/0.3,0),1),2)'[vt]")
        else:
            fc += f";[{k}:v]format=rgba,{pre}null[ti];{cur}[ti]overlay=x=(W-w)/2:y={top}[vt]"
        cur = "[vt]"
    tail = f"scale={scale}:-2" if scale else "null"
    return extra, f"{fc};{cur}ass={ass}:fontsdir=.,{tail}[out]"


def _split_info(outdir, src, start, end, style, zoom, seed, k):
    """Écran partagé demandé et vidéos satisfaisantes disponibles -> infos de cadrage + entrée ffmpeg."""
    if not (style.get("montage") or {}).get("split"):
        return None, []
    pick = edits.pick_satisfying(FFMPEG, seed)
    if not pick:
        return None, []
    if zoom:
        fx, fy, sw, sh = zoom["fx"], zoom["fy"], zoom["sw"], zoom["sh"]
    else:
        fx, fy = montage.focus_point(FFMPEG, src, start, end, meta.FACE_MODEL)
        sw, sh = montage.video_size(FFMPEG, src)
    return {"fx": fx, "fy": fy, "sw": sw, "sh": sh, "k": k, "file": pick[0].name}, \
        ["-stream_loop", "-1", "-ss", f"{pick[1]:.2f}", "-i", str(pick[0])]


def render_style(style, split):
    return styles.merge(style, {"subs": {"margin": SPLIT_SUBS_MARGIN}}) if split else style


def render(outdir: Path, idx, start, end, title, mode, style, extras=None):
    """Rend clip{idx}.mp4 + clip{idx}.jpg dans outdir.
    Avec une ouverture choc (extras.hook), la phrase forte passe d'abord, puis le clip reprend du début."""
    src = next(outdir.glob("source.*"))
    ex = edits.load(extras)
    mt = style.get("montage") or {}
    dur = end - start
    ass = f"clip{idx}.ass"
    words = clip_words(outdir, start, end)
    audio = has_audio(src)

    hook = ex.get("hook") if mt.get("hook", True) else None
    if not (hook and start <= hook["s"] < hook["e"] <= end + 0.3):
        hook = None
    hd = round(hook["e"] - hook["s"], 2) if hook else 0.0
    total = hd + dur
    if hook:  # mots de l'ouverture, puis tout le clip décalé de sa durée
        off = hook["s"] - start
        tl = [dict(w, s=w["s"] - off, e=min(w["e"] - off, hd)) for w in words
              if w["s"] >= off - 0.05 and w["s"] < off + hd - 0.05]
        tl += [dict(w, s=w["s"] + hd, e=w["e"] + hd) for w in words]
    else:
        tl = words

    zoom = None
    try:  # le montage ne doit jamais empêcher le rendu : en cas de souci on rend sans zoom
        zoom = montage.zoom_spec(outdir, FFMPEG, src, start, end, words, style, meta.FACE_MODEL)
        if zoom and hook:
            zoom["Z"] = montage.zoom_expr(zoom["plan"], delay=hd, hook_amp=0.08)
    except Exception as e:
        print("montage:", e)

    inputs = []
    if hook:
        inputs += ["-ss", f"{hook['s']:.2f}", "-t", f"{hd:.2f}", "-i", src.name]
    inputs += ["-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", src.name]
    nin = 2 if hook else 1
    if hook:
        pre = ("[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[cv][ca];" if audio else "[0:v][1:v]concat=n=2:v=1:a=0[cv];")
        vin, ain = "[cv]", "[ca]"
    else:
        pre, vin, ain = "", "[0:v]", "[0:a]"
    split, sin = None, []
    try:
        split, sin = _split_info(outdir, src, start, end, style, zoom, f"{outdir.name}-{idx}", nin)
    except Exception as e:
        print("écran partagé:", e)
    if split:
        inputs += ["-t", f"{total:.2f}"] + sin
        nin += 1
    st = render_style(style, split)
    part = ex.get("part") or None
    end_card = None
    if part and int(part.get("n", 1)) < int(part.get("of", 1)) and total > 6:
        end_card = (f"Partie {int(part['n']) + 1} sur mon profil", total - 2.6)
    part_label = None
    if part and int(part.get("of", 1)) > 1:  # 13/12 : le n° de partie sort du titre et va sous les sous-titres
        part_label = f"Partie {int(part['n'])}/{int(part['of'])}"
        title = re.sub(r"\s*\((partie|part)\s*\d+(/\d+)?\)\s*$", "", title or "", flags=re.I).strip()
    write_ass(outdir, ass, st, title, tl, total, edits.keyword_set(ex), end_card, part_label)

    extra, fc = compose(outdir, f"clip{idx}", st, title, mode, ass, total, anim=True, zoom=zoom, vin=vin, k=nin, split=split)
    fc = pre + fc
    if mt.get("intro_flash"):  # flash blanc : l'image part du blanc et revient en 0,22 s (titre et sous-titres compris)
        fc = fc[:-len("[out]")] + "[pf];[pf]fade=t=in:st=0:d=0.22:color=white"
        if hook:  # 2e flash au retour au début du clip : on superpose un blanc qui s'efface
            fc += (f"[pf2];color=c=white:s=1080x1920:r=30:d=0.25,format=rgba,fade=t=out:st=0:d=0.25:alpha=1,"
                   f"setpts=PTS+{hd:.2f}/TB[wf];[pf2][wf]overlay=eof_action=pass")
        fc += "[out]"

    amap = []
    if audio:
        chain = f"{ain}aformat=sample_rates=48000:channel_layouts=stereo"
        if mt.get("audio_norm", True):  # coupe les graves parasites, réduit le souffle, volume standard -14 LUFS
            chain += ",highpass=f=70,afftdn=nr=8:nf=-35,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"
        fc += f";{chain}[voice]"
        cur = "[voice]"
        snd = sfx.path(mt.get("intro_sound")) if mt.get("intro_sound") not in (None, "", "none") else None
        if snd:
            k = nin + extra.count("-i")  # index de l'entrée du son
            vol = max(0, min(150, int(mt.get("intro_volume", 70)))) / 100
            extra += ["-i", str(snd)]
            at = [0.0] + ([hd] if hook else [])  # le son revient au retour au début du clip
            fc += (f";[{k}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={vol:.2f},"
                   f"asplit={len(at)}" + "".join(f"[fx{i}]" for i in range(len(at))))
            mix = ""
            for i, a in enumerate(at):
                ms = int(a * 1000)
                fc += f";[fx{i}]adelay={ms}|{ms}[fd{i}]" if ms else f";[fx{i}]anull[fd{i}]"
                mix += f"[fd{i}]"
            fc += f";{cur}{mix}amix=inputs={len(at) + 1}:duration=first:normalize=0[mix]"
            cur = "[mix]"
        fc += f";{cur}alimiter=limit=0.95:level=disabled[aout]"
        amap = ["-map", "[aout]"]
    out = f"clip{idx}.mp4"
    r = subprocess.run(
        [FFMPEG, "-y", *inputs, *extra, "-filter_complex", fc,
         "-map", "[out]", *amap, "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out],
        cwd=outdir, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-600:])
    (outdir / f"clip{idx}_title.png").unlink(missing_ok=True)
    thumb = f"clip{idx}.jpg"
    subprocess.run([FFMPEG, "-y", "-ss", f"{min(hd + 1.5, total / 2):.2f}", "-i", out, "-frames:v", "1",
                    "-vf", "scale=360:-2", "-q:v", "4", thumb], cwd=outdir, capture_output=True)
    return out, thumb


def preview_frame(clip, style, title):
    """Image JPEG d'une frame du clip avec le style donné (rendu réel libass), sans rien modifier."""
    outdir = JOBS_DIR / clip["source_id"]
    src = next(outdir.glob("source.*"))
    words = clip_words(outdir, clip["start"], clip["end"])
    n = max(1, int(style["subs"].get("words", 3)))
    # instant où le 2e mot d'un groupe est actif, pour voir le surlignage
    t = words[min(len(words) - 1, 1 if n > 1 else 0)]["s"] + 0.05 if words else 1.0
    zoom = None
    lvl = (style.get("montage") or {}).get("level", "off")
    try:  # si le montage est actif, l'aperçu se place au cœur du premier zoom pour le montrer
        p = montage.plan(outdir, clip["start"], clip["end"], words, lvl)
        if p and p["events"]:
            e = p["events"][0]
            t = e["t"] + montage.RIN + min(0.4, e["hold"] / 2)
        zoom = montage.zoom_spec(outdir, FFMPEG, src, clip["start"], clip["end"], words, style, meta.FACE_MODEL, tshift=t)
    except Exception as e:
        print("montage (aperçu):", e)
    ex = edits.load(clip.get("extras"))
    split, sin = None, []
    try:
        split, sin = _split_info(outdir, src, clip["start"], clip["end"], style, zoom,
                                 f"{clip['source_id']}-{clip['idx']}", 1)
    except Exception as e:
        print("écran partagé (aperçu):", e)
    st = render_style(style, split)
    tag = uuid.uuid4().hex[:8]
    ass, jpg = f"prev_{tag}.ass", f"prev_{tag}.jpg"
    write_ass(outdir, ass, st, title, words, clip["end"] - clip["start"], edits.keyword_set(ex))
    try:
        # -ss avant -i remet le temps à 0 : on décale les sous-titres avec setpts
        extra, fc = compose(outdir, f"prev_{tag}", st, title, json.loads(clip['opts']).get('mode', 'fit'), ass,
                            clip['end'] - clip['start'], anim=False, shift=t, scale=540, zoom=zoom,
                            k=2 if split else 1, split=split)
        r = subprocess.run([FFMPEG, "-y", "-ss", f"{clip['start'] + t:.2f}", "-i", src.name, *(["-t", "2"] + sin if split else []),
                            *extra, "-filter_complex", fc,
                            "-map", "[out]", "-frames:v", "1", "-q:v", "3", jpg], cwd=outdir, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(r.stderr[-400:])
        return (outdir / jpg).read_bytes()
    finally:
        for junk in (ass, jpg, f"prev_{tag}_title.png"):
            (outdir / junk).unlink(missing_ok=True)


def _clip_row(sid, i, c, account_id):
    opts_titles = [t for t in (c.get("titles") or []) if t] or [c["title"]]
    if c["title"] not in opts_titles:
        opts_titles.insert(0, c["title"])
    return (sid, i, c["title"], c["description"], c["hashtags"], c["score"], c["start"], c["end"],
            f"clip{i}.mp4", f"clip{i}.jpg", account_id, db.now(), db.now(), json.dumps(opts_titles[:4], ensure_ascii=False),
            json.dumps(c.get("extras") or {}, ensure_ascii=False), c.get("style"))


def insert_clip(sid, i, c, account_id):
    db.x("""INSERT INTO clips(source_id,idx,title,description,hashtags,score,start,end,file,thumb,
            account_id,created_at,updated_at,title_options,extras,style) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         _clip_row(sid, i, c, account_id))


def run_source(sid):
    """Traite une vidéo. Reprend là où elle s'était arrêtée : téléchargement, transcription (segs.json),
    choix des moments (plan.json) et clips déjà rendus sont réutilisés après un redémarrage."""
    row = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
    if not row or row["status"] == "paused":  # en pause avant même d'avoir commencé
        return
    opts = json.loads(row["opts"])
    outdir = JOBS_DIR / sid
    try:
        if row.get("url") and not [p for p in outdir.glob("source.*") if p.suffix != ".part"]:
            db.update("sources", sid, status="running", stage="Téléchargement de la vidéo", progress=0)
            importer.download(sid, row["url"], outdir, FFMPEG)
            row = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
        src = next(p for p in outdir.glob("source.*") if p.suffix not in (".part", ".ytdl"))
        segs_file = outdir / "segs.json"
        if segs_file.exists() and (outdir / "audio.wav").exists():
            segs = json.loads(segs_file.read_text(encoding="utf-8"))
            duration = row.get("duration") or (segs[-1]["e"] if segs else 0)
        else:
            db.update("sources", sid, status="running", stage="Transcription", progress=0)
            check_cancel(sid)
            segs, duration = transcribe(sid, src, opts.get("lang"))
            if not segs and not opts.get("fixed"):  # moments imposés : un clip sans paroles (gameplay, rire) reste possible
                raise RuntimeError("Aucune parole détectée dans la vidéo.")
            segs_file.write_text(json.dumps(segs, ensure_ascii=False), encoding="utf-8")
        check_cancel(sid)
        db.update("sources", sid, status="running", duration=duration)
        if row.get("people") is None:
            db.update("sources", sid, stage="Analyse de la vidéo (miniature, créateur, invités)", progress=0)
            try:
                meta.analyze(FFMPEG, sid, JOBS_DIR)
            except Exception as e:  # jamais bloquant
                print("analyse:", e)
        plan_file = outdir / "plan.json"
        if plan_file.exists():
            clips = json.loads(plan_file.read_text(encoding="utf-8"))
        elif opts.get("fixed"):  # moments imposés (ex. best-of Twitch : un clip par moment déjà repéré) ; titres par Gemini
            db.update("sources", sid, stage="Titres des clips", progress=0)
            clips = []
            for k, (s, e, sc) in enumerate(opts["fixed"]):
                t = {"titles": [], "description": "", "hashtags": ""}
                for attempt in range(3):  # Gemini surchargé (503) : on réessaie avant d'abandonner
                    try:
                        t = suggest_texts(outdir, s, e, (row.get("title") or "") + ("\n" + opts["angle"] if opts.get("angle") else ""),
                                          creator=creator_at(sid, s, e), name_it=(k % 2 == 0))
                        break
                    except Exception:
                        time.sleep(30 * (attempt + 1))
                words = range_text(outdir, s, e)
                titles = [exact_quotes(x, words) for x in t["titles"]]
                # pas de titre Gemini : titre provisoire et PAS de note → jamais publié tel quel, retitré plus tard (retitle_tick)
                clips.append({"start": float(s), "end": float(e), "title": titles[0] if titles else "…", "titles": titles or ["…"],
                              "description": exact_quotes(t["description"], words), "hashtags": t["hashtags"],
                              "score": float(sc) if titles else None, "hook": "", "keywords": []})
            _theme_texts(clips, opts)
            plan_file.write_text(json.dumps(clips, ensure_ascii=False), encoding="utf-8")
        else:
            check_cancel(sid)
            db.update("sources", sid, stage="Choix des meilleurs moments", progress=0)
            args = (segs, opts["n"], opts["dmin"], opts["dmax"], duration)
            clips = None
            if gemini_key():
                for attempt in range(3):  # Gemini surchargé (503) : on réessaie avant la sélection basique
                    try:
                        clips = pick_clips_gemini(*args, account_id=opts.get("account_id"), angle=opts.get("angle"),
                                                  creator=creator_at(sid))
                        break
                    except Exception as e:
                        db.update("sources", sid, warning=f"Gemini indisponible ({str(e)[:120]}), sélection basique utilisée "
                                                          "(titres refaits plus tard, clips non publiés d'ici là).")
                        time.sleep(45 * (attempt + 1))
            clips = [c for c in (clips or pick_clips_basic(*args)) if c["end"] > c["start"]]
            # n moments ; les parties d'une même série comptent pour un seul moment
            kept, moments = [], 0
            for c in clips:
                if not c.get("part") or c["part"]["n"] == 1:
                    moments += 1
                if moments > opts["n"]:
                    break
                kept.append(c)
            clips = kept
            _theme_texts(clips, opts)
            plan_file.write_text(json.dumps(clips, ensure_ascii=False), encoding="utf-8")
        done = {r["idx"] for r in db.q("SELECT idx FROM clips WHERE source_id=?", (sid,))}
        for i, c in enumerate(clips, 1):
            if i in done:
                continue
            check_cancel(sid)
            db.update("sources", sid, stage=f"Rendu du clip {i}/{len(clips)}", progress=(i - 1) / len(clips))
            ex = edits.from_plan(c, clip_words(outdir, c["start"], c["end"]), c["start"])
            ex, _ = edits.complete(ex, clip_words(outdir, c["start"], c["end"]), c["start"], gemini=bool(gemini_key()))
            check_cancel(sid)
            # test A/B du montage (23/11) : un clip sur deux en montage dynamique, l'autre en léger, pour comparer les stats
            ab = {"montage": {"level": "dynamic" if i % 2 == 0 else "light"}} if db.get_setting("montage_ab", "1") == "1" else {}
            render(outdir, i, c["start"], c["end"], c["title"], opts.get("mode", "fit"), styles.effective(ab), ex)
            check_cancel(sid)
            insert_clip(sid, i, dict(c, extras=ex, style=json.dumps(ab) if ab else c.get("style")), opts.get("account_id"))
        db.update("sources", sid, status="done", stage="Terminé", progress=1, error=None)
        try:  # compte TikTok choisi : les 3 meilleurs clips partent en programmation automatique
            import autopost
            autopost.plan_source(sid)
        except Exception as e:
            print("programmation auto:", e)
        r = db.q("SELECT * FROM sources WHERE id=?", (sid,), one=True)
        n = len(clips)
        notify.send("done", f"{n} clip{'s' if n > 1 else ''} prêt{'s' if n > 1 else ''}",
                    (r.get("title") or r["filename"] or "")[:120], f"#/bibliotheque?source={sid}", "clapper")
    except Cancelled:  # vidéo supprimée pendant le traitement : on efface ce qui reste
        _purge(sid)
    except Paused:  # mise en pause : fichiers et avancement gardés, « Reprendre » relance d'ici
        PAUSED.discard(sid)
        db.update("sources", sid, status="paused", stage="En pause")
    except Exception as e:
        if sid in CANCELLED:
            _purge(sid)
            return
        db.update("sources", sid, status="error", stage="Erreur", error=str(e)[-800:])
        notify.send("error", "Échec du traitement", (row.get("title") or row["filename"] or "")[:80] + " : " + str(e)[:120],
                    "#/creer", "warning")


def _theme_texts(clips, opts):
    """Vidéos du thème (GTA 6) : hashtags imposés en tête (+ celui du streamer), et une question aux spectateurs
    en fin de légende si Gemini n'en a pas mis (les commentaires font monter le clip)."""
    tags, qs, per = opts.get("tags") or "", opts.get("questions") or [], opts.get("clip_tags") or []
    for i, c in enumerate(clips):
        if tags:
            want = tags.split() + ([per[min(i, len(per) - 1)]] if per and per[min(i, len(per) - 1)] else [])
            low = {w.lower() for w in want}
            have = [h for h in str(c.get("hashtags") or "").split() if h.startswith("#") and h.lower() not in low]
            c["hashtags"] = " ".join(want + have)[:150].rsplit(" ", 1)[0] if len(" ".join(want + have)) > 150 else " ".join(want + have)
        if qs and "?" not in (c.get("description") or ""):
            c["description"] = ((c.get("description") or "").rstrip() + " " + qs[i % len(qs)]).strip()


def _purge(sid):
    db.x("DELETE FROM clips WHERE source_id=?", (sid,))
    db.x("DELETE FROM sources WHERE id=?", (sid,))
    for _ in range(10):  # ffmpeg peut garder un fichier ouvert quelques instants
        shutil.rmtree(JOBS_DIR / sid, ignore_errors=True)
        if not (JOBS_DIR / sid).exists():
            break
        time.sleep(1)
    CANCELLED.discard(sid)


# une seule vidéo traitée à la fois (transcription et rendu prennent tout le processeur)
_src_queue = queue.Queue()


def _src_worker():
    while True:
        sid = _src_queue.get()
        try:
            run_source(sid)
        except Exception as e:
            print("source:", e)


def enqueue_source(sid):
    db.update("sources", sid, status="queued", stage="En attente")
    _src_queue.put(sid)


def get_clip(clip_id):
    return db.q("SELECT c.*, s.opts FROM clips c JOIN sources s ON s.id=c.source_id WHERE c.id=?", (clip_id,), one=True)


def rerender_clip(clip_id):
    c = get_clip(clip_id)
    if not c:
        return
    try:
        if c.get("file") is None:
            raise RuntimeError("clip introuvable")
        if not any(p for p in (JOBS_DIR / c["source_id"]).glob("source.*")):
            raise RuntimeError("La vidéo d'origine a été supprimée : impossible de refaire le rendu.")
        out = JOBS_DIR / c["source_id"]
        ex = edits.load(c.get("extras"))
        hk = ex.get("hook")
        if hk and not (c["start"] <= hk["s"] and hk["e"] <= c["end"] + 0.3):  # découpage changé : on recalcule
            ex.pop("hook", None)
        ex, changed = edits.complete(ex, clip_words(out, c["start"], c["end"]), c["start"], gemini=bool(gemini_key()))
        if changed or ex != edits.load(c.get("extras")):
            db.update("clips", clip_id, extras=db.dumps(ex))
        render(out, c["idx"], c["start"], c["end"], c["title"],
               json.loads(c["opts"]).get("mode", "fit"), styles.effective(c["style"]), ex)
    finally:
        db.update("clips", clip_id, rendering=0, updated_at=db.now())


# un seul rendu à la fois : plusieurs re-rendus (ex. « appliquer à toute la vidéo ») passent en file
_queue = queue.Queue()


def _worker():
    while True:
        cid = _queue.get()
        try:
            rerender_clip(cid)
        except Exception as e:
            print("rendu:", e)


def queue_rerender(clip_id):
    db.update("clips", clip_id, rendering=1)
    _queue.put(clip_id)


def resume_all():
    """Au démarrage : relance les vidéos et rendus interrompus."""
    for r in db.q("SELECT id FROM sources WHERE status IN ('queued','running') ORDER BY created_at"):
        enqueue_source(r["id"])
    for r in db.q("SELECT id FROM clips WHERE rendering=1"):
        _queue.put(r["id"])


threading.Thread(target=_worker, daemon=True).start()
threading.Thread(target=_src_worker, daemon=True).start()
