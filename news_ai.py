"""Illustration générée par IA pour un post d'actu (Gemini image).
Règle : jamais de personne réelle reconnaissable ni de fausse « photo d'événement » ; une illustration
symbolique, style affiche éditoriale, marquée « Illustration générée par IA » sur l'image."""
import base64, io, json, os, urllib.error, urllib.request

from PIL import Image, ImageDraw, ImageFont

MODELS = [os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image"), "gemini-2.5-flash-image"]
STYLE = ("Illustration éditoriale symbolique, style affiche de presse moderne : aplats de couleurs, rouge profond, "
         "noir encre et blanc cassé, texture papier légère, composition forte et lisible, format portrait 4:5. "
         "Interdits : visages de personnes réelles reconnaissables, logos de partis, texte ou lettres dans l'image, "
         "rendu photo réaliste qui pourrait passer pour une vraie photo de l'événement.")


def _key():
    import pipeline
    return pipeline.gemini_key()


def generate(scene, out_path, label=True):
    """scene : description de l'idée à illustrer (fournie par Gemini texte). Renvoie le chemin ou None."""
    body = json.dumps({"contents": [{"parts": [{"text": f"{STYLE}\n\nÀ illustrer : {scene}"}]}],
                       "generationConfig": {"responseModalities": ["IMAGE"]}}).encode()
    last = None
    for model in MODELS:
        req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                     data=body, headers={"Content-Type": "application/json", "x-goog-api-key": _key()})
        try:
            data = json.loads(urllib.request.urlopen(req, timeout=120).read())
        except urllib.error.HTTPError as e:
            last = f"{model} : {e.code} {e.read().decode('utf-8', 'ignore')[:160]}"
            continue
        for part in (data.get("candidates") or [{}])[0].get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                img = Image.open(io.BytesIO(base64.b64decode(inline["data"]))).convert("RGB")
                return _frame(img, out_path, label)
        last = f"{model} : pas d'image dans la réponse"
    # Gemini image demande la facturation Google activée : sinon, service gratuit Pollinations (sans clé)
    try:
        return _pollinations(scene, out_path, label)
    except Exception as e:
        last = f"{last} ; Pollinations : {e}"
    raise RuntimeError("Illustration IA impossible (" + str(last)[:200] + ")")


POLL_STYLE = ("editorial poster illustration, symbolic and conceptual, flat vector shapes, bold graphic design, "
              "deep red, ink black and off-white palette, subtle paper texture, strong composition, "
              "no text, no letters, no logos, no recognizable real people, not a photograph")


def _pollinations(scene_en, out_path, label=True):
    import urllib.parse, random
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(f"{POLL_STYLE}. Scene: {scene_en}")
           + f"?width=1080&height=1350&nologo=true&seed={random.randint(1, 99999)}")  # modèle gratuit par défaut
    raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ClipMaker/1.0"}), timeout=150).read()
    return _frame(Image.open(io.BytesIO(raw)).convert("RGB"), out_path, label)


def _frame(img, out_path, label=True):
    """Met l'image au format 1080×1350 et ajoute la mention obligatoire « Illustration générée par IA »."""
    W, H = 1080, 1350
    r = max(W / img.width, H / img.height)
    img = img.resize((int(img.width * r) + 1, int(img.height * r) + 1), Image.LANCZOS)
    x, y = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((x, y, x + W, y + H))
    if not label:  # utilisée comme fond de la couverture : la mention IA est écrite par la couverture
        img.save(out_path, "JPEG", quality=92)
        return out_path
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(str(__import__("pathlib").Path(__file__).parent / "fonts" / "Poppins-ExtraBold.ttf"), 26)
    label = "ILLUSTRATION GÉNÉRÉE PAR IA"
    tw = d.textlength(label, font=f)
    # en bas à gauche : la marque éventuelle du service reste visible en bas à droite
    d.rounded_rectangle([40, H - 82, 76 + tw, H - 34], radius=10, fill=(14, 14, 18))
    d.text((58, H - 58), label, font=f, fill=(255, 255, 255), anchor="lm")
    img.save(out_path, "JPEG", quality=90)
    return out_path
