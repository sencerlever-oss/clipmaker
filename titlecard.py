"""Carte de titre « hook » : un seul cadre arrondi, texte centré sur 1 à 3 lignes, emojis en couleur.
C'est le format dominant des clips TikTok/Reels/Shorts (un bloc propre, pas un cadre en escalier par ligne)."""
import re
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import styles

EMOJI_FONT = "C:/Windows/Fonts/seguiemj.ttf"
EMOJI_RE = re.compile(r"([\U0001F000-\U0001FAFF\u2600-\u27BF][\uFE0F\u200D]?)")


def _runs(text):
    """Découpe en (texte, est_emoji)."""
    out = []
    for part in EMOJI_RE.split(text):
        if part:
            out.append((part, bool(EMOJI_RE.fullmatch(part))))
    return out


def _w(runs, font, efont):
    return sum((efont if e else font).getlength(t) for t, e in runs)


def _greedy(words, font, efont, max_w):
    lines, cur = [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if cur and _w(_runs(trial), font, efont) > max_w:
            lines.append(cur); cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def _wrap(text, font, efont, max_w):
    """Coupe en lignes puis les équilibre : même nombre de lignes, mais la plus étroite largeur possible
    (évite une dernière ligne avec un seul mot ou « QI 😱 » tout seul)."""
    words = text.split()
    lines = _greedy(words, font, efont, max_w)
    if len(lines) >= 2:
        lo, hi = 1, int(max_w)
        while lo < hi:  # plus petite largeur qui donne encore autant de lignes
            mid = (lo + hi) // 2
            if len(_greedy(words, font, efont, mid)) <= len(lines):
                hi = mid
            else:
                lo = mid + 1
        lines = _greedy(words, font, efont, hi)
    return lines[:4]


def hex_rgb(h, default=(255, 255, 255)):
    h = (h or "").lstrip("#")
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return default


def render(path, title, t):
    """Écrit un PNG transparent (carte + ombre). Retourne (largeur, hauteur)."""
    reg = styles.fonts()
    f = reg.get(t["font"]) or next(iter(reg.values()))
    size = int(t["size"])
    font = ImageFont.truetype(str(f["file"]), size)
    try:
        efont = ImageFont.truetype(EMOJI_FONT, size)
    except Exception:
        efont = font
    text = styles.EMOJI.sub(lambda m: m.group(0), title).strip()
    text = " ".join(text.split())
    if t.get("uppercase"):
        text = text.upper()
    padx, pady = int(t.get("pad_x", 40)), int(t.get("pad_y", 28))
    max_w = int(t.get("max_width", 900)) - 2 * padx
    lines = _wrap(text, font, efont, max_w)
    lh = int(size * float(t.get("line_height", 1.2)))
    widths = [_w(_runs(l), font, efont) for l in lines]
    box_w = int(max(widths) + 2 * padx)
    box_h = int(lh * len(lines) + 2 * pady - (lh - size) * 0.4)
    shadow = bool(t.get("shadow", True))
    m = 40 if shadow else 2  # marge pour l'ombre
    img = Image.new("RGBA", (box_w + 2 * m, box_h + 2 * m), (0, 0, 0, 0))
    radius = min(int(t.get("radius", 28)), box_h // 2)
    if shadow:
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((m, m + 8, m + box_w, m + box_h + 8), radius, fill=(0, 0, 0, 110))
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(12)))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((m, m, m + box_w, m + box_h), radius, fill=hex_rgb(t.get("box_color")) + (255,))
    ink = hex_rgb(t.get("color"), (17, 17, 17))
    y = m + pady - int((lh - size) * 0.2)
    for line, lw in zip(lines, widths):
        x = m + (box_w - lw) / 2
        for txt, is_e in _runs(line):
            ft = efont if is_e else font
            if is_e:
                d.text((x, y), txt, font=ft, embedded_color=True)
            else:
                d.text((x, y), txt, font=ft, fill=ink + (255,))
            x += ft.getlength(txt)
        y += lh
    img.save(path)
    return img.size
