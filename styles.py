"""Styles de texte des clips : polices, presets, génération des sous-titres ASS."""
import copy, json, re
from pathlib import Path

import db

ROOT = Path(__file__).parent
FONTS_DIR = ROOT / "fonts"          # dépose ici tes propres .ttf / .otf
WIN_FONTS = Path("C:/Windows/Fonts")
# polices Windows proposées : nom -> (fichier, gras)
WIN = {"Arial Black": ("ariblk.ttf", False), "Impact": ("impact.ttf", False),
       "Segoe UI Black": ("seguibl.ttf", False), "Verdana": ("verdanab.ttf", True),
       "Comic Sans MS": ("comicbd.ttf", True), "Arial": ("arialbd.ttf", True)}


def fonts():
    """{nom: {"file": Path, "bold": bool}} : polices Windows choisies + tout le dossier fonts/."""
    out = {}
    for name, (f, bold) in WIN.items():
        if (WIN_FONTS / f).exists():
            out[name] = {"file": WIN_FONTS / f, "bold": bold}
    try:
        from fontTools.ttLib import TTFont
        for p in sorted(list(FONTS_DIR.glob("*.ttf")) + list(FONTS_DIR.glob("*.otf"))):
            try:
                n = TTFont(p, lazy=True)["name"]
                fam, sub = n.getDebugName(1), (n.getDebugName(2) or "")
                if fam:
                    out[fam] = {"file": p, "bold": "bold" in sub.lower()}
            except Exception:
                pass
    except ImportError:
        pass
    return out


# Réglages « standard actuel » des clips : carte de titre arrondie en haut (sous la barre d'interface
# de TikTok/Reels/Shorts, ~210 px), sous-titres gras blancs à contour noir, mot prononcé en jaune,
# placés au milieu-bas (au-dessus des ~320 px réservés à l'interface en bas).
DEFAULT = {
    "title": {"font": "Poppins ExtraBold", "size": 58, "color": "#111111", "style": "card", "box_color": "#FFFFFF",
              "radius": 30, "shadow": True, "max_width": 900, "outline_color": "#000000",
              "uppercase": False, "margin": 210, "wrap": 20},
    "subs": {"font": "Poppins Black", "size": 88, "color": "#FFFFFF", "highlight": "#FFD700", "highlight_on": True,
             "outline_color": "#000000", "outline": 8, "shadow": 2, "uppercase": True, "words": 3,
             "margin": 520, "pop": True, "keywords_on": True, "keyword_color": "#3DFF6B"},
    # montage : zooms discrets sur les moments forts de la voix (jamais de coupe, de ralenti ni de changement de son)
    # intro : flash blanc + son court au tout début du clip, pour « ouvrir » la scène
    "montage": {"level": "light", "faces": True, "intro_flash": True, "intro_sound": "whoosh", "intro_volume": 70,
                # son au même niveau sur tous les clips ; ouverture choc ; écran partagé avec une vidéo satisfaisante
                "audio_norm": True, "hook": True, "split": False},
}

PRESETS = {
    "classique": {"label": "Standard 2026", "style": DEFAULT},
    "hormozi": {"label": "Hormozi", "style": {
        "title": {"font": "Poppins Black", "size": 60, "color": "#FFFFFF", "style": "card", "box_color": "#111111",
                  "uppercase": True, "margin": 210},
        "subs": {"font": "Poppins Black", "size": 108, "color": "#FFFFFF", "highlight": "#2BFF6E", "highlight_on": True, "keyword_color": "#FFD700",
                 "outline_color": "#000000", "outline": 8, "shadow": 0, "uppercase": True, "words": 2,
                 "margin": 620, "pop": True}}},
    "mrbeast": {"label": "MrBeast", "style": {
        "title": {"font": "Luckiest Guy", "size": 68, "color": "#111111", "style": "card", "box_color": "#FFE600",
                  "uppercase": True, "margin": 210, "radius": 22},
        "subs": {"font": "Luckiest Guy", "size": 100, "color": "#FFFFFF", "highlight": "#FFE600", "highlight_on": True,
                 "outline_color": "#000000", "outline": 10, "shadow": 4, "uppercase": True, "words": 2,
                 "margin": 600, "pop": True}}},
    "podcast": {"label": "Podcast", "style": {
        "title": {"font": "Bebas Neue", "size": 88, "color": "#FFFFFF", "style": "card", "box_color": "#E0312B",
                  "uppercase": True, "margin": 210, "radius": 16},
        "subs": {"font": "Bebas Neue", "size": 110, "color": "#FFFFFF", "highlight": "#FF4D4D", "highlight_on": True,
                 "outline_color": "#000000", "outline": 6, "shadow": 2, "uppercase": True, "words": 3,
                 "margin": 560, "pop": False}}},
    "minimal": {"label": "Minimal", "style": {
        "title": {"font": "Poppins ExtraBold", "size": 70, "color": "#FFFFFF", "style": "outline",
                  "outline_color": "#000000", "uppercase": False, "margin": 240, "wrap": 24},
        "subs": {"font": "Poppins ExtraBold", "size": 86, "color": "#FFFFFF", "highlight": "#FFFFFF",
                 "highlight_on": False, "outline_color": "#000000", "outline": 5, "shadow": 2, "uppercase": False,
                 "words": 4, "margin": 520, "pop": False}}},
    "comic": {"label": "Bangers", "style": {
        "title": {"font": "Bangers", "size": 96, "color": "#FFFFFF", "style": "outline", "outline_color": "#000000",
                  "uppercase": True, "margin": 230, "wrap": 20},
        "subs": {"font": "Bangers", "size": 128, "color": "#FFFFFF", "highlight": "#00E5FF", "highlight_on": True,
                 "outline_color": "#000000", "outline": 9, "shadow": 3, "uppercase": True, "words": 3,
                 "margin": 580, "pop": True}}},
}


def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        elif v is not None:
            out[k] = v
    return out


def default_style():
    try:
        return merge(DEFAULT, json.loads(db.get_setting("default_style") or "{}"))
    except Exception:
        return copy.deepcopy(DEFAULT)


def effective(clip_style):
    if isinstance(clip_style, str):
        try:
            clip_style = json.loads(clip_style)
        except Exception:
            clip_style = None
    return merge(default_style(), clip_style or {})


# ---------- ASS ----------
def ass_color(hex_, alpha="00"):
    h = (hex_ or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        h = "FFFFFF"
    return f"&H{alpha}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def ts(t):
    t = max(t, 0)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def wrap(text, width):
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    return "\\N".join(lines)


EMOJI = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def clean(s):
    return EMOJI.sub("", s).replace("{", "(").replace("}", ")").strip()


def font_files(style):
    reg = fonts()
    return [reg[f]["file"] for f in {style["title"]["font"], style["subs"]["font"]} if f in reg]


NUM = re.compile(r"\d")


def build_ass(style, title, words, dur, keywords=None, end_card=None, part_label=None):
    """`keywords` : mots normalisés (edits.norm) colorés dans les sous-titres ; les chiffres le sont toujours.
    `end_card` : (texte, début) affiché au centre jusqu'à la fin (ex. « Partie 2 sur mon profil »)."""
    from edits import norm  # import local : edits importe meta, qui importe ce module indirectement
    reg = fonts()
    t, s = style["title"], style["subs"]
    tb = -1 if reg.get(t["font"], {}).get("bold") else 0
    sb = -1 if reg.get(s["font"], {}).get("bold") else 0
    ts_ = t.get("style", "card")
    if ts_ in ("box", "card"):
        title_style = (f"{ass_color(t['color'])},{ass_color(t['color'])},{ass_color(t.get('box_color', '#FFFFFF'))},"
                       f"&H00000000,{tb},0,0,0,100,100,0,0,3,22,0")
    elif ts_ == "outline":
        title_style = (f"{ass_color(t['color'])},{ass_color(t['color'])},{ass_color(t.get('outline_color', '#000000'))},"
                       f"&H80000000,{tb},0,0,0,100,100,0,0,1,6,2")
    else:
        title_style = f"{ass_color(t['color'])},{ass_color(t['color'])},&H00000000,&H90000000,{tb},0,0,0,100,100,0,0,1,0,3"
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Title,{t['font']},{int(t['size'])},{title_style},8,60,60,{int(t['margin'])},1
Style: Sub,{s['font']},{int(s['size'])},{ass_color(s['color'])},{ass_color(s['color'])},{ass_color(s['outline_color'])},&H80000000,{sb},0,0,0,100,100,0,0,1,{float(s['outline'])},{float(s['shadow'])},2,50,50,{int(s['margin'])},1
Style: Part,{s['font']},50,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,2,0,1,5,2,2,50,50,{max(40, int(s['margin']) - 120)},1
Style: Card,{t['font']},64,&H00111111,&H00111111,&H00FFFFFF,&H00000000,{tb},0,0,0,100,100,0,0,3,26,0,5,80,80,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    shown = clean(title)
    if t.get("uppercase"):
        shown = shown.upper()
    if ts_ == "card":  # la carte est une image (titlecard.py), pas du texte ASS
        shown = ""
    ev = [f"Dialogue: 0,{ts(0)},{ts(dur)},Title,,0,0,0,,{wrap(shown, int(t.get('wrap', 20)))}"] if shown else []
    n = max(1, int(s.get("words", 3)))
    groups, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= n or re.search(r"[.!?,;:…]$", w["w"]):
            groups.append(cur); cur = []
    if cur:
        groups.append(cur)
    hl = ass_color(s.get("highlight", "#FFD700"))[2:]
    kc = ass_color(s.get("keyword_color", "#3DFF6B"))[2:]
    kw_on = s.get("keywords_on", True)
    kws = set(keywords or ())
    is_kw = lambda w: kw_on and (bool(NUM.search(w)) or norm(w) in kws)
    on, pop = s.get("highlight_on", True), s.get("pop")
    if part_label:  # 13/12 : « PARTIE 1/2 » en bas au milieu, sous les sous-titres, toute la durée
        ev.append(f"Dialogue: 1,{ts(0)},{ts(dur)},Part,,0,0,0,,{clean(part_label).upper()}")
    if end_card and end_card[0]:
        txt, t0 = end_card
        ev.append(f"Dialogue: 2,{ts(max(0, t0))},{ts(dur)},Card,,0,0,0,,"
                  + "{\\fad(200,0)}" + clean(txt).upper())
    # un seul sous-titre à l'écran à la fois : chaque événement s'arrête quand le suivant commence
    flat = [(g, i) for g in groups for i in range(len(g))]
    for k, (g, i) in enumerate(flat):
        w = g[i]
        if True:
            start = w["s"]
            nxt = flat[k + 1][0][flat[k + 1][1]]["s"] if k + 1 < len(flat) else None
            end = max(nxt if nxt is not None else max(w["e"], start + 0.2), start + 0.05)
            parts = []
            for j, x in enumerate(g):
                word = clean(x["w"])
                word = word.upper() if s.get("uppercase") else word
                k_ = is_kw(x["w"])  # mot important : toujours dans sa couleur, même quand il est prononcé
                if j == i and (on or pop or k_):
                    col = kc if k_ else (hl if on else None)
                    tag = (f"\\c&H{col}&" if col else "") + ("\\fscx115\\fscy115" if pop or k_ else "")
                    parts.append("{" + tag + "}" + word + "{\\r}")
                elif k_:
                    parts.append("{\\c&H" + kc + "&}" + word + "{\\r}")
                else:
                    parts.append(word)
            ev.append(f"Dialogue: 1,{ts(start)},{ts(end)},Sub,,0,0,0,,{' '.join(parts)}")
    return head + "\n".join(ev) + "\n"
