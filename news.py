"""Veille d'actualité → posts Facebook.
Lit les flux RSS de médias (Libération, franceinfo, Le Monde, L'Humanité, Mediapart, StreetPress, Basta!), garde les
articles qui parlent des sujets suivis (par défaut : l'extrême droite), et fait écrire par Gemini un post Facebook
accrocheur, au ton de gauche, mais qui ne dit que ce que l'article dit, avec le lien vers la source.
Rien n'est publié tout seul : chaque post attend ta validation dans la page « Actu »."""
import hashlib, html, json, re, threading, time, urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from fastapi import APIRouter, Body, HTTPException

import db, notify

router = APIRouter()

FEEDS = {
    "Libération": "https://www.liberation.fr/arc/outboundfeeds/rss-all/?outputType=xml",
    "franceinfo": "https://www.francetvinfo.fr/politique.rss",
    "Le Monde": "https://www.lemonde.fr/politique/rss_full.xml",
    "L'Humanité": "https://www.humanite.fr/feed",
    "Mediapart": "https://www.mediapart.fr/articles/feed",
    "StreetPress": "https://www.streetpress.com/rss.xml",
    "Basta!": "https://basta.media/spip.php?page=backend",
}
KEYWORDS = ["extrême droite", "extrême-droite", "RN", "Rassemblement national", "Le Pen", "Bardella", "Zemmour",
            "Reconquête", "Ciotti", "Marion Maréchal", "identitaire", "néonazi", "néo-nazi", "ultradroite",
            "fasciste", "Bolloré", "CNews", "Europe 1", "Retailleau"]
# lignes éditoriales : sources, sujets suivis et consigne de ton (choix dans la page Actu)
LINES = {
    "droite": {
        "label": "Droite / patriote",
        "feeds": {
            "Le Figaro": "https://www.lefigaro.fr/rss/figaro_politique.xml",
            "Le Figaro (France)": "https://www.lefigaro.fr/rss/figaro_actualite-france.xml",
            "Valeurs actuelles": "https://www.valeursactuelles.com/feed",
            "Le JDD": "https://www.lejdd.fr/rss.xml",
            "Europe 1": "https://www.europe1.fr/rss.xml",
            "CNews": "https://www.cnews.fr/rss.xml",
            "Causeur": "https://www.causeur.fr/feed",
            "Boulevard Voltaire": "https://www.bvoltaire.fr/feed/",
        },
        "keywords": ["RN", "Rassemblement national", "Bardella", "Le Pen", "immigration", "insécurité", "délinquance",
                     "police", "frontières", "OQTF", "laïcité", "retraites", "pouvoir d'achat", "impôts", "taxe",
                     "agriculteurs", "Macron", "gouvernement", "LFI", "Mélenchon", "Retailleau", "Zemmour", "souveraineté",
                     "insoumis", "la gauche", "écologistes", "Sandrine Rousseau", "Hidalgo", "Glucksmann", "Faure",
                     "Nouveau Front populaire", "wokisme", "squat", "agression", "narcotrafic", "carburant", "facture"],
        "score_hint": ("Public : électeurs de droite de plus de 60 ans. Note 9-10 : un fait qui les indigne ou les inquiète "
                       "directement (insécurité, agression, immigration, impôts, factures, retraites, agriculteurs), ou une "
                       "déclaration / décision de la gauche (LFI, PS, écologistes) ou du gouvernement qui va les faire réagir. "
                       "Note 7-8 : polémique politique claire avec des personnalités connues (Bardella, Le Pen, Retailleau, "
                       "Mélenchon…). Note 1-5 : sujet tiède, technique, local sans enjeu, ou qui n'intéresse pas ce public."),
        "tone": ("Page Facebook d'actualité engagée à droite, proche des idées du Rassemblement national : défense de la France "
                 "et de ses traditions, sécurité, maîtrise de l'immigration, pouvoir d'achat, retraites, agriculteurs, critique "
                 "du gouvernement et de la gauche."),
        "limits": ("Critique les décisions, les politiques et les responsables publics, jamais des gens pour leur origine, "
                   "leur religion ou leur couleur de peau : pas de généralisation (« les immigrés », « les musulmans »…), "
                   "pas de propos haineux ni d'appel à la violence."),
        "accent": (29, 62, 138),   # bleu marine pour l'étiquette
    },
    "gauche": {
        "label": "Gauche",
        "feeds": FEEDS,
        "keywords": KEYWORDS,
        "tone": ("Page Facebook d'actualité engagée à gauche : justice sociale, antiracisme, défense de la démocratie."),
        "limits": "Pas d'insulte ni d'attaque sur la vie privée.",
        "accent": (232, 32, 42),
    },
}
AUDIENCE = ("Public visé : des personnes de plus de 60 ans. Écris simplement : phrases courtes, mots courants, pas d'anglicisme "
            "ni d'argot, pas d'abréviation, 1 emoji maximum, ton direct et chaleureux, termine par une question simple "
            "(« Et vous, qu'en pensez-vous ? »).")
MAX_DRAFTS_PER_RUN = 4          # limite les appels à Gemini
EVERY = 3600                    # relevé toutes les heures
_busy = {"on": False, "msg": ""}
_last = {"run": 0.0}
ATOM = "{http://www.w3.org/2005/Atom}"


def init():
    with db.conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS news(
          id TEXT PRIMARY KEY, source TEXT, title TEXT, link TEXT, summary TEXT, published REAL, fetched REAL,
          status TEXT DEFAULT 'new', post TEXT, score INTEGER, account_id INTEGER, fb_id TEXT, error TEXT);""")
        cols = {r[1] for r in c.execute("PRAGMA table_info(news)")}
        for col in ("headline", "highlight", "tag", "img_query", "card", "credit",  # visuel du post
                    "facts", "reactions", "scene", "images",                        # carrousel
                    "sched_at"):                                                     # post programmé
            if col not in cols:
                c.execute(f"ALTER TABLE news ADD COLUMN {col} TEXT")


def settings():
    try:
        s = json.loads(db.get_setting("news_settings") or "{}")
    except Exception:
        s = {}
    line = s.get("line") if s.get("line") in LINES else "droite"
    L = LINES[line]
    return {"line": line, "lines": {k: v["label"] for k, v in LINES.items()},
            "keywords": s.get("keywords") or L["keywords"], "feeds": L["feeds"],
            "on": s.get("on", True), "account_id": s.get("account_id"), "auto": bool(s.get("auto"))}


def _clean(s):
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    return re.sub(r"\s+", " ", s).strip()


def _date(s):
    try:
        return parsedate_to_datetime(s).timestamp()
    except Exception:
        try:
            from datetime import datetime
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except Exception:
            return time.time()


def fetch_feed(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (lecteur RSS ClipMaker)"})
    root = ET.fromstring(urllib.request.urlopen(req, timeout=20).read())
    out = []
    for it in root.findall(".//item"):
        out.append({"title": _clean(it.findtext("title")), "link": (it.findtext("link") or "").strip(),
                    "summary": _clean(it.findtext("description"))[:1200], "published": _date(it.findtext("pubDate"))})
    for it in root.findall(f".//{ATOM}entry"):
        link = it.find(f"{ATOM}link")
        out.append({"title": _clean(it.findtext(f"{ATOM}title")), "link": link.get("href") if link is not None else "",
                    "summary": _clean(it.findtext(f"{ATOM}summary") or it.findtext(f"{ATOM}content"))[:1200],
                    "published": _date(it.findtext(f"{ATOM}updated") or it.findtext(f"{ATOM}published"))})
    return [a for a in out if a["title"] and a["link"]]


def _matches(a, keywords):
    text = f" {a['title']} {a['summary']} "
    for k in keywords:
        k = k.strip()
        if not k:
            continue
        # sigles courts (RN) : mot entier et majuscules ; le reste : sans tenir compte des majuscules
        if len(k) <= 3 and k.isupper():
            if re.search(rf"(?<![A-Za-zÀ-ÿ]){re.escape(k)}(?![A-Za-zÀ-ÿ])", text):
                return True
        elif k.lower() in text.lower():
            return True
    return False


def article_text(url):
    """Texte de l'article (paragraphes de la page), pour que Gemini connaisse l'événement et les réactions.
    Les articles payants ne donnent que le début : on s'en contente."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130 Safari/537.36",
                                                   "Accept-Language": "fr-FR,fr;q=0.9"})
        raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
    except Exception:
        return ""
    body = re.search(r"<article\b.*?</article>", raw, re.S | re.I)
    paras = re.findall(r"<p\b[^>]*>(.*?)</p>", body.group(0) if body else raw, re.S | re.I)
    text = " ".join(t for t in (_clean(p) for p in paras) if len(t) > 60)
    return text[:7000]


PROMPT = """Tu gères une Page Facebook d'actualité politique engagée à gauche. À partir de l'article ci-dessous,
écris UN post Facebook qui raconte l'événement ET les réactions qu'il a suscitées, et qui donne envie de réagir.

Ligne de la Page : {tone}
{audience}

Règles impératives :
- N'affirme QUE ce que dit l'article. N'invente aucun chiffre, citation, nom, réaction ni fait.
- Ton engagé et accrocheur selon la ligne de la Page, mais pas d'insulte, pas d'attaque sur la vie privée,
  pas d'accusation que l'article ne fait pas (diffamation). {limits}
- Une citation n'est possible que si elle figure mot pour mot dans le texte fourni, avec son auteur.
- Structure : 1re ligne = accroche forte (une question, un chiffre ou un contraste frappant, 1 ou 2 emojis max),
  puis ce qui s'est passé (2 ou 3 phrases), puis les réactions (qui a dit quoi, d'après l'article ; s'il n'y en a pas,
  n'en invente pas), puis une question qui invite à commenter, puis « Source : {source} », puis 2 ou 3 hashtags.
- 900 caractères maximum, en français, pas de lien dans le texte (il est ajouté à part).
- "facts" : 3 ou 4 faits clés de l'événement, une phrase courte chacun (max 120 caractères) ;
- "reactions" : 0 à 3 réactions tirées de l'article, {{"who": "nom et fonction", "quote": "citation MOT POUR MOT, max 150 caractères"}} ;
- "scene_en" : en anglais, une scène SYMBOLIQUE à illustrer (objets, lieux, métaphore visuelle), sans personne réelle,
  sans logo ni texte (ex. « a town hall door locked with a padlock, funeral flowers in front »).
- "relevant" : false si l'article ne concerne pas vraiment les sujets suivis ({topics}).
- "score" : de 1 à 10, les chances que ce post fasse beaucoup de vues, de commentaires et de partages chez le public
  de la Page. {score_hint}
Pour le visuel :
- "headline" : titre choc, factuel et très simple de 35 à 65 caractères (sans emoji), lisible d'un coup d'œil ;
- "highlight" : 1 à 3 mots du headline à mettre en couleur (les plus forts) ;
- "tag" : étiquette de 1 à 3 mots en capitales (ex. « SÉCURITÉ », « IMMIGRATION », « RETRAITES », « POLITIQUE ») ;
- "image_query" : recherche d'une photo sur Wikimedia Commons : la personne ou le lieu principal cité
  (ex. « Jordan Bardella », « Assemblée nationale hémicycle », « Grenay Pas-de-Calais »), "" si rien de précis.

Article ({source}) : {title}
Résumé : {summary}
Texte : {body}

Réponds UNIQUEMENT avec du JSON : {{"post": "...", "relevant": true, "score": 7, "headline": "...", "highlight": "...", "tag": "...", "image_query": "...", "facts": ["..."], "reactions": [{{"who": "...", "quote": "..."}}], "scene_en": "..."}}"""


def draft(row):
    import meta
    s = settings()
    body = article_text(row["link"])
    L = LINES[s["line"]]
    p = PROMPT.replace("Tu gères une Page Facebook d'actualité politique engagée à gauche.", "Tu gères une Page Facebook d'actualité.").format(
        source=row["source"], title=row["title"], summary=row["summary"] or "(pas de résumé)", tone=L["tone"],
        limits=L["limits"], audience=AUDIENCE, score_hint=L.get("score_hint", "Actualité forte, polémique, chiffre marquant = élevé."),
        body=body or "(texte indisponible : utilise le titre et le résumé)", topics=", ".join(s["keywords"][:8]))
    txt = meta.gemini_json(p, timeout=120)
    d = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    src = _clean(row["title"] + " " + (row["summary"] or "") + " " + body).lower()
    # citation gardée seulement si on la retrouve vraiment dans l'article (pas de propos inventés)
    reacts = [{"who": str(r.get("who", ""))[:60], "quote": str(r.get("quote", ""))[:170]} for r in d.get("reactions") or []
              if isinstance(r, dict) and r.get("quote") and _clean(r["quote"]).lower()[:40] in src]
    vis = {"headline": str(d.get("headline") or row["title"])[:110], "highlight": str(d.get("highlight") or "")[:60],
           "tag": str(d.get("tag") or "ACTU")[:24], "img_query": str(d.get("image_query") or "")[:80],
           "facts": json.dumps([str(f)[:140] for f in (d.get("facts") or [])][:4], ensure_ascii=False),
           "reactions": json.dumps(reacts, ensure_ascii=False), "scene": str(d.get("scene_en") or "")[:300]}
    db.update("news", row["id"], **vis)
    return str(d.get("post") or "").strip(), bool(d.get("relevant", True)), int(d.get("score") or 5)


def make_card(nid):
    """(Re)fait le visuel du post ; les anciens brouillons sans titre de visuel en reçoivent un via Gemini."""
    import news_card
    row = db.q("SELECT * FROM news WHERE id=?", (nid,), one=True)
    if not row:
        return None
    if not row.get("headline") or row.get("facts") is None:  # brouillon d'avant le carrousel : on le complète
        post, _, score = draft(row)
        db.update("news", nid, post=post or row.get("post"), score=score)
        row = db.q("SELECT * FROM news WHERE id=?", (nid,), one=True)
    s = settings()
    fb = db.q("SELECT name FROM accounts WHERE id=?", (s.get("account_id"),), one=True) if s.get("account_id") else None
    brand = s.get("brand") or (fb or {}).get("name") or "CLIPMAKER"
    # une seule image par post : la vraie photo si on en trouve une, sinon une illustration IA de la situation
    path, credit = news_card.render(nid, row["headline"], row["highlight"], row["tag"], row["source"], brand,
                                    row["img_query"], scene=row.get("scene"), accent=LINES[s["line"]]["accent"])
    db.update("news", nid, card=path.name, credit=credit, images=json.dumps([path.name]))
    return path


def run():
    """Relevé des flux + brouillons pour les nouveaux articles qui parlent des sujets suivis."""
    if _busy["on"]:
        return
    _busy.update(on=True, msg="Lecture des flux…")
    try:
        s = settings()
        new = 0
        for name, url in s["feeds"].items():
            try:
                arts = fetch_feed(url)
            except Exception as e:
                print("actu:", name, e)
                continue
            for a in arts:
                if time.time() - a["published"] > 3 * 86400 or not _matches(a, s["keywords"]):
                    continue
                aid = hashlib.sha1(a["link"].encode()).hexdigest()[:16]
                if db.q("SELECT 1 FROM news WHERE id=?", (aid,), one=True):
                    continue
                db.x("INSERT INTO news(id,source,title,link,summary,published,fetched,status) VALUES(?,?,?,?,?,?,?,?)",
                     (aid, name, a["title"], a["link"], a["summary"], a["published"], time.time(), "new"))
        made = 0
        for row in db.q("SELECT * FROM news WHERE status='new' ORDER BY published DESC LIMIT ?", (MAX_DRAFTS_PER_RUN,)):
            _busy["msg"] = f"Rédaction : {row['title'][:50]}…"
            try:
                post, relevant, score = draft(row)
                db.update("news", row["id"], post=post, score=score, status="draft" if relevant and post else "ignored")
                made += bool(relevant and post)
                if relevant and post:
                    try:
                        make_card(row["id"])
                    except Exception as e:
                        print("visuel actu:", e)
            except Exception as e:
                db.update("news", row["id"], status="error", error=str(e)[:200])
        for row in db.q("SELECT id FROM news WHERE status='draft' AND (images IS NULL OR images='') LIMIT 4"):
            _busy["msg"] = "Création des visuels…"  # brouillons d'avant les visuels
            try:
                make_card(row["id"])
            except Exception as e:
                print("visuel actu:", e)
        if made and not s.get("auto"):  # en pilote automatique, pas d'alerte « à valider » : ils partent tout seuls
            notify.send("trend", f"Actu : {made} post{'s' if made > 1 else ''} Facebook à valider",
                        "Relis-les dans ClipMaker → Actu avant de publier.", "#/actu", "newspaper")
    finally:
        _busy.update(on=False, msg="")
        _last["run"] = time.time()


AUTO_MIN_SCORE, AUTO_PER_DAY, AUTO_GAP, AUTO_HOURS = 7, 4, 2 * 3600, (8, 23)
DRAFT_MAX_AGE = 36 * 3600       # brouillon plus vieux : l'actu est passée, il est rangé tout seul

REVIEW = """Tu relis un post Facebook avant sa publication automatique (personne d'autre ne le relira).
Compare-le à l'article source. Réponds "ok": false si UNE de ces conditions est vraie :
- le post affirme un fait, un chiffre, un nom, une citation ou une réaction qui n'est pas dans l'article ;
- il accuse quelqu'un de quelque chose que l'article ne dit pas (risque de diffamation) ;
- il vise des gens pour leur origine, leur religion ou leur couleur de peau, généralise sur un groupe,
  contient des propos haineux ou appelle à la violence ;
- il est incompréhensible ou ne parle pas de l'article.
Si le problème est petit (une phrase en trop, un mot excessif), corrige-le dans "post" et mets "ok": true.

Article ({source}) : {title}
Résumé : {summary}
Texte : {body}

Post à relire :
{post}

Réponds UNIQUEMENT avec du JSON : {{"ok": true, "reason": "explication courte", "post": "post final (corrigé si besoin)"}}"""


def review(row):
    """Relecture automatique par Gemini : (ok, raison, post final)."""
    import meta
    body = article_text(row["link"])
    txt = meta.gemini_json(REVIEW.format(source=row["source"], title=row["title"], summary=row["summary"] or "",
                                         body=body or "(texte indisponible : juge avec le titre et le résumé)",
                                         post=row["post"]), timeout=120)
    d = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    post = str(d.get("post") or "").strip()
    # garde-fou : un post « corrigé » vide ou réduit à presque rien = on garde l'original
    if len(post) < 0.5 * len(row["post"] or ""):
        post = row["post"]
    return bool(d.get("ok")), str(d.get("reason") or "")[:200], post


def _tidy():
    """Range les brouillons trop vieux (actu passée) pour qu'il n'y ait rien à trier à la main."""
    db.x("""UPDATE news SET status='ignored', error='actu trop ancienne, rangée automatiquement'
            WHERE status IN ('draft','new') AND published<?""", (time.time() - DRAFT_MAX_AGE,))


FB_SLOTS = [(8, 0), (12, 0), (16, 0), (20, 0)]   # heures préférées (4 h d'écart) ; décalées si un autre post gêne
FB_GAP = 3 * 3600               # jamais deux posts à moins de 3 h l'un de l'autre
FB_HOURS = (8, 22)              # pas de post la nuit
FB_AHEAD = 10 * 3600            # un créneau est rempli au plus 10 h avant (l'actu reste fraîche)
_page_cache = {"at": 0.0, "times": []}


def _page_times():
    """Heures de TOUS les posts de la Page (programmés + publiés), même ceux faits hors ClipMaker. Relu toutes les 10 min."""
    if time.time() - _page_cache["at"] < 600:
        return _page_cache["times"]
    from datetime import datetime
    times = []
    # les reels / clips vidéo de la Page ne comptent pas : seulement les posts (texte, photo, lien)
    clip_titles = [norm_title(r["title"]) for r in db.q("""SELECT COALESCE(p.title, c.title) title FROM publications p
                   JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id WHERE a.platform='facebook'""") if r["title"]]
    is_reel = lambda p: p.get("video") or any(t and norm_title(p.get("message"))[:len(t)] == t for t in clip_titles)
    try:
        d = fb_posts()
        times = [float(p["scheduled"]) for p in d["scheduled"] if p.get("scheduled") and not is_reel(p)]
        for p in d["published"]:
            if is_reel(p):
                continue
            try:
                times.append(datetime.strptime(p["created"], "%Y-%m-%dT%H:%M:%S%z").timestamp())
            except Exception:
                pass
    except Exception as e:
        print("posts de la Page:", e)
        if _page_cache["times"]:
            return _page_cache["times"]
    _page_cache.update(at=time.time(), times=times)
    return times


def norm_title(s):
    return re.sub(r"[^a-z0-9à-ÿ]+", " ", str(s or "").lower()).strip()[:40]


def _all_times():
    """Toutes les heures de posts connues : ClipMaker (programmés, publiés) + la Page Facebook."""
    rows = db.q("SELECT sched_at FROM news WHERE status IN ('scheduled','published') AND sched_at IS NOT NULL")
    done = [float(t) for t in json.loads(db.get_setting("news_auto_log") or "[]")]
    times = [float(r["sched_at"]) for r in rows] + done + _page_times()  # les reels / clips vidéo ne comptent pas
    out = []
    for t in sorted(times):  # le même post vu des deux côtés n'est compté qu'une fois
        if not out or abs(t - out[-1]) > 120:
            out.append(t)
    return out


def _day_posts(day0):
    """Posts ce jour-là (toutes sources) et sujets des posts ClipMaker du jour."""
    tags = [r["tag"] for r in db.q("SELECT tag FROM news WHERE status IN ('scheduled','published') AND sched_at>=? AND sched_at<?",
                                   (day0, day0 + 86400))]
    return [t for t in _all_times() if day0 <= t < day0 + 86400], tags


def _next_slot():
    """Prochain créneau libre (15 min à 10 h devant nous) : 4 posts par jour maximum, toujours à 3 h ou plus de
    n'importe quel autre post de la Page (y compris la veille et le lendemain), entre 8 h et 22 h.
    Les heures préférées d'abord, sinon la première demi-heure qui respecte l'écart."""
    from datetime import datetime, timedelta
    now = time.time()
    all_t = _all_times()
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for k in (0, 1):
        day = base + timedelta(days=k)
        times, tags = _day_posts(day.timestamp())
        if len(times) >= AUTO_PER_DAY:
            continue
        pref = [day.replace(hour=h, minute=m).timestamp() for h, m in FB_SLOTS]
        other = [day.replace(hour=h, minute=m).timestamp() for h in range(FB_HOURS[0], FB_HOURS[1] + 1) for m in (0, 30)
                 if h < FB_HOURS[1] or m == 0]
        for ts in pref + sorted(set(other) - set(pref)):
            if now + 15 * 60 <= ts <= now + FB_AHEAD and all(abs(ts - t) >= FB_GAP for t in all_t):
                return ts, tags
    return None, []


def auto_publish():
    """Pilote automatique Facebook : 4 posts par jour, programmés chez Facebook sur les créneaux FB_SLOTS.
    Pour chaque créneau libre, le brouillon qui a le plus de chances de faire réagir (note Gemini, 7/10 minimum,
    article de moins de 24 h, sujet différent des autres posts du jour si possible), relu par Gemini avant l'envoi.
    Un post refusé à la relecture est rangé (pas publié) ; on passe au suivant. Après 3 échecs de publication
    d'affilée (Page déconnectée…), la publication auto se coupe et te prévient."""
    s = settings()
    _tidy()
    if not s.get("auto") or not s.get("account_id"):
        return
    when, tags = _next_slot()
    if not when:
        return
    for _ in range(3):  # jusqu'à 3 brouillons relus par passage si les premiers sont refusés
        cands = db.q("""SELECT * FROM news WHERE status='draft' AND score>=? AND published>? AND post<>''
                        ORDER BY score DESC, published DESC LIMIT 8""", (AUTO_MIN_SCORE, time.time() - 86400))
        if not cands:
            return
        # à note égale, un sujet pas encore traité ce jour-là (pas 4 posts « SÉCURITÉ » d'affilée)
        row = sorted(cands, key=lambda r: (-(r["score"] or 0) + (0.5 if r["tag"] in tags else 0), -(r["published"] or 0)))[0]
        try:
            ok, reason, post = review(row)
        except Exception as e:
            print("relecture actu:", e)
            return  # Gemini indisponible : on réessaie dans 10 min, on ne publie rien sans relecture
        if not ok:
            db.update("news", row["id"], status="ignored", error=f"refusé à la relecture auto : {reason}"[:200])
            continue
        if post != row["post"]:
            db.update("news", row["id"], post=post)
        try:
            if not row.get("card"):
                make_card(row["id"])
            fid = publish(row["id"], int(s["account_id"]), post, when=when)
        except Exception as e:
            err = str(getattr(e, "detail", e))[:200]
            fails = int(db.get_setting("news_auto_fails") or 0) + 1
            db.set_setting("news_auto_fails", str(fails))
            db.update("news", row["id"], error=err)
            if fails >= 3:
                save_settings({"auto": False})
                notify.send("failed", "Actu : publication auto coupée", f"3 échecs d'affilée. Dernier : {err[:120]}",
                            "#/actu", "warning")
            return
        db.set_setting("news_auto_fails", "0")
        from datetime import datetime
        notify.send("published", f"Actu programmée sur Facebook à {datetime.fromtimestamp(when):%H:%M}",
                    row["title"][:120], "#/actu", "newspaper")
        return


def tick():
    if settings()["on"] and time.time() - _last["run"] > EVERY and not _busy["on"]:
        threading.Thread(target=run, daemon=True).start()
    try:  # rapport refait toutes les 6 h
        at = json.loads(db.get_setting("news_report") or "{}").get("at", 0)
    except Exception:
        at = 0
    if settings()["on"] and time.time() - at > 6 * 3600 and not _report_busy["on"] and not _busy["on"]:
        threading.Thread(target=build_report, daemon=True).start()
    if time.time() - _last.get("auto", 0) > 600 and not _busy["on"]:  # toutes les 10 min
        _last["auto"] = time.time()
        threading.Thread(target=auto_publish, daemon=True).start()


def publish(nid, account_id, text, when=None):
    """Publie sur la Page Facebook : le texte validé + le lien de l'article.
    when (timestamp) : post programmé chez Facebook, qui le met en ligne lui-même (PC éteint possible)."""
    import meta_api
    acc = db.q("SELECT * FROM accounts WHERE id=? AND platform='facebook'", (account_id,), one=True)
    if not acc:
        raise HTTPException(400, "Connecte d'abord ta Page Facebook (Comptes → Connecter Facebook).")
    sched = {}
    if when:
        when = int(when)
        if not (time.time() + 11 * 60 <= when <= time.time() + 74 * 86400):
            raise HTTPException(400, "Facebook accepte une programmation entre 10 minutes et 75 jours à l'avance.")
        from datetime import datetime
        near = [t for t in _all_times() if abs(t - when) < FB_GAP]
        if near:
            raise HTTPException(400, f"Un autre post sort à {datetime.fromtimestamp(near[0]):%H:%M} le {datetime.fromtimestamp(near[0]):%d/%m} : "
                                     "il faut au moins 3 h d'écart entre deux posts. Choisis une autre heure.")
        d0 = datetime.fromtimestamp(when).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        if len(_day_posts(d0)[0]) >= AUTO_PER_DAY:
            raise HTTPException(400, f"Il y a déjà {AUTO_PER_DAY} posts ce jour-là (maximum). Choisis un autre jour.")
        sched = {"published": "false", "scheduled_publish_time": str(when)}
    row = db.q("SELECT * FROM news WHERE id=?", (nid,), one=True)
    tok = json.loads(acc["token"])["access_token"]
    card = CARDS / (row.get("card") or "")
    imgs = [CARDS / f for f in json.loads(row.get("images") or "[]") if (CARDS / f).exists()]
    # fin du texte : lien de l'article + crédit de la photo (exigé par la licence Creative Commons)
    tail = f"\n\n👉 Lire l'article : {row['link']}" + (f"\n📷 {row['credit']}" if row.get("credit") else "")
    if len(imgs) > 1:
        # post à plusieurs images : chaque image envoyée sans être publiée, puis un seul post qui les regroupe
        ids = [_upload_photo(acc["remote_id"], tok, p, "", published=False).get("id") for p in imgs]
        params = {"message": text + tail, **sched}
        for i, mid in enumerate(i for i in ids if i):
            params[f"attached_media[{i}]"] = json.dumps({"media_fbid": mid})
        r = meta_api._post(f"{acc['remote_id']}/feed", tok, **params)
    elif row.get("card") and card.exists():
        # post photo : le visuel + le texte, le lien de l'article à la fin (les posts photo sont mieux diffusés)
        r = _upload_photo(acc["remote_id"], tok, card, text + tail, extra=sched)
    else:
        r = meta_api._post(f"{acc['remote_id']}/feed", tok, message=text, link=row["link"], **sched)
    fid = r.get("post_id") or r.get("id")
    if not fid:
        raise HTTPException(400, "Facebook a refusé la publication : " + str(r)[:200])
    db.update("news", nid, status="scheduled" if when else "published", post=text, account_id=account_id, fb_id=fid,
              sched_at=when or None)
    return fid


CARDS = __import__("pathlib").Path(__file__).parent / "jobs" / "news"


def _upload_photo(page_id, token, path, caption, published=True, extra=None):
    """Envoi multipart d'une image vers /{page}/photos (publiée tout de suite, gardée pour un post à plusieurs
    images, ou programmée avec extra = {published: false, scheduled_publish_time})."""
    import uuid, urllib.error
    b = uuid.uuid4().hex
    parts = []
    fields = {"caption": caption, "published": "true" if published else "false", "access_token": token, **(extra or {})}
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="source"; filename="{path.name}"\r\n'
                 f"Content-Type: image/jpeg\r\n\r\n".encode() + path.read_bytes() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    import meta_api
    req = urllib.request.Request(f"{meta_api.G}/{page_id}/photos", data=b"".join(parts), method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=120).read())
    except urllib.error.HTTPError as e:
        raise HTTPException(400, "Facebook a refusé la photo : " + e.read().decode("utf-8", "ignore")[:200])


# ---------------- rapport : ce qui fait réagir ----------------
_report_busy = {"on": False}


def page_stats():
    """Réactions, commentaires et partages des posts publiés par ClipMaker sur la Page Facebook."""
    out = []
    for r in db.q("SELECT n.*, a.token FROM news n JOIN accounts a ON a.id=n.account_id WHERE n.status='published' AND n.fb_id IS NOT NULL"):
        try:
            import meta_api
            tok = json.loads(r["token"])["access_token"]
            d = meta_api._get(r["fb_id"], tok, fields="reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares,permalink_url")
            out.append({"title": r["title"], "headline": r["headline"], "source": r["source"],
                        "likes": ((d.get("reactions") or {}).get("summary") or {}).get("total_count", 0),
                        "comments": ((d.get("comments") or {}).get("summary") or {}).get("total_count", 0),
                        "shares": (d.get("shares") or {}).get("count", 0), "url": d.get("permalink_url")})
        except Exception as e:
            print("stats post actu:", e)
    return sorted(out, key=lambda x: -(x["likes"] + 3 * x["comments"] + 5 * x["shares"]))


def trending_videos(keywords):
    """Vidéos YouTube les plus vues de la semaine sur les sujets suivis (signal de ce qui intéresse en ce moment)."""
    import urllib.parse, yt_dlp
    seen, vids = set(), []
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True,
            "extractor_args": {"youtube": {"lang": ["fr"]}}, "http_headers": {"Accept-Language": "fr-FR,fr;q=0.9"}}
    with yt_dlp.YoutubeDL(opts) as y:
        for kw in keywords[:5]:
            url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": kw, "sp": "CAMSBAgDEAE"})
            try:
                res = y.extract_info(url, download=False) or {}
            except Exception as e:
                print("rapport youtube:", kw, e)
                continue
            for e in (res.get("entries") or [])[:12]:
                if e.get("id") in seen or (e.get("duration") or 0) < 30:
                    continue
                seen.add(e.get("id"))
                vids.append({"id": e.get("id"), "title": e.get("title"), "channel": e.get("channel") or e.get("uploader"),
                             "views": e.get("view_count") or 0, "url": f"https://www.youtube.com/watch?v={e.get('id')}",
                             "keyword": kw})
    return sorted(vids, key=lambda v: -v["views"])[:15]


def build_report():
    if _report_busy["on"]:
        return
    _report_busy["on"] = True
    try:
        import meta
        s = settings()
        vids = trending_videos(s["keywords"])
        if vids:  # de quoi ça parle, en une phrase, pour chaque vidéo
            lst = "\n".join(f"{i}. {v['title']} ({v['channel']})" for i, v in enumerate(vids))
            txt = meta.gemini_json("Pour chaque vidéo YouTube ci-dessous, dis en une phrase simple de quoi elle parle "
                                   "(d'après son titre uniquement, sans rien inventer) et donne le thème en 1 ou 2 mots.\n"
                                   f"{lst}\nRéponds UNIQUEMENT en JSON : [{{\"i\": 0, \"topic\": \"...\", \"theme\": \"...\"}}]", timeout=90)
            for t in json.loads(txt[txt.index("["): txt.rindex("]") + 1]):
                if isinstance(t, dict) and 0 <= int(t.get("i", -1)) < len(vids):
                    vids[int(t["i"])].update(topic=str(t.get("topic") or ""), theme=str(t.get("theme") or ""))
        db.set_setting("news_report", json.dumps({"at": time.time(), "videos": vids, "posts": page_stats()}, ensure_ascii=False))
    except Exception as e:  # on note l'heure quand même : pas de nouvel essai avant 6 h
        print("rapport actu:", e)
        db.set_setting("news_report", json.dumps({"at": time.time(), "videos": [], "posts": [], "error": str(e)[:200]}))
    finally:
        _report_busy["on"] = False


def post_from_video(v):
    """Fait un post à partir d'un sujet qui marche sur YouTube (titre + thème, pas le contenu de la vidéo)."""
    nid = hashlib.sha1(("yt:" + str(v.get("id"))).encode()).hexdigest()[:16]
    if not db.q("SELECT 1 FROM news WHERE id=?", (nid,), one=True):
        db.x("INSERT INTO news(id,source,title,link,summary,published,fetched,status) VALUES(?,?,?,?,?,?,?,?)",
             (nid, f"YouTube · {v.get('channel') or '?'}", str(v.get("title"))[:300], v.get("url"),
              str(v.get("topic") or v.get("title"))[:1200], time.time(), time.time(), "new"))
    row = db.q("SELECT * FROM news WHERE id=?", (nid,), one=True)
    post, _, score = draft(row)
    db.update("news", nid, post=post, score=score, status="draft")
    make_card(nid)
    return nid


# ---------------- API ----------------
@router.get("/api/news/report")
def report():
    try:
        r = json.loads(db.get_setting("news_report") or "{}")
    except Exception:
        r = {}
    return dict(r, busy=_report_busy["on"])


@router.post("/api/news/report/refresh")
def report_refresh():
    if not _report_busy["on"]:
        threading.Thread(target=build_report, daemon=True).start()
    return {"ok": True}


@router.post("/api/news/from-video")
def from_video(body: dict = Body(...)):
    return {"id": post_from_video(body)}


@router.post("/api/news/reset")
def reset_drafts():
    """Met de côté tous les brouillons non publiés (changement de ligne), puis relance un relevé."""
    n = db.q("SELECT COUNT(*) c FROM news WHERE status IN ('draft','new','error')", one=True)["c"]
    db.x("UPDATE news SET status='ignored' WHERE status IN ('draft','new','error')")
    refresh()
    return {"ignored": n}


@router.get("/api/news")
def list_news(status: str = "draft"):
    _sched_done()
    st = {"draft": ("draft",), "published": ("published",), "scheduled": ("scheduled",)}.get(
        status, ("draft", "scheduled", "published", "ignored", "error", "new"))
    order = {"draft": "score DESC, published DESC", "scheduled": "sched_at"}.get(status, "published DESC")
    rows = db.q(f"SELECT * FROM news WHERE status IN ({','.join('?' * len(st))}) ORDER BY {order} LIMIT 80", st)
    return {"items": rows, "busy": _busy, "settings": settings(), "last": _last["run"],
            "fb": db.q("SELECT id, name FROM accounts WHERE platform='facebook'")}


@router.post("/api/news/refresh")
def refresh():
    if not _busy["on"]:
        threading.Thread(target=run, daemon=True).start()
    return {"ok": True}


@router.patch("/api/news/{nid}")
def edit(nid: str, body: dict = Body(...)):
    db.update("news", nid, post=str(body.get("post") or "")[:3000])
    return {"ok": True}


@router.post("/api/news/{nid}/ignore")
def ignore(nid: str):
    db.update("news", nid, status="ignored")
    return {"ok": True}


@router.post("/api/news/{nid}/redraft")
def redraft(nid: str):
    row = db.q("SELECT * FROM news WHERE id=?", (nid,), one=True)
    if not row:
        raise HTTPException(404)
    post, _, score = draft(row)
    db.update("news", nid, post=post, score=score, status="draft")
    try:
        make_card(nid)
    except Exception as e:
        print("visuel actu:", e)
    return {"post": post, "score": score, "card": f"/api/news/{nid}/card.jpg?v={int(time.time())}"}


@router.post("/api/news/{nid}/card")
def card_api(nid: str):
    """(Re)génère le visuel du post."""
    p = make_card(nid)
    if not p:
        raise HTTPException(404)
    return {"card": f"/api/news/{nid}/card.jpg?v={int(time.time())}"}


@router.get("/api/news/{nid}/card.jpg")
def card_file(nid: str, i: int = 0):
    """Image n° i du carrousel (0 = couverture)."""
    from fastapi.responses import FileResponse
    row = db.q("SELECT card, images FROM news WHERE id=?", (nid,), one=True)
    files = json.loads((row or {}).get("images") or "[]") or ([row["card"]] if row and row["card"] else [])
    if not files or i >= len(files) or not (CARDS / files[i]).exists():
        raise HTTPException(404)
    return FileResponse(CARDS / files[i], media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post("/api/news/{nid}/publish")
def publish_api(nid: str, body: dict = Body(...)):
    text = str(body.get("post") or "").strip()
    if not text:
        raise HTTPException(400, "Le post est vide.")
    when = None
    if body.get("when"):  # « 2026-11-14T18:30 » (heure locale du PC)
        from datetime import datetime
        when = datetime.fromisoformat(str(body["when"])).timestamp()
    fid = publish(nid, int(body.get("account_id") or 0), text, when)
    return {"ok": True, "id": fid, "scheduled": bool(when)}


def _sched_done():
    """Posts programmés dont l'heure est passée : Facebook les a mis en ligne."""
    db.x("UPDATE news SET status='published' WHERE status='scheduled' AND sched_at<=?", (time.time(),))


def _fb_account(account_id=None):
    s = settings()
    aid = account_id or s.get("account_id")
    acc = (db.q("SELECT * FROM accounts WHERE id=? AND platform='facebook'", (aid,), one=True) if aid else None) \
        or db.q("SELECT * FROM accounts WHERE platform='facebook' ORDER BY id LIMIT 1", one=True)
    if not acc:
        raise HTTPException(400, "Aucune Page Facebook connectée (Comptes → Connecter Facebook).")
    return acc, json.loads(acc["token"])["access_token"]


@router.get("/api/news/fbposts")
def fb_posts(account: int = 0):
    """Tous les posts de la Page : programmés (à venir) et publiés (les 50 derniers), y compris ceux faits hors ClipMaker."""
    import meta_api
    acc, tok = _fb_account(account)
    base = "id,message,created_time,scheduled_publish_time,full_picture,permalink_url,status_type"
    # compteurs : les commentaires demandent une autorisation en plus (pages_read_user_content) ; on essaie du plus
    # complet au plus simple pour que la liste s'affiche toujours
    tries = [base + ",reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares",
             base + ",reactions.summary(total_count).limit(0),shares", base + ",shares", base]
    out = {"page": acc["name"], "account_id": acc["id"], "scheduled": [], "published": []}
    for edge, key in (("scheduled_posts", "scheduled"), ("published_posts", "published")):
        r, last = None, None
        for f in (tries if key == "published" else [base]) + [base.replace(",status_type", "")]:
            try:
                r = meta_api._get(f"{acc['remote_id']}/{edge}", tok, fields=f, limit=50)
                break
            except Exception as e:
                last = e
        if r is None:
            raise HTTPException(400, "Facebook : " + str(last)[:200])
        for p in r.get("data", []):
            out[key].append({"id": p["id"], "message": p.get("message") or "", "picture": p.get("full_picture"),
                             "url": p.get("permalink_url"), "created": p.get("created_time"),
                             "scheduled": p.get("scheduled_publish_time"),
                             "video": "video" in str(p.get("status_type") or ""),
                             "likes": ((p.get("reactions") or {}).get("summary") or {}).get("total_count", 0),
                             "comments": ((p.get("comments") or {}).get("summary") or {}).get("total_count", 0),
                             "shares": (p.get("shares") or {}).get("count", 0),
                             "clipmaker": bool(db.q("SELECT 1 FROM news WHERE fb_id=?", (p["id"],), one=True))})
    out["scheduled"].sort(key=lambda p: p["scheduled"] or 0)
    return out


@router.delete("/api/news/fbposts/{post_id}")
def fb_delete(post_id: str, account: int = 0):
    """Supprime un post de la Page (programmé ou publié). Définitif chez Facebook."""
    import meta_api, urllib.error
    acc, tok = _fb_account(account)
    if not post_id.startswith(acc["remote_id"] + "_"):
        raise HTTPException(400, "Ce post n'appartient pas à ta Page.")
    req = urllib.request.Request(f"{meta_api.G}/{post_id}?access_token={tok}", method="DELETE")
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except urllib.error.HTTPError as e:
        raise HTTPException(400, "Facebook n'a pas pu supprimer : " + e.read().decode("utf-8", "ignore")[:200])
    # post fait par ClipMaker : programmé → redevient un brouillon ; publié → marqué supprimé
    row = db.q("SELECT id, status FROM news WHERE fb_id=?", (post_id,), one=True)
    if row:
        db.update("news", row["id"], status="draft" if row["status"] == "scheduled" else "deleted", fb_id=None, sched_at=None)
    return {"ok": True}


@router.post("/api/news/{nid}/unschedule")
def unschedule(nid: str):
    """Annule un post programmé (supprimé chez Facebook avant sa mise en ligne) : il redevient un brouillon."""
    import meta_api, urllib.error
    row = db.q("SELECT n.*, a.token, a.remote_id AS page FROM news n JOIN accounts a ON a.id=n.account_id WHERE n.id=?", (nid,), one=True)
    if not row or row["status"] != "scheduled":
        raise HTTPException(400, "Ce post n'est pas programmé.")
    tok = json.loads(row["token"])["access_token"]
    req = urllib.request.Request(f"{meta_api.G}/{row['fb_id']}?access_token={tok}", method="DELETE")
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except urllib.error.HTTPError as e:
        raise HTTPException(400, "Facebook n'a pas pu annuler : " + e.read().decode("utf-8", "ignore")[:200])
    db.update("news", nid, status="draft", fb_id=None, sched_at=None)
    return {"ok": True}


@router.post("/api/news/settings")
def save_settings(body: dict = Body(...)):
    try:
        s = json.loads(db.get_setting("news_settings") or "{}")
    except Exception:
        s = {}
    if body.get("line") in LINES and body["line"] != s.get("line"):
        s["line"] = body["line"]
        s.pop("keywords", None)  # nouvelle ligne : ses sujets par défaut
    elif "keywords" in body:
        s["keywords"] = [k.strip() for k in str(body["keywords"]).split(",") if k.strip()] or None
    for k in ("on", "account_id", "auto"):
        if k in body:
            s[k] = body[k]
    if body.get("auto"):
        db.set_setting("news_auto_fails", "0")
    db.set_setting("news_settings", db.dumps(s))
    return settings()


init()
