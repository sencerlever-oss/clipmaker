"""Visuel 1080×1350 pour un post d'actu (DA ClipMaker : fond encre, photo désaturée en haut, étiquette rouge,
titre en capitales condensées avec les mots-clés en rouge, source et marque en bas).
Photo : image libre de Wikimedia Commons (personne ou lieu cité dans l'article), crédit affiché sur le visuel.
Pas d'image générée par IA d'une personne réelle (ce serait une fausse photo)."""
import io, json, re, urllib.parse, urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).parent
FONTS = ROOT / "fonts"
OUT = ROOT / "jobs" / "news"
OUT.mkdir(parents=True, exist_ok=True)
W, H, PH = 1080, 1350, 780          # largeur, hauteur, hauteur de la photo
INK, RED, PINK, GREY = (14, 14, 18), (232, 32, 42), (255, 86, 96), (160, 160, 172)
UA = {"User-Agent": "ClipMaker/1.0 (outil personnel de veille d'actualite)"}


def _font(name, size):
    try:
        return ImageFont.truetype(str(FONTS / name), size)
    except Exception:
        return ImageFont.truetype("C:/Windows/Fonts/ariblk.ttf", size)


def commons_photo(query):
    """Première photo libre de Wikimedia Commons pour cette recherche : (image PIL, crédit) ou (None, "")."""
    if not query:
        return None, ""
    api = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 8,
        "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo", "iiprop": "url|extmetadata|size",
        "iiurlwidth": 1400})
    data = json.loads(urllib.request.urlopen(urllib.request.Request(api, headers=UA), timeout=20).read())
    pages = sorted((data.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    import unicodedata
    norm = lambda s: unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    # pas de mauvaise personne sur la photo : tous les mots importants de la recherche (noms propres, lieu)
    # doivent figurer dans le nom du fichier, sinon on prend le fond sans photo
    need = [w for w in re.findall(r"[a-z0-9]+", norm(query)) if len(w) >= 4]
    for p in pages:
        if need and not all(w in norm(p.get("title")) for w in need):
            continue
        ii = (p.get("imageinfo") or [{}])[0]
        if not ii.get("thumburl") or (ii.get("width") or 0) < 600 or (ii.get("height") or 0) < 400:
            continue
        meta = ii.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not re.search(r"CC|Public domain|domaine public|PD", lic, re.I):
            continue
        artist = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")).strip()[:40] or "Wikimedia Commons"
        raw = urllib.request.urlopen(urllib.request.Request(ii["thumburl"], headers=UA), timeout=30).read()
        return Image.open(io.BytesIO(raw)).convert("RGB"), f"Photo : {artist} / Wikimedia Commons ({lic})"
    return None, ""


def _cover(img, w, h):
    r = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * r) + 1, int(img.height * r) + 1), Image.LANCZOS)
    x, y = (img.width - w) // 2, max(0, int((img.height - h) * 0.3))  # cadre plutôt en haut (visages)
    return img.crop((x, y, x + w, y + h))


def _wrap(draw, words, font, maxw):
    lines, cur = [], []
    for w in words:
        test = " ".join(cur + [w])
        if cur and draw.textlength(test, font=font) > maxw:
            lines.append(cur); cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def render(nid, headline, highlight, tag, source, brand, query, scene=None, accent=RED):
    img = Image.new("RGB", (W, H), INK)
    photo, credit = None, ""
    try:
        photo, credit = commons_photo(query)
    except Exception as e:
        print("photo actu:", e)
    if not photo and scene:  # pas de vraie photo : illustration IA qui représente la situation (mention affichée)
        try:
            import news_ai
            tmp = OUT / f"{nid}_ia_src.jpg"
            news_ai.generate(scene, tmp, label=False)
            photo, credit = Image.open(tmp).convert("RGB"), "Illustration générée par IA"
        except Exception as e:
            print("illustration IA:", e)
    if photo:
        ph = _cover(photo, W, PH)
        ph = ImageEnhance.Color(ph).enhance(0.55)          # désaturée
        ph = ImageEnhance.Contrast(ph).enhance(1.08)
        img.paste(ph, (0, 0))
    else:  # pas de photo libre : fond dégradé rouge sombre avec motif
        d0 = ImageDraw.Draw(img)
        for y in range(PH):
            t = y / PH
            d0.line([(0, y), (W, y)], fill=(int(60 + 80 * (1 - t)), int(12 + 8 * (1 - t)), int(20 + 10 * (1 - t))))
        for i in range(-H, W, 46):
            d0.line([(i, 0), (i + PH - 8, PH - 8)], fill=(90, 20, 30), width=3)
    # fondu vers le fond encre
    fade = Image.new("L", (1, PH))
    for y in range(PH):
        fade.putpixel((0, y), int(255 * max(0, min(1, (y - PH * 0.45) / (PH * 0.55))) ** 1.4))
    img.paste(Image.new("RGB", (W, PH), INK), (0, 0), fade.resize((W, PH)))
    d = ImageDraw.Draw(img)
    if credit:  # crédit discret en bas du visuel, juste au-dessus du pied (il est aussi dans le texte du post)
        ia = credit.startswith("Illustration")  # mention IA bien lisible
        d.text((W - 64, H - 126), credit[:95], font=_font("Poppins-ExtraBold.ttf", 22 if ia else 17),
               fill=(230, 230, 236) if ia else (120, 120, 132), anchor="rs")
    # étiquette
    ftag = _font("Anton-Regular.ttf", 40)
    tag = (tag or "ACTU").upper()[:22]
    tw = d.textlength(tag, font=ftag)
    d.rectangle([64, PH - 70, 64 + tw + 36, PH - 10], fill=tuple(accent))
    d.text((64 + 18, PH - 40), tag, font=ftag, fill=(255, 255, 255), anchor="lm")
    # titre (taille ajustée pour tenir en 5 lignes max)
    words = (headline or "").upper().split()
    hl = {re.sub(r"\W", "", w.upper()) for w in (highlight or "").split() if w}
    for size in range(104, 54, -4):
        fh = _font("Anton-Regular.ttf", size)
        lines = _wrap(d, words, fh, W - 128)
        if len(lines) <= 5 and PH + 20 + len(lines) * size * 1.08 < H - 160:  # place pour le crédit photo
            break
    y = PH + 20
    for line in lines:
        x = 64
        for w in line:
            col = PINK if re.sub(r"\W", "", w) in hl else (255, 255, 255)
            d.text((x, y), w, font=fh, fill=col)
            x += d.textlength(w + " ", font=fh)
        y += int(size * 1.08)
    # pied : source + marque
    d.line([(64, H - 110), (W - 64, H - 110)], fill=(48, 48, 58), width=2)
    d.text((64, H - 62), f"Source : {source}", font=_font("Poppins-ExtraBold.ttf", 30), fill=GREY, anchor="lm")
    fb = _font("ArchivoBlack-Regular.ttf", 36)
    brand = (brand or "CLIPMAKER").upper()[:20]
    bw = d.textlength(brand, font=fb)
    d.ellipse([W - 64 - bw - 34, H - 72, W - 64 - bw - 14, H - 52], fill=RED)
    d.text((W - 64, H - 62), brand, font=fb, fill=(255, 255, 255), anchor="rm")
    path = OUT / f"{nid}.jpg"
    img.save(path, "JPEG", quality=90)
    return path, credit


def _base(title, n, total, source, brand):
    """Fond commun des pages du carrousel : titre de section, pagination, pied source + marque."""
    img = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 14], fill=RED)
    ftag = _font("Anton-Regular.ttf", 46)
    tw = d.textlength(title.upper(), font=ftag)
    d.rectangle([64, 90, 64 + tw + 40, 162], fill=RED)
    d.text((84, 126), title.upper(), font=ftag, fill=(255, 255, 255), anchor="lm")
    d.text((W - 64, 126), f"{n}/{total}", font=_font("ArchivoBlack-Regular.ttf", 34), fill=GREY, anchor="rm")
    d.line([(64, H - 110), (W - 64, H - 110)], fill=(48, 48, 58), width=2)
    d.text((64, H - 62), f"Source : {source}", font=_font("Poppins-ExtraBold.ttf", 30), fill=GREY, anchor="lm")
    fb = _font("ArchivoBlack-Regular.ttf", 36)
    brand = (brand or "CLIPMAKER").upper()[:20]
    bw = d.textlength(brand, font=fb)
    d.ellipse([W - 64 - bw - 34, H - 72, W - 64 - bw - 14, H - 52], fill=RED)
    d.text((W - 64, H - 62), brand, font=fb, fill=(255, 255, 255), anchor="rm")
    return img, d


def _paragraph(d, text, font, x, y, maxw, fill, lh):
    for line in _wrap(d, text.split(), font, maxw):
        d.text((x, y), " ".join(line), font=font, fill=fill)
        y += lh
    return y


def render_facts(nid, facts, n, total, source, brand):
    """« Ce qui s'est passé » : 3 à 4 faits numérotés."""
    img, d = _base("Ce qui s'est passé", n, total, source, brand)
    facts = [f for f in facts if f][:4]
    for size in (60, 56, 52, 48, 44, 40, 36, 32):
        f = _font("Poppins-ExtraBold.ttf", size)
        heights = [max(len(_wrap(d, t.split(), f, W - 240)) * int(size * 1.3), 70) for t in facts]
        block = sum(heights) + 70 * (len(facts) - 1)
        if block < H - 150 - 260:
            break
    y = int(220 + (H - 150 - 220 - block) / 2)  # bloc centré entre le titre et le pied
    for i, (t, h) in enumerate(zip(facts, heights), 1):
        d.ellipse([64, y + 2, 64 + 64, y + 66], fill=RED)
        d.text((96, y + 34), str(i), font=_font("Anton-Regular.ttf", 40), fill=(255, 255, 255), anchor="mm")
        _paragraph(d, t, f, 160, y, W - 240, (240, 240, 244), int(size * 1.3))
        y += h + 70
    path = OUT / f"{nid}_faits.jpg"
    img.save(path, "JPEG", quality=90)
    return path


def render_reactions(nid, reactions, n, total, source, brand):
    """« Les réactions » : 1 à 3 citations mot pour mot, avec leur auteur."""
    img, d = _base("Les réactions", n, total, source, brand)
    reactions = [r for r in reactions if r.get("quote") and r.get("who")][:3]
    for size in (60, 56, 52, 48, 44, 40, 36, 32, 28):
        f = _font("Poppins-ExtraBold.ttf", size)
        need = sum(len(_wrap(d, ("« " + r["quote"] + " »").split(), f, W - 200)) * int(size * 1.3) + 130 for r in reactions)
        if need < H - 150 - 260:
            break
    y = int(240 + (H - 150 - 240 - need) / 2)  # citations centrées
    for r in reactions:
        d.rectangle([64, y, 74, y + 10], fill=RED)
        d.text((64, y - 30), "“", font=_font("Anton-Regular.ttf", 120), fill=RED)
        y = _paragraph(d, "« " + r["quote"] + " »", f, 130, y + 10, W - 200, (255, 255, 255), int(size * 1.3))
        d.text((130, y + 14), "— " + r["who"], font=_font("Poppins-ExtraBold.ttf", 32), fill=PINK)
        y += 130
    path = OUT / f"{nid}_reactions.jpg"
    img.save(path, "JPEG", quality=90)
    return path
