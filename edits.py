"""Édits automatiques d'un clip : ouverture choc (hook), mots importants, séries, écran partagé.
Les infos propres à un clip sont gardées dans clips.extras (JSON) :
  {"hook": {"s", "e"} (secondes de la vidéo d'origine), "keywords": [...], "part": {"n", "of"}, "variant_of": id}"""
import json, random, re, subprocess, unicodedata
from pathlib import Path

import meta

ROOT = Path(__file__).parent
SATISFYING = ROOT / "assets" / "satisfying"   # vidéos « satisfaisantes » fournies par l'utilisateur
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
HOOK_MIN, HOOK_MAX = 1.3, 4.5   # durée de l'ouverture choc (s)


def norm(w):
    """Mot comparable : minuscules, sans accents ni ponctuation."""
    w = unicodedata.normalize("NFD", (w or "").lower())
    w = "".join(ch for ch in w if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9']+", "", w).strip("'")


def load(extras):
    if isinstance(extras, dict):
        return dict(extras)
    try:
        return json.loads(extras) if extras else {}
    except Exception:
        return {}


# ---------- retrouver une phrase dans les mots horodatés ----------
def locate(words, phrase):
    """(début, fin) relatifs au clip de la phrase citée par Gemini, ou None si introuvable."""
    toks = [norm(t) for t in str(phrase or "").split()]
    toks = [t for t in toks if t]
    if len(toks) < 2 or not words:
        return None
    ws = [norm(w["w"]) for w in words]
    n, best, at = len(toks), 0.0, None
    for i in range(0, max(1, len(ws) - n + 1)):
        win = ws[i:i + n]
        score = sum(1 for a, b in zip(win, toks) if a == b) / n
        if score > best:
            best, at = score, i
    if at is None or best < 0.6:
        return None
    j = min(len(words) - 1, at + n - 1)
    return words[at]["s"], words[j]["e"]


def hook_window(words, rel):
    """Ajuste l'ouverture choc : bornée à HOOK_MAX, coupée sur une fin de mot, jamais en tout début de clip."""
    if not rel:
        return None
    s, e = rel
    if s < 2.5:  # la phrase est déjà au début : la répéter n'apporte rien
        return None
    if e - s > HOOK_MAX:  # trop long : on garde le début de la phrase, coupé sur une ponctuation si possible
        inside = [w for w in words if w["s"] >= s - 0.01 and w["e"] <= s + HOOK_MAX]
        if not inside:
            return None
        cut = next((w for w in reversed(inside) if re.search(r"[.!?,;:…]$", w["w"]) and w["e"] - s >= HOOK_MIN), inside[-1])
        e = cut["e"]
    if e - s < HOOK_MIN:
        return None
    return round(s, 2), round(e + 0.12, 2)  # petite marge pour ne pas couper la dernière syllabe


# ---------- Gemini : phrase choc + mots importants ----------
def ask_gemini(text):
    prompt = f"""Tu es monteur de vidéos courtes virales. Voici la transcription d'un extrait :
{text[:6000]}

1. "hook" : la phrase la plus forte de l'extrait pour l'ouvrir en « cold open » (on la montre en premier
   pour accrocher, puis le clip reprend depuis le début). 5 à 14 mots, COPIÉS MOT POUR MOT de la
   transcription, choisis après le début de l'extrait (pas la première phrase). Choc, drôle, intrigant
   ou chiffre fort. Si rien ne s'y prête, mets "".
2. "keywords" : 4 à 8 mots importants à colorer dans les sous-titres (chiffres, noms propres, mots forts
   qui portent le sens), copiés tels quels, un seul mot chacun.
Réponds UNIQUEMENT avec du JSON : {{"hook": "...", "keywords": ["...", "..."]}}"""
    txt = meta.gemini_json(prompt, timeout=90)
    d = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    return str(d.get("hook") or ""), [str(k) for k in (d.get("keywords") or []) if k][:10]


def complete(extras, words, start, gemini=True):
    """Ajoute hook/keywords manquants (Gemini). `words` sont relatifs au clip. Renvoie (extras, changé ?)."""
    ex = load(extras)
    if "keywords" in ex and "hook" in ex:
        return ex, False
    phrase, kws = "", []
    if gemini and words:
        try:
            phrase, kws = ask_gemini(" ".join(w["w"] for w in words))
        except Exception as e:
            print("édits (Gemini):", e)
            return ex, False  # on réessaiera au prochain rendu
    ex.setdefault("keywords", kws)
    if "hook" not in ex:
        win = hook_window(words, locate(words, phrase))
        ex["hook"] = {"s": round(start + win[0], 2), "e": round(start + win[1], 2)} if win else None
    return ex, True


def from_plan(c, words, start):
    """Extras proposés par Gemini au moment du choix des moments (phrase choc citée + mots)."""
    ex = {}
    if c.get("keywords") is not None:
        ex["keywords"] = [str(k) for k in c["keywords"]][:10]
    if c.get("hook") is not None:
        win = hook_window(words, locate(words, c["hook"]))
        ex["hook"] = {"s": round(start + win[0], 2), "e": round(start + win[1], 2)} if win else None
    if c.get("part"):
        ex["part"] = c["part"]
    return ex


def keyword_set(extras):
    return {norm(k) for k in (load(extras).get("keywords") or []) if norm(k)}


# ---------- séries ----------
def split_point(words, dur):
    """Instant (relatif) où couper un clip en 2 : fin de phrase la plus proche du milieu."""
    mid = dur / 2
    ends = [w["e"] for w in words if re.search(r"[.!?…]$", w["w"])] or [w["e"] for w in words]
    ends = [e for e in ends if 8 <= e <= dur - 8]
    return min(ends, key=lambda e: abs(e - mid)) if ends else None


def part_title(title, n, of):
    base = re.sub(r"\s*\((partie|part)\s*\d+(/\d+)?\)\s*$", "", title, flags=re.I).strip()
    return f"{base} (partie {n}/{of})"


# ---------- écran partagé ----------
def satisfying_files():
    if not SATISFYING.exists():
        return []
    return sorted(p for p in SATISFYING.iterdir() if p.suffix.lower() in VIDEO_EXT and p.is_file())


def duration(ffmpeg, path):
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True, errors="ignore")
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.?\d*)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def pick_satisfying(ffmpeg, seed):
    """(fichier, départ) : une vidéo satisfaisante au hasard (stable pour un même clip), départ au hasard."""
    files = satisfying_files()
    if not files:
        return None
    rnd = random.Random(seed)
    f = rnd.choice(files)
    d = duration(ffmpeg, f)
    return f, (rnd.uniform(0, max(0.0, d - 5)) if d > 10 else 0.0)
