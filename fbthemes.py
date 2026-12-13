"""Pages Facebook à thème, en pilote automatique (demande du 19/11/2026 : « ce qui fait des vues sur Facebook »).

Pour chaque thème (une Page Facebook chacun) :
1. Veille : recherche YouTube des vidéos FR les plus vues de la semaine / du mois sur le thème (podcasts, interviews…).
2. Clips : chaque vidéo est découpée par ClipMaker avec une consigne pensée pour Facebook (public 25-55 ans,
   moment fort compréhensible seul, accroche dès la 1re seconde, question en fin de légende).
3. Programmation : 3 reels par jour aux heures de pointe de Facebook (12 h 30, 18 h 30, 21 h), 3 jours d'avance,
   programmés CHEZ FACEBOOK (ils sortent PC éteint). Crédit de la source dans chaque légende.
Le relevé des vues (meta_api.fb_sync) sert ensuite à favoriser les chaînes qui marchent (perf).
Setting fbthemes_off = "1" pour tout arrêter ; fbtheme_<clé>_off = "1" pour un seul thème."""
import json, re, threading, time
from datetime import datetime, timedelta

from fastapi import APIRouter

import db, notify

router = APIRouter()

THEMES = {
    "podcast": {
        "page": "Podcasts FR Extraits",
        # Facebook = public plus âgé (demande du 19/11) : stars connues des 40-70 ans (acteurs, présentateurs,
        # chanteurs de variété, humoristes, sportifs légendes), pas de rap ni d'influenceurs jeunes
        "queries": ["Chez Jordan interview", "Jordan De Luxe", "interview acteur français", "interview actrice française",
                    "interview présentateur télé", "interview chanteur variété française", "LEGEND interview acteur",
                    "Thierry Ardisson interview", "L'Hôtel du temps", "Sept à huit portrait", "Un dimanche à la campagne",
                    "Le Divan Fogiel", "Clique interview acteur", "Konbini Fast and Curious acteur", "interview humoriste",
                    "Michel Drucker interview", "Laurent Ruquier interview", "Jean-Pierre Foucault interview",
                    "Gérard Depardieu interview", "Christian Clavier interview", "Line Renaud interview",
                    "Patrick Bruel interview", "Kad Merad interview", "Jean Reno interview", "Arthur interview",
                    "Nagui interview", "Cyril Hanouna interview souvenirs", "interview souvenirs carrière télé",
                    # 25/11 : Lagaf' et sa mère (Un dimanche à la campagne) = 31 091 et 24 404 vues, x100 le reste
                    # → les émissions où les stars racontent leur enfance / leur famille
                    "Un dimanche à la campagne Lagaf", "Un dimanche à la campagne souvenirs", "50' Inside portrait",
                    "Thé ou café invité souvenirs", "Une ambition intime", "Sept à huit enfance", "star raconte son enfance",
                    "acteur raconte son père", "chanteur raconte sa mère", "Les Rencontres du Papotin",
                    "Faites entrer l'invité"],
        "older": ["acteur", "actrice", "présentateur", "présentatrice", "animateur", "animatrice", "chanteur", "chanteuse",
                  "humoriste", "carrière", "souvenirs", "drucker", "ardisson", "ruquier", "foucault", "nagui", "arthur",
                  "clavier", "reno", "renaud", "bruel", "merad", "depardieu", "lhermitte", "jugnot", "dubosc", "boon",
                  "hallyday", "sardou", "goldman", "aznavour", "delon", "belmondo", "deneuve", "adjani", "lemercier",
                  "elmaleh", "bigard", "chazal", "pernaut", "castaldi", "lagaf", "patrick sébastien", "dechavanne",
                  "sevran", "bouvard", "eddy mitchell", "dutronc", "cabrel", "souchon", "garou", "fabian", "zidane",
                  "platini", "cantona", "noah", "deschamps", "jordan de luxe", "chez jordan", "fogiel"],
        "exclude": ["politique", "élection", "assemblée", "sénat", "ministre", "lfi", "rn ", "bardella", "mélenchon",
                    "macron", "guerre", "attentat", "mort de", "décès", "suicide", "viol", "agression", "🔴", "en direct",
                    "live", "replay intégral", "music video", "clip officiel", "official video", "audio",
                    "actus du jour", "journal", "flash info", "pélicot", "pelicot", "procès", "affaire ", "violences",
                    "harcèlement", "inceste", "pédo", "meurtre", "tué", "maladie", "cancer",
                    "le pen", "zemmour", "retailleau", "gouvernement", "président", "grandes gueules", "cnews", "bfm",
                    "gaza", "israël", "ukraine", "immigration", "migrant", "réfugié", "clandestin", "afghan",
                    "terroris", "djihad", "prison", "drogue", "suic", "bipolaire", "dépression"],
        # chaînes FR connues (les titres traduits automatiquement par YouTube font passer des chaînes étrangères)
        "channels": ["legend", "konbini", "clique", "guillaume pley", "jordan de luxe", "chez jordan", "brut", "loopsider",
                     "c à vous", "quotidien", "legend media", "sept à huit", "tf1", "france 2", "france 3", "france 5",
                     "france télévisions", "rtl", "europe 1", "rmc", "c8", "ardisson", "paris match", "télé-loisirs",
                     "tele-loisirs", "purepeople", "allociné", "le divan", "thierry ardisson", "quelle époque",
                     "on n'est pas couché", "les grosses têtes", "vivement dimanche", "un dimanche à la campagne",
                     "ina", "ina talk shows", "ina madelen", "ina stars", "radio france", "france inter", "nostalgie",
                     "50' inside", "thé ou café", "le papotin", "tmc", "tf1 info"],
        "youth": ["rap", "rappeur", "freestyle", "planète rap", "fred musa", "booska", "squeezie", "inoxtag", "gotaga",
                  "streamer", "twitch", "tiktok", "fortnite", "gta", "minecraft", "youtubeur", "influenceu"],
        "only_channels": True,
        "dmin": 300, "dmax": 4 * 3600,
        "tags": ["#interview", "#celebrite", "#souvenirs", "#reels", "#france"],
        "questions": ["Et vous, vous en pensez quoi ? 👇", "Vous vous en souvenez ? 👇", "Vous l'aimez bien ? 👇",
                      "Vous connaissiez cette histoire ? 👇", "Il a raison selon vous ? 👇", "Ça vous rappelle quelque chose ? 👇"],
        "angle": """Consigne éditoriale : les clips seront publiés en reels sur une Page Facebook d'interviews de célébrités
françaises (acteurs, présentateurs télé, chanteurs, humoristes, sportifs), regardée surtout par des 40-70 ans, souvent
sans le son.
- PRIORITÉ (stats du 23/11) : une HISTOIRE VRAIE racontée par la star, avec de l'émotion (retrouvailles, enfance, peur,
  moment qui a changé sa vie, souvenir avec une autre star). C'est ce qui garde les gens jusqu'au bout. Les « faits
  choc » (alimentation, chiffres, conseils) et les aveux sans histoire font partir les gens avant 10 secondes : évite-les.
- RECORD de la Page (25/11) : Vincent Lagaf' qui raconte son abandon et ses retrouvailles avec sa mère = 31 000 et
  24 000 vues, 100 fois plus que le reste. Cherche d'abord ce genre de passage : la FAMILLE (un parent absent, un père
  dur, une mère retrouvée, un enfant, un deuil ancien raconté avec pudeur), l'ENFANCE difficile, le jour où tout a
  basculé. Si l'histoire est longue, fais-en 2 clips qui se suivent (le 2e reprend là où le 1er s'arrête).
- Le moment doit se comprendre SEUL. Mentionne qui parle.
- Le clip DOIT commencer sur une phrase forte, au cœur de l'histoire (ex. « Je pleure. Je trouve son numéro… »),
  jamais sur une question de l'animateur, un « alors », un « bon » ou une mise en contexte : la moitié du public part
  entre 3 et 5 secondes.
- Coupe sur une phrase complète, de 25 à 55 secondes, sans le générique ni les sponsors.
- "title" : une accroche courte et claire (50 caractères max, 1 emoji), avec le NOM de la star et l'ÉVÉNEMENT vécu
  (ex. « Vincent Lagaf' : le jour où il retrouve sa mère 🥹 », « Thierry Lhermitte : son récit du tsunami 🌊 »).
  N'utilise PAS « secret », « avoue », « confession choc » si la révélation n'arrive pas dans les 10 premières secondes.
  Français correct, ton chaleureux, pas d'argot de jeune, pas de majuscules partout, ne pas tout dévoiler.
- "description" : 1 à 2 phrases qui donnent le contexte (qui parle, de quoi), en français simple.
- Une citation entre guillemets doit être COPIÉE MOT POUR MOT de la transcription. N'invente aucun fait.
- Pas de moquerie sur l'apparence, l'origine, la religion ou la vie privée ; rien de politique.
- "hashtags" : 3 à 4 sur le sujet du moment (ex. #argent #couple #sport).""",
    },
    # 23/11 : l'ancienne page « GTA 6 FR » (reels politiques = 0 vue, Facebook ne les montre pas) prend le contenu qui
    # fait le plus de vues sur tous nos comptes : histoires vraies, voyages et immersions de grands youtubeurs FR
    # (août : « IL MANGE A LA FRONTIERE ENTRE HAITI… » 58k, « LENA SITUATIONS PROFITE… » 68k, « CE DICTATEUR… » top Insta)
    # 24/11 : la page (ex-« GTA 6 FR », 1377724448764952) devient une page HUMOUR, le genre de Reels le plus partagé
    # sur Facebook en France (25-55 ans) ; chez nous, le meilleur maintien d'audience FB = un extrait des Grosses Têtes.
    # Le thème « histoires » (voyages, 23/11) n'a duré qu'un jour : ses vidéos sont passées au couloir viral TikTok.
    "humour": {
        "page_id": "1377724448764952",
        "page": "Fou Rire FR",  # « C'est tellement vrai » refusé par Facebook (24/11)
        # 24/11 soir : vidéos IA arrêtées (diaporamas, 0 intérêt) → 3 clips humour par jour, 3 h 15 d'écart
        "slots": [(12, 30), (15, 45), (19, 0)],
        "queries": ["sketch couple humour", "sketch parents enfants humour", "humoriste mère française",
                    "stand up vie de couple", "sketch famille humour français", "Jamel Comedy Club", "Montreux Comedy",
                    "Marrakech du rire", "Les Grosses Têtes fou rire",
                    "fou rire télé", "fou rire en direct", "stand up français", "spectacle humoriste français",
                    "Le Point Virgule", "Paul Mirabel", "Jérémy Ferrari", "Ahmed Sylla", "Inès Reg", "Kev Adams sketch",
                    "Gad Elmaleh spectacle", "Florence Foresti spectacle", "Alban Ivanov", "Djamil le Shlag",
                    "Roman Frayssinet", "Panayotis Pascot", "Fary spectacle", "Haroun spectacle", "Thomas Ngijol",
                    "Les Inconnus sketch", "Burger Quiz", "Arnaud Ducret", "Malik Bentalha", "Booder spectacle",
                    "Laurent Gerra imitation", "Elie Semoun sketch", "Anne Roumanoff", "Les Kaïra"],
        "older": ["fou rire", "sketch", "spectacle", "stand up", "stand-up", "humoriste", "comedy", "imitation", "blague",
                  "grosses têtes", "burger quiz", "inconnus", "best of", "drôle", "mort de rire", "public"],
        "exclude": ["politique", "élection", "assemblée", "ministre", "lfi", "rn ", "macron", "le pen", "zemmour",
                    "bardella", "mélenchon", "gouvernement", "président", "guerre", "attentat", "terroris", "décès",
                    "suic", "viol", "agression", "meurtre", "pédo", "inceste", "drogue", "prison", "migrant", "réfugié",
                    "clandestin", "immigration", "gaza", "israël", "ukraine", "religion", "islam", "🔴", "en direct sur",
                    "live", "#shorts", "music video", "clip officiel", "official video", "podcast", "interview",
                    "bande annonce", "trailer", "maladie", "cancer", "deuil", "meurice", "guillaume meurice"],
        "channels": ["jamel comedy club", "montreux comedy", "marrakech du rire", "les grosses têtes", "rtl",
                     "le point virgule", "burger quiz", "canal+", "comédie+", "comedie+", "tf1", "france 2", "c8", "w9",
                     "m6", "ina", "ina humour", "paul mirabel", "jérémy ferrari", "jeremy ferrari", "ahmed sylla",
                     "inès reg", "ines reg", "kev adams", "gad elmaleh", "florence foresti", "alban ivanov",
                     "djamil le shlag", "roman frayssinet", "panayotis pascot", "fary", "haroun", "thomas ngijol",
                     "les inconnus", "arnaud ducret", "malik bentalha", "booder", "laurent gerra", "elie semoun",
                     "anne roumanoff", "les kaïra", "le parisien comedy", "comedy club", "fou rire"],
        "youth": [],
        "only_channels": True,
        "min_score": 7,  # 24/11 : seulement les vraies bonnes vannes (gros rire), les passages moyens ne sortent pas
        "dmin": 180, "dmax": 3 * 3600,
        "tags": ["#humour", "#mdr", "#fourire", "#reels", "#drole"],
        "questions": ["Tag quelqu'un qui fait exactement ça 😂👇", "Vous étiez mort de rire aussi ? 😂👇",
                      "C'est tellement vrai 😂 Vous validez ? 👇", "Qui a ri ? 😂👇", "Vous la connaissiez celle-là ? 👇"],
        "angle": """Consigne éditoriale : les clips seront publiés en reels sur la Page Facebook « C'est tellement vrai »
(humour du quotidien que tout le monde a vécu), regardée par des 25-55 ans, souvent sans le son au début.
- PRIORITÉ ABSOLUE : les passages « c'est tellement vrai » qui donnent envie de taguer quelqu'un : la vie de couple,
  les parents, les enfants, la belle-famille, le boulot, les courses, les vacances, les voisins, les mamans françaises.
- Le passage doit faire rire ET se comprendre SEUL : une vanne complète (situation + chute), un sketch court,
  une observation du quotidien. La CHUTE doit être dans le clip. Pas de vanne qui demande le contexte du spectacle.
- Ne garde QUE les meilleures vannes : celles où la salle éclate vraiment de rire (rires forts, applaudissements
  en plein milieu, [rires] dans la transcription juste après la chute). Un passage qui fait juste sourire ne vaut rien.
  Classe les passages du plus drôle au moins drôle et note honnêtement : 9-10 = fou rire général, 7-8 = gros rire,
  6 ou moins = à ne pas publier. Mieux vaut moins de clips que des clips moyens.
- Le clip DOIT commencer directement dans la situation (la phrase qui installe la blague), jamais sur un « bonsoir »,
  des applaudissements ou un passage d'explication : la moitié du public part entre 3 et 5 secondes.
- Privilégie l'humour qui se partage (« c'est tellement vrai », couple, parents, enfants, boulot, vie quotidienne).
- Coupe juste après le rire du public, de 25 à 55 secondes, sans générique ni sponsors.
- "title" : le NOM de l'humoriste quand on le connaît + la situation drôle, 50 caractères max, 1 emoji 😂 ou 🤣
  (ex. « Paul Mirabel et sa première fois en boîte 😂 », « Quand ta mère découvre WhatsApp 🤣 »). Ne raconte pas la chute.
- "description" : 1 phrase qui donne le contexte, ton complice.
- Une citation entre guillemets doit être COPIÉE MOT POUR MOT de la transcription.
- Rien de politique, pas d'humour sur l'origine, la religion ou le handicap, rien de vulgaire ou sexuel.
- "hashtags" : 3 à 4 (l'humoriste + le sujet, ex. #paulmirabel #couple).""",
    },
}
# 3 par jour : le créneau de 8 h 30 (ajouté le 21/11) a fait 1-2 vues à chaque fois, retiré le 23/11
# 24/11 : 17 h 30 au lieu de 18 h 30, pour 3 h 30 d'écart avec 21 h (posts bien espacés)
SLOTS = [(12, 30), (17, 30), (21, 0)]
DAYS_AHEAD = 3
PER_VIDEO = 3
MAX_PER_PASS = 4
_busy = {"on": False, "msg": ""}
_last = {}


def enabled(key):
    return db.get_setting("fbthemes_off", "0") != "1" and db.get_setting(f"fbtheme_{key}_off", "0") != "1"


def account(key):
    th = THEMES[key]
    if th.get("page_id"):  # par identifiant : la Page peut être renommée
        return db.q("SELECT * FROM accounts WHERE platform='facebook' AND remote_id=?", (th["page_id"],), one=True)
    return db.q("SELECT * FROM accounts WHERE platform='facebook' AND name=?", (th["page"],), one=True)


# ---------------- 1. veille ----------------
def _fr(title):
    t = f" {title.lower()} "
    return any(w in t for w in (" le ", " la ", " les ", " des ", " je ", " il ", " elle ", " c'est ", " pour ", " avec ",
                                " mon ", " ma ", " sur ", " qui ", " pas ", " à ", " é", "è", "ç"))


def search(q, limit=20, period="CAMSBAgDEAE"):  # cette semaine, par vues (CAMSBAgEEAE = ce mois)
    import yt_dlp
    url = f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}&sp={period}"
    opts = {"quiet": True, "extract_flat": True, "skip_download": True, "playlistend": limit,
            "http_headers": {"Accept-Language": "fr-FR,fr;q=0.9"}, "extractor_args": {"youtube": {"lang": ["fr"]}}}
    with yt_dlp.YoutubeDL(opts) as y:
        return y.extract_info(url, download=False).get("entries") or []


def _imported():
    return {(s["url"] or "").split("v=")[-1].split("&")[0] for s in db.q("SELECT url FROM sources WHERE url IS NOT NULL")}


def _perf(key):
    """Vues moyennes par chaîne sur la Page (relevé Facebook) : on reprend les chaînes qui marchent."""
    acc = account(key)
    if not acc:
        return {}
    out = {}
    for r in db.q("""SELECT s.opts, MAX(st.views) v FROM publications p JOIN clips c ON c.id=p.clip_id
                     JOIN sources s ON s.id=c.source_id LEFT JOIN stats st ON st.publication_id=p.id
                     WHERE p.account_id=? AND p.status='published' GROUP BY p.id""", (acc["id"],)):
        ch = json.loads(r["opts"] or "{}").get("channel")
        if ch and r["v"] is not None:
            out.setdefault(ch, []).append(r["v"])
    return {ch: sum(v) / len(v) for ch, v in out.items()}


def _orig_fr(v):
    """YouTube traduit les titres (en-têtes FR) : on vérifie la langue de la piste audio d'origine (sous-titres
    auto « -orig »), comme viral.py. Une vidéo anglaise au titre traduit est écartée."""
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as y:
            i = y.extract_info(f"https://www.youtube.com/watch?v={v['id']}", download=False, process=False)
    except Exception as e:
        print("fbthemes vérif langue:", v["id"], str(e)[:80])
        return False
    orig = [k for k in (i.get("automatic_captions") or {}) if k.endswith("-orig")]
    ok = "fr-orig" in orig and len(orig) <= 2
    if not ok:
        print("fbthemes écarté (pas FR) :", v["channel"], "|", v["title"][:60], "|", orig[:3])
    return ok


def discover(key, n):
    th, seen, found = THEMES[key], _imported(), {}
    perf = _perf(key)
    avg = (sum(perf.values()) / len(perf)) if perf else 0
    for q in th["queries"]:
        _busy["msg"] = f"{th['page']} : recherche « {q} »"
        for period in ("CAMSBAgDEAE", "CAMSBAgEEAE"):
            try:
                entries = search(q, period=period)
            except Exception as e:
                print("fbthemes recherche:", q, e)
                continue
            for e in entries:
                vid, title, d = e.get("id"), e.get("title") or "", e.get("duration") or 0
                ch = (e.get("channel") or e.get("uploader") or "").strip()
                if not vid or vid in seen or not th["dmin"] <= d <= th["dmax"] or not _fr(title):
                    continue
                if any(w in f" {title.lower()} {ch.lower()} " for w in th["exclude"]):
                    continue
                # mot entier : « ina » ne doit pas reconnaître « New Era FINAnce Podcast » (bug du 23/11)
                known = any(re.search(rf"(?<!\w){re.escape(c)}(?!\w)", ch.lower()) for c in th.get("channels", []))
                if th.get("only_channels") and not known:
                    continue
                low = f" {title.lower()} {ch.lower()} "
                if any(w in low for w in th.get("youth", [])):
                    continue  # public Facebook plus âgé : pas de rap ni d'influenceurs jeunes
                older = any(w in low for w in th.get("older", []))
                score = (e.get("view_count") or 0) * (2 if period == "CAMSBAgDEAE" else 1) * (4 if older else 1)
                if avg and ch in perf:
                    score *= max(0.5, min(3, perf[ch] / avg))
                if vid not in found or found[vid]["score"] < score:
                    found[vid] = {"id": vid, "title": title, "channel": ch, "score": score, "duration": d}
    picked, per_ch = [], {}
    for v in sorted(found.values(), key=lambda v: -v["score"]):
        if per_ch.get(v["channel"], 0) < 2 and _orig_fr(v):  # varier les chaînes ; audio d'origine en français
            picked.append(v)
            per_ch[v["channel"]] = per_ch.get(v["channel"], 0) + 1
        if len(picked) >= n:
            break
    return picked


def import_video(key, v):
    import app
    th, acc = THEMES[key], account(key)
    sid = app._new_source(v["title"][:120] + ".mp4",
                          {"n": PER_VIDEO, "dmin": 25, "dmax": 58, "mode": "fit", "account_id": acc["id"] if acc else None,
                           "angle": th["angle"], "tags": " ".join(th["tags"]), "questions": th["questions"],
                           "auto_tiktok": "0"},
                          url=f"https://www.youtube.com/watch?v={v['id']}")
    o = json.loads(db.q("SELECT opts FROM sources WHERE id=?", (sid,), one=True)["opts"])
    o.update(fbtheme=key, channel=v["channel"])
    db.x("UPDATE sources SET opts=? WHERE id=?", (db.dumps(o), sid))
    return sid


# ---------------- 2. programmation ----------------
def _sources(key):
    out = []
    for s in db.q("SELECT id, status, opts FROM sources ORDER BY created_at"):
        try:
            if json.loads(s["opts"] or "{}").get("fbtheme") == key:
                out.append(s)
        except Exception:
            pass
    return out


def free_slots(acc_id, key=None):
    import reels
    now, taken = time.time(), reels._taken(acc_id)
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for k in range(DAYS_AHEAD + 1):
        for h, m in (THEMES[key].get("slots") if key else None) or SLOTS:  # créneaux propres au thème s'il en a
            ts = (base + timedelta(days=k)).replace(hour=h, minute=m).timestamp()
            if now + 20 * 60 <= ts <= now + DAYS_AHEAD * 86400 and not any(abs(ts - t) < reels.FB_GAP for t in taken):
                out.append(ts)
    return out


def ready_clips(key):
    import autopost
    used, by_src = autopost._used(), []
    for s in _sources(key):
        if s["status"] != "done":
            continue
        cl = [c for c in db.q("SELECT * FROM clips WHERE source_id=? AND file IS NOT NULL ORDER BY COALESCE(score,0) DESC", (s["id"],))
              if c["id"] not in used and not c.get("rendering")
              and (c.get("score") or 0) >= max(THEMES[key].get("min_score", 1), autopost.min_score())]
        if cl:
            by_src.append(cl)
    by_src.sort(key=lambda cl: -(cl[0]["score"] or 0))
    out = []
    while any(by_src):  # une vidéo différente à chaque reel
        for cl in by_src:
            if cl:
                out.append(cl.pop(0))
    return out


def plan(key):
    import app, reels
    acc = account(key)
    if not acc:
        return 0
    slots, n = free_slots(acc["id"], key), 0
    clips = [c for c in ready_clips(key) if reels._quotes_ok(c)]
    for ts, c in list(zip(slots, clips))[:MAX_PER_PASS]:
        try:
            app.publish_clip(c["id"], {"account_id": acc["id"], "privacy": "public",
                                       "when": datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M")})
            n += 1
            time.sleep(60)  # Facebook limite les envois rapprochés
        except Exception as e:
            print("fbthemes reel:", c["id"], getattr(e, "detail", e))
    if n:
        notify.send("published", f"{THEMES[key]['page']} : {n} reel{'s' if n > 1 else ''} programmé{'s' if n > 1 else ''}",
                    "3 par jour (12 h 30, 17 h 30, 21 h), ils sortent tout seuls.", "#/publications", "film")
    return n


def run(key, force=False):
    th, acc = THEMES[key], account(key)
    if not acc:
        return
    need = len(free_slots(acc["id"], key)) - len(ready_clips(key))
    pending = sum(1 for s in _sources(key) if s["status"] in ("queued", "running", "paused"))
    need -= pending * PER_VIDEO
    lk = f"disc_{key}"
    if need > 0 and (force or time.time() - _last.get(lk, 0) > 6 * 3600):
        _last[lk] = time.time()
        vids = discover(key, -(-need // PER_VIDEO))
        for v in vids:
            try:
                import_video(key, v)
            except Exception as e:
                print("fbthemes import:", e)
        if vids:
            notify.send("trend", f"{th['page']} : {len(vids)} vidéo{'s' if len(vids) > 1 else ''} en préparation",
                        " · ".join(v["title"][:40] for v in vids[:3]), "#/publications", "film")
    _busy["msg"] = f"{th['page']} : programmation"
    plan(key)


def _run_all(force=False):
    if _busy["on"]:
        return
    _busy.update(on=True)
    try:
        for key in THEMES:
            if enabled(key):
                try:
                    run(key, force)
                except Exception as e:
                    print("fbthemes:", key, e)
    finally:
        _busy.update(on=False, msg="")


def tick():
    """Toutes les 30 min : garde 3 jours de reels programmés sur chaque Page à thème."""
    if not _busy["on"] and time.time() - _last.get("tick", 0) > 1800:
        _last["tick"] = time.time()
        threading.Thread(target=_run_all, daemon=True).start()


@router.get("/api/fbthemes")
def fbthemes_state():
    out = {}
    for key, th in THEMES.items():
        acc = account(key)
        out[key] = {"page": th["page"], "on": enabled(key), "account": bool(acc),
                    "videos": [{"id": s["id"], "status": s["status"]} for s in _sources(key)][-10:],
                    "ready": len(ready_clips(key)), "free_slots": len(free_slots(acc["id"], key)) if acc else 0}
    return {"busy": _busy, "themes": out}


@router.post("/api/fbthemes/run")
def fbthemes_run():
    _last["tick"] = time.time()
    threading.Thread(target=_run_all, kwargs={"force": True}, daemon=True).start()
    return {"ok": True}

