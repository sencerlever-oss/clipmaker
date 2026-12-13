"""Pilote automatique des clips TikTok / YouTube / Instagram (contenus de youtubeurs et streamers français).

Chaque jour des 7 prochains jours doit avoir sa vidéo rattachée au « script du jour » (autopost.py) : si un jour
n'en a pas (tu n'en as pas mis toi-même), ClipMaker en trouve une et la prépare à l'avance :
- sources : UNIQUEMENT les créateurs cochés « Clipping autorisé » ou « Ma chaîne / client » (page Tendances / ici),
  leurs vidéos YouTube récentes et, si leur pseudo Twitch est renseigné, leurs replays / temps forts Twitch ;
- jamais de politique (titres filtrés + consigne à Gemini) ;
- choix : la vidéo qui prend le plus de vues par jour depuis sa sortie, pas encore utilisée, d'un créateur
  différent de la veille si possible ;
- clips : consigne « langage de jeunes », moments drôles / forts / tendus, compréhensibles seuls.
Le jour J à 8 h, le script du jour programme ses 3 meilleurs clips sur les comptes cochés (par défaut cutclipper
TikTok + YouTube + Instagram)."""
import json, threading, time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, HTTPException

import db, notify

router = APIRouter()
DAYS_AHEAD = 3  # jamais plus de 3 jours d'avance (clips frais, demande du 23/11 ; avant : 7)
ANGLE = """Consigne éditoriale pour cette vidéo : les clips seront publiés sur des comptes TikTok / Shorts / Reels
qui suivent l'actu des youtubeurs et streamers français, pour un public jeune (15-25 ans).
- Choisis les moments drôles, gênants, tendus, impressionnants ou les révélations (projets, events, embrouilles,
  réactions) qui se comprennent seuls, avec une accroche dès la 1re seconde.
- "title" et "description" en langage de jeunes, naturel et pas forcé (ex. « Il a vraiment fait ça 💀 »,
  « Squeezie en PLS face à… », « Le moment où tout part en vrille »), 1 ou 2 emojis maximum.
- AUCUNE politique : si un passage parle de politique, d'élections ou de partis, ne le choisis pas.
- Pas d'insulte envers quelqu'un, pas de moquerie sur le physique ; une citation entre guillemets doit être
  copiée mot pour mot de la transcription.
- "hashtags" : 3 à 5, ex. #squeezie #twitch #youtubefr #clip."""
POLITICS = ("politique", "élection", "président", "macron", "lfi", "rn ", "bardella", "mélenchon", "le pen", "gouvernement",
            "assemblée", "manif", "zemmour", "retraites", "député", "ministre", "gaza", "israël", "palestine", "guerre")
SKIP_CREATORS = ("hugodecrypte", "décrypte", "actus du jour")
YDL = {"quiet": True, "extract_flat": True, "skip_download": True, "http_headers": {"Accept-Language": "fr-FR,fr;q=0.9"},
       "extractor_args": {"youtube": {"lang": ["fr"]}}}
_busy = {"on": False, "msg": ""}
_last = {"run": 0.0, "idle": 0.0}


def enabled():
    return db.get_setting("autoclips_on", "0") == "1"  # version du pote : éteint, le clipping auto suit l'onglet « Thème / IA » (viral.py)


WEEK_DAY = 0  # lundi : seul jour où ClipMaker cherche et prépare de nouvelles vidéos (au démarrage du PC)


def prep_day():
    """Jour de préparation de la semaine (lundi). Les autres jours, ClipMaker ne fait que programmer / publier
    ce qui est déjà prêt (file TikTok, YouTube, Instagram, reels déjà découpés, nouveaux essais)."""
    try:
        wd = int(db.get_setting("week_day", str(WEEK_DAY)))
    except Exception:
        wd = WEEK_DAY
    return date.today().weekday() == wd


def twitch_map():
    try:
        return json.loads(db.get_setting("autoclips_twitch") or "{}")
    except Exception:
        return {}


def get_links():
    try:
        return json.loads(db.get_setting("autoclips_links") or "[]")
    except Exception:
        return []


def creators():
    """Créateurs suivis (hors chaînes Creative Commons trouvées au hasard), avec leur statut et leur pseudo Twitch."""
    tw = twitch_map()
    return [{"id": r["id"], "handle": r["handle"], "name": r["name"], "rights": r["rights"], "twitch": tw.get(r["id"], "")}
            for r in db.q("SELECT * FROM trend_channels WHERE rights<>'cc' ORDER BY name")]


def _yt_url(handle_or_id):
    h = handle_or_id or ""
    return f"https://www.youtube.com/{h}/videos" if h.startswith("@") else f"https://www.youtube.com/channel/{h}/videos"


def _list(url, limit):
    import yt_dlp
    with yt_dlp.YoutubeDL(dict(YDL, playlistend=limit)) as y:
        return y.extract_info(url, download=False)


def _used_urls():
    return {(s["url"] or "").rstrip("/") for s in db.q("SELECT url FROM sources WHERE url IS NOT NULL")}


def candidates():
    """Vidéos possibles des créateurs autorisés : YouTube (15 dernières) + Twitch (temps forts / replays récents)."""
    used, out = _used_urls(), []
    now = time.time()
    allow_all = db.get_setting("autoclips_all", "1") == "1"  # choix de l'utilisateur : tous ses créateurs suivis, source créditée
    for c in creators():
        if not allow_all and c["rights"] not in ("authorized", "own"):
            continue
        if any(w in (c["name"] + c["handle"]).lower() for w in SKIP_CREATORS):
            continue  # chaînes d'actu / politiques
        _busy["msg"] = f"Vidéos de {c['name']}…"
        try:
            try:
                r = _list(_yt_url(c["handle"] or c["id"]), 6)  # les 6 dernières vidéos (les plus récentes d'abord)
            except Exception:
                r = _list(_yt_url(c["id"]), 6)  # pseudo @ introuvable : identifiant de la chaîne
            for e in r.get("entries") or []:
                url = f"https://www.youtube.com/watch?v={e.get('id')}"
                d, t = e.get("duration") or 0, (e.get("title") or "")
                if url in used or not 180 <= d <= 3 * 3600 or any(w in t.lower() for w in POLITICS) or "#shorts" in t.lower():
                    continue
                out.append({"url": url, "title": t, "creator": c["name"], "views": e.get("view_count") or 0,
                            "duration": d, "kind": "YouTube", "ts": e.get("timestamp") or e.get("release_timestamp")})
        except Exception as e:
            print("clips auto YouTube", c["name"], e)
        if c["twitch"]:
            for flt in ("highlights", "archives"):
                try:
                    r = _list(f"https://www.twitch.tv/{c['twitch']}/videos?filter={flt}&sort=time", 6)
                    for e in r.get("entries") or []:
                        url, d, t = (e.get("url") or "").rstrip("/"), e.get("duration") or 0, e.get("title") or ""
                        if not url or url in used or not 300 <= d <= 3 * 3600 or any(w in t.lower() for w in POLITICS):
                            continue
                        out.append({"url": url, "title": t, "creator": c["name"], "views": e.get("view_count") or 0,
                                    "duration": d, "kind": "Twitch", "ts": e.get("timestamp")})
                except Exception as e:
                    print("clips auto Twitch", c["twitch"], e)
    _dates(sorted(out, key=lambda v: -v["views"])[:30])
    for v in out:  # vues par jour depuis la sortie ; vidéo de plus de 30 jours écartée (pas une actu)
        age = max((now - v["ts"]) / 86400, 0.5) if v.get("ts") else None
        v["rank"] = (v["views"] / age if age <= 30 else 0) if age else v["views"] / 60
    return sorted([v for v in out if v["rank"] > 0], key=lambda v: -v["rank"])


def _dates(vids):
    """Date de sortie exacte (la liste des chaînes ne la donne pas) pour les vidéos les plus vues."""
    import yt_dlp
    for v in vids:
        if v.get("ts"):
            continue
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as y:
                i = y.extract_info(v["url"], download=False, process=False)
            v["ts"] = i.get("timestamp") or i.get("release_timestamp")
            if not v["ts"] and i.get("upload_date"):
                v["ts"] = datetime.strptime(i["upload_date"], "%Y%m%d").timestamp()
            v["views"] = i.get("view_count") or v["views"]
        except Exception as e:
            print("date vidéo:", v["url"], str(e)[:80])


# ---------------- Twitch : best-of de la semaine d'un streamer ----------------
# Les replays font 3 à 8 h (plusieurs Go, des heures de transcription) : on prend plutôt les clips Twitch les plus
# vus de la semaine (les moments des replays que les viewers ont eux-mêmes découpés), 3 par streamer, assemblés en
# une vidéo dont chaque moment devient un clip.
TWITCH_STREAMERS = ["squeezie", "inoxtag", "gotaga", "zerator", "domingo", "ponce", "michou", "amixem", "joyca",
                    "mastu", "locklear", "antoinedaniel", "etoiles", "mistermv", "jltomy", "kamet0", "rebeudeter",
                    "aminematue", "billy", "anyme023", "lebouseuh", "maghla", "baghera", "sardoche", "kotei",
                    "theodort", "djilsi", "valouzz", "chowh1", "byilhann", "tiboinshape"]


def twitch_streamers():
    """Streamers suivis : la liste de base + tes créateurs (même pseudo que sur YouTube) + ceux que tu as ajoutés."""
    names = list(TWITCH_STREAMERS) + list(twitch_map().values())
    for c in creators():
        h = (c["handle"] or "").lstrip("@").lower()
        if h and not h.startswith("uc"):
            names.append(h)
    out = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out


def twitch_candidates():
    """Pour chaque streamer : ses 3 clips les plus vus des 7 derniers jours (pas déjà repris), classés par vues."""
    import yt_dlp
    used = {u.split("?")[0] for u in json.loads(db.get_setting("autoclips_twitch_used") or "[]")}
    out = []
    for n in twitch_streamers():
        if any(w in n for w in SKIP_CREATORS):
            continue
        _busy["msg"] = f"Twitch : {n}…"
        try:
            with yt_dlp.YoutubeDL(dict(YDL, playlistend=12)) as y:
                r = y.extract_info(f"https://www.twitch.tv/{n}/clips?filter=clips&range=7d", download=False)
        except Exception:
            continue
        clips = [e for e in r.get("entries") or [] if e.get("url") and e["url"].split("?")[0] not in used
                 and 8 <= (e.get("duration") or 0) <= 60 and not any(w in (e.get("title") or "").lower() for w in POLITICS)]
        clips = sorted(clips, key=lambda e: -(e.get("view_count") or 0))[:3]
        if len(clips) >= 2:
            out.append({"kind": "Twitch", "streamer": n, "creator": r.get("uploader") or r.get("channel") or n,
                        "clips": clips, "views": sum(e.get("view_count") or 0 for e in clips),
                        "title": f"Best-of Twitch de {r.get('uploader') or n} (semaine du {date.today():%d/%m})"})
    return sorted(out, key=lambda v: -v["views"])


# ---------------- Thème du moment (GTA 6) ----------------
# Pendant le thème, chaque jour a une vidéo sur le thème : vidéos YouTube FR qui en parlent (réactions, découvertes,
# gameplay) et, 2 jours par semaine, une compilation des meilleurs moments Twitch FR (Michou, Domingo, Gotaga,
# gros streamers). Après la date de fin : un jour sur deux le thème, un jour sur deux les vidéos tendance habituelles.
GTA_THEME = {"name": "GTA 6", "start": "2026-11-17", "until": "2026-12-22", "after": "alternate", "launch": "2026-11-18T00:00",
             # rien n'est préparé avant les premières vraies images de gameplay (mer. 18/11 vers 12 h, streamers en
             # Nouvelle-Zélande) ; ensuite seules les vidéos / clips Twitch publiés après cette heure sont pris
             "gameplay_from": "2026-11-18T12:00",
             "per_day": 2,  # 2 clips GTA par jour + 2 clips hors GTA (viral.py), demande du 23/11
             "twitch_per_week": 3,
             "words": ["gta 6", "gta vi", "gta6", "gtavi", "grand theft auto vi", "grand theft auto 6"],
             # demande du 23/11 : du gameplay et des moments drôles, JAMAIS de vidéos explicatives (astuces, guides…)
             "queries": ["GTA 6 gameplay", "GTA 6 gameplay fr", "GTA 6 moments drôles", "GTA 6 fails", "GTA 6 délire",
                         "GTA 6 best of", "GTA 6 réaction", "GTA 6 live", "GTA 6 braquage", "GTA 6 poursuite police",
                         "je joue à GTA 6", "GTA 6 fr"],
             # FR UNIQUEMENT pendant les 5 semaines (demande du 18/11 : plus de clips de streamers étrangers)
             "fr_only": True,
             "queries_world": ["GTA 6 gameplay", "GTA 6 first look", "GTA 6 review", "GTA 6 early access",
                               "GTA 6 New Zealand", "GTA 6 first hour", "GTA 6 funny moments", "GTA 6 best moments"],
             "big_world": ["xqc", "kaicenat", "ishowspeed", "summit1g", "shroud", "jynxzi", "zackrawrr", "caseoh_",
                           "tfue", "timthetatman", "nickmercs", "sketch", "ibai", "elded", "auronplay", "rubius", "papaplatte"],
             "game": "Grand Theft Auto VI",
             "prefer": ["michou", "domingo", "gotaga"],
             # créateurs prioritaires (demande du 18/11) : chaque nouvelle vidéo sur le jeu est découpée au maximum
             # (12 clips) et passe avant tout : tous les créneaux libres du jour, le reste sur le prochain jour libre
             # désactivé le 23/11 : les clips « prioritaires » s'ajoutaient en plus du planning à 1 h d'écart (risque de
             # shadow ban). Les vidéos de LaSalle restent candidates comme les autres (et favorisées : créateur suivi).
             "priority": [],
             # semaine de sortie : 6 clips par jour, préparés la veille au plus tôt (contenu frais), et clips « flash »
             "rush_until": "2026-11-20", "rush_per_day": 6, "rush_ahead": 1,
             "flash": {"max_per_day": 3, "min_views": 5000, "max_age_h": 6},
             "dmax": 40,  # clips de 20 à 40 s (meilleur taux de visionnage complet)
             "tags": "#gta6 #gta6gameplay #gtavi #fyp",
             "questions": ["T'aurais fait pareil frérot ? 😂👇", "Dinguerie ou pas ? 👇", "Note sur 10, sois honnête 👇",
                           "Team Jason ou team Lucia ? 👇", "Tu l'as déjà ou t'attends ? 👇", "Qui fait mieux que ça ? 👇",
                           "C'est chaud ou c'est moi ? 😭👇", "Vice City > Los Santos, d'accord ou pas ? 👇"]}


def gameplay_ts():
    """Heure (timestamp) à partir de laquelle on prend le contenu du thème (0 = pas de seuil)."""
    g = (theme() or {}).get("gameplay_from")
    return datetime.fromisoformat(g).timestamp() if g else 0


def rush(day_iso=None):
    """Semaine de sortie (jusqu'à rush_until) : plus de clips par jour, contenu frais."""
    t = theme() or {}
    return bool(t.get("rush_until")) and (day_iso or date.today().isoformat()) <= t["rush_until"]


def per_day_for(day_iso):
    t = theme() or {}
    return int((t.get("rush_per_day") if rush(day_iso) else None) or t.get("per_day") or 3)


def _tag(name):
    import re
    s = re.sub(r"[^\w]", "", (name or "").lower())
    return f"#{s}" if 2 <= len(s) <= 30 else ""


def theme_opts(creator_tags=None):
    """Réglages ajoutés aux vidéos du thème : hashtags imposés + question en fin de légende (pipeline)."""
    t = theme() or GTA_THEME
    o = {"tags": t.get("tags") or "", "questions": t.get("questions") or []}
    if creator_tags:
        o["clip_tags"] = creator_tags
    return o


# ---------------- Ce qui marche sur TikTok (vues lues dans TikTok Studio par l'extension) ----------------
def perf_factor(name):
    """Coefficient 0,6 à 1,8 selon les vues TikTok des clips de ce créateur / streamer (1 si pas assez de recul)."""
    try:
        st = json.loads(db.get_setting("tt_post_stats") or "{}")
    except Exception:
        return 1.0
    key = (name or "").strip().lower()
    allv = [p["views"] for p in st.values() if p.get("views") is not None]
    mine = [p["views"] for p in st.values() if p.get("views") is not None and (p.get("creator") or "").lower() == key]
    if len(allv) < 6 or len(mine) < 2:
        return 1.0
    avg = sum(allv) / len(allv)
    return max(0.6, min(1.8, (sum(mine) / len(mine) + avg) / (2 * avg))) if avg else 1.0
THEME_BIG = ["squeezie", "inoxtag", "zerator", "ponce", "amixem", "locklear", "antoinedaniel", "kamet0", "joyca", "mastu",
             "sardoche", "jltomy", "byilhann", "tiboinshape", "rebeudeter", "aminematue", "anyme023", "mistermv",
             "lebouseuh", "maghla", "baghera", "etoiles", "kotei", "theodort", "djilsi", "valouzz", "billy", "chowh1"]
THEME_SKIP_CH = ("rockstar", "playstation", "xbox", "atlantic", "records", "ign", "gamespot", "le parisien", "bfm", "franceinfo",
                 "le monde", "le figaro", "20 minutes", "cnews", "tf1", "france 24", "lci", "m6", "ouest-france", "libération")
FR_HINTS = (" le ", " les ", " des ", " du ", " une ", " est ", " et ", " avec ", " pour ", " sur ", " dans ", " tout ",
            " j'ai ", " c'est ", " qui ", " je ", " il ", " ils ", " mon ", " ça ", "é", "è", "à", "ç", "ê", "ù")
NOT_FR = ("í", "ñ", "ó", "ã", "õ", " el ", " mi ", " y ", " the ", " and ", " of ", " you ")
ANGLE_THEME = """
Thème du moment : {name}. Choisis UNIQUEMENT des moments de gameplay qui se passent dans le jeu : moments drôles,
fails, poursuites, braquages, chaos, réactions fortes du joueur. JAMAIS de passage explicatif (astuce, tuto, conseil,
présentation d'une mécanique, avis sur le jeu) : s'il n'y a que ça dans la vidéo, prends les moments les plus vivants. Mets {name} dans le titre quand c'est naturel,
et des hashtags comme #gta6 #gtavi #gta #gaming.
Le titre et la légende sont TOUJOURS en français, même si la vidéo est en anglais ou dans une autre langue
(mais garde les citations dans leur langue d'origine).
Le titre est une ACCROCHE qui donne envie de rester, écrite comme un jeune de 16-20 ans l'écrirait en
commentaire TikTok : la situation + la réaction, 50 caractères max, 1 emoji, au moins un mot de jeune bien placé
(dinguerie, c'est chaud, cramé, wesh, frérot, en PLS, il a abusé, j'suis mort, gênant, le boss, c'est carré, ça part
en vrille, il a craqué) sans en mettre trois à la suite.
Exemples du ton voulu : « Il vole une voiture de flic, la dinguerie 💀 », « Le mec se fait cramer en 2 secondes 😭 »,
« Wesh la physique des voitures dans GTA 6 😳 », « Il est en PLS face aux flics de Vice City 🫠 »,
« J'suis mort, le braquage part en vrille 😂 », « Lucia elle a pas de limite frérot 🔥 ».
INTERDIT dans le titre : le vocabulaire de journaliste ou de pub (« révélé », « enfin », « découvrez », « incroyable »,
« impressionnant », « officiel », « tout savoir »), les phrases longues ou trop propres, le vouvoiement.
Chaque clip commence directement sur l'action (pas d'intro) et finit sur la chute ou la réaction.
La légende finit par une question courte aux spectateurs pour les faire commenter (ex. « Tu l'achètes day one ? »)."""


def theme():
    raw = db.get_setting("autoclips_theme")
    if not raw:  # pas réglé : le thème GTA 6 ("off" pour l'arrêter)
        return GTA_THEME
    if raw == "off":
        return None
    try:
        return json.loads(raw) or None
    except Exception:
        return None


def theme_day(day_iso):
    """Ce jour-là est-il un jour « thème » ? (pendant le thème : tous ; après : un jour sur deux)."""
    t = theme()
    if not t or day_iso < t["start"]:
        return False
    if day_iso <= t["until"]:
        return True
    return t.get("after") == "alternate" and date.fromisoformat(day_iso).toordinal() % 2 == 0


def theme_angle():
    t = theme() or GTA_THEME
    try:
        import gta_insights
        extra = gta_insights.hint()  # sujets qui percent + nos meilleurs / pires titres
    except Exception:
        extra = ""
    return ANGLE + ANGLE_THEME.format(name=t["name"]) + extra


def _tf(title):
    try:
        import gta_insights
        return gta_insights.trend_factor(title)
    except Exception:
        return 1.0


def _theme_match(text):
    t = (text or "").lower()
    return any(w in t for w in (theme() or GTA_THEME)["words"])


def _fr(title):
    t = " " + (title or "").lower() + " "
    return any(h in t for h in FR_HINTS) and not any(h in t for h in NOT_FR)


EXPLAIN = ("astuce", "tuto", "guide", "conseil", "à savoir", "a savoir", "avant de jouer", "secret", "tout savoir",
           "explication", "expliqu", "analyse", "théorie", "theorie", " test", "avis", "review", "top 5", "top 10",
           "choses", "erreur", "comment ", "pourquoi", "fuite", "leak", "prix", "date de sortie", "news", "infos",
           "tips", "trucs", "récap", "recap", "résumé", "ce qu'il faut", "faut-il", "vaut-il", "argent facile",
           "voiture volée", "meilleure voiture", "meilleures armes", "100%", "localisation", "emplacement")
GAMEPLAY = ("gameplay", "live", "moment", "drôle", "drole", "fail", "délire", "delire", "best of", "je joue", "je découvre",
            "première fois", "braquage", "poursuite", " rp ", "fou rire", "chaos", "n'importe quoi", "pété", "folie")


def _explain(title):
    t = f" {(title or '').lower()} "
    return any(w in t for w in EXPLAIN)


def theme_candidates():
    """Vidéos YouTube en français de la semaine sur le thème (tous les créateurs qui en parlent ; tes créateurs suivis
    d'abord), classées par vues par jour. Titres d'origine (pas traduits) pour écarter les vidéos étrangères."""
    import yt_dlp
    t = theme() or GTA_THEME
    used, out, seen = _used_urls(), [], set()
    followed = {c["name"].lower() for c in creators()}
    ydl = {k: v for k, v in YDL.items() if k != "extractor_args"}  # pas de titres traduits automatiquement
    # deux recherches par requête : les plus vues de la semaine, et les plus récentes (premières images du jeu)
    fr_only = t.get("fr_only", True)
    qs = t["queries"] + ([] if fr_only else t.get("queries_world") or [])
    searches = [(q, sp) for q in qs for sp in (["CAMSBAgDEAE", "CAISAhAB"] if t.get("gameplay_from") else ["CAMSBAgDEAE"])]
    for q, sp in searches:
        _busy["msg"] = f"Recherche « {q} »…"
        try:
            with yt_dlp.YoutubeDL(dict(ydl, playlistend=25)) as y:
                r = y.extract_info(f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}&sp={sp}&gl=FR",
                                   download=False)
        except Exception as e:
            print("thème recherche:", q, e)
            continue
        for e in r.get("entries") or []:
            url = f"https://www.youtube.com/watch?v={e.get('id')}"
            title, ch, d = e.get("title") or "", e.get("channel") or e.get("uploader") or "", e.get("duration") or 0
            if url in seen or url in used or not _theme_match(title) or (fr_only and not _fr(title)) or not 180 <= d <= 3 * 3600:
                continue
            if any(w in ch.lower() for w in THEME_SKIP_CH) or any(w in title.lower() for w in POLITICS) or "#shorts" in title.lower():
                continue
            if _explain(title):
                continue  # vidéo explicative (astuces, guide…) : pas pour nos clips GTA
            seen.add(url)
            out.append({"url": url, "title": title, "creator": ch, "views": e.get("view_count") or 0, "duration": d,
                        "kind": "YouTube", "ts": e.get("timestamp"), "followed": ch.lower() in followed})
    gate = gameplay_ts()
    if gate:  # vidéos publiées avant les premières images de gameplay : écartées sans même les ouvrir
        out = [v for v in out if not v.get("ts") or v["ts"] >= gate]
    out = _theme_details(sorted(out, key=lambda v: (not v["followed"], -v["views"]))[:45], fr_only)
    if gate:
        out = [v for v in out if v.get("ts") and v["ts"] >= gate]
    now = time.time()
    for v in out:
        age = max((now - v["ts"]) / 86400, 0.25) if v.get("ts") else 3
        fr = (v.get("lang") or "").startswith("fr") or (not v.get("lang") and _fr(v["title"]))
        v["rank"] = (v["views"] / age * (2 if v["followed"] else 1) * (3 if fr else 1)  # vidéos FR largement devant
                     * perf_factor(v["creator"]) * _tf(v["title"])
                     * (2 if any(w in v["title"].lower() for w in GAMEPLAY) else 1))  # gameplay / moments drôles devant
    return sorted([v for v in out if v["views"] >= (300 if gate else 1000)], key=lambda v: -v["rank"])


def _theme_details(vids, fr_only=True):
    """Vraie langue de la vidéo (YouTube traduit les titres automatiquement), titre d'origine, vues et date.
    On garde seulement les vidéos en français."""
    import yt_dlp
    keep = []
    for v in vids:
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as y:
                i = y.extract_info(v["url"], download=False, process=False)
        except Exception as e:
            print("thème détail:", v["url"], str(e)[:80])
            continue
        lang = (i.get("language") or "").lower()
        title = i.get("title") or v["title"]
        if fr_only and ((lang and not lang.startswith("fr")) or (not lang and not _fr(title))):
            continue
        if not _theme_match(title) or _explain(title):
            continue
        v.update(title=title, lang=lang, views=i.get("view_count") or v["views"],
                 ts=i.get("timestamp") or i.get("release_timestamp") or v.get("ts"),
                 creator=i.get("channel") or i.get("uploader") or v["creator"])
        if not v["ts"] and i.get("upload_date"):
            v["ts"] = datetime.strptime(i["upload_date"], "%Y%m%d").timestamp()
        if any(w in v["creator"].lower() for w in THEME_SKIP_CH):
            continue
        keep.append(v)
    return keep


def _gql(query):
    import urllib.request
    req = urllib.request.Request("https://gql.twitch.tv/gql", data=json.dumps({"query": query}).encode(),
                                 headers={"Client-ID": "kimne78kx3ncx6brgo4mv6wki5h1ko", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read().decode()).get("data") or {}


def theme_twitch_clips(period="LAST_WEEK", n=3, prefer=None):
    """Meilleurs clips Twitch FR du jeu du thème : un par streamer (les préférés d'abord : Michou, Domingo, Gotaga),
    puis les plus vus des gros streamers et de toute la catégorie FR. period : LAST_DAY ou LAST_WEEK."""
    import re
    t = theme() or GTA_THEME
    prefer = [p.lower() for p in (prefer if prefer is not None else t.get("prefer") or [])]
    prio_tw = [p["twitch"].lower() for p in t.get("priority") or [] if p.get("twitch")]
    prefer = prio_tw + [p for p in prefer if p not in prio_tw]  # LaSalle sur Twitch d'abord
    used = {u.split("?")[0] for u in json.loads(db.get_setting("autoclips_twitch_used") or "[]")}
    gate = gameplay_ts()
    best = {}

    def keep(login, display, node):
        game = ((node.get("game") or {}).get("name") or "")
        url = f"https://www.twitch.tv/{login}/clip/{node['slug']}"
        if url in used or not 8 <= (node.get("durationSeconds") or 0) <= 60:
            return
        if gate:  # seulement les clips faits après les premières images de gameplay
            try:
                if datetime.fromisoformat(str(node.get("createdAt") or "").replace("Z", "+00:00")).timestamp() < gate:
                    return
            except ValueError:
                return
        if game != t.get("game") and not _theme_match(node.get("title")):
            return
        if any(w in (node.get("title") or "").lower() for w in POLITICS):
            return
        c = {"url": url, "title": node.get("title") or "", "views": node.get("viewCount") or 0,
             "duration": node.get("durationSeconds"), "streamer": login, "display": display or login,
             "created": str(node.get("createdAt") or "")}
        if c["views"] > best.get(login, {}).get("views", -1):
            best[login] = c

    logins = []
    world = [] if t.get("fr_only", True) else t.get("big_world") or []
    for l in prefer + THEME_BIG + twitch_streamers() + world:
        l = l.lower()
        if re.fullmatch(r"[a-z0-9_]{2,25}", l) and l not in logins:
            logins.append(l)
    for i in range(0, len(logins), 10):
        chunk = logins[i:i + 10]
        _busy["msg"] = f"Twitch {t['name']} : {', '.join(chunk[:3])}…"
        q = "{" + " ".join(f'u{k}: user(login:"{l}") {{ login displayName clips(first:25, criteria:{{period:{period}}}) '
                           f'{{ edges {{ node {{ slug title viewCount durationSeconds createdAt game {{ name }} }} }} }} }}'
                           for k, l in enumerate(chunk)) + "}"
        try:
            data = _gql(q)
        except Exception as e:
            print("twitch gql:", e)
            continue
        for u in data.values():
            if u:
                for ed in ((u.get("clips") or {}).get("edges") or []):
                    keep(u["login"], u.get("displayName"), ed["node"])
    # toute la catégorie : en français, puis (si on ne se limite pas au FR) toutes langues confondues
    fr_logins = set(logins) - set(world)
    for langs, vmin in [(", languages:[FR]", 300 if gate else 1000)] + ([("", 2000)] if world else []):
        try:
            g = _gql(f'{{ game(name:{json.dumps(t.get("game") or "")}) {{ clips(first:80, criteria:{{period:{period}{langs}}}) '
                     f'{{ edges {{ node {{ slug title viewCount durationSeconds createdAt game {{ name }} broadcaster {{ login displayName }} }} }} }} }} }}')
            for ed in (((g.get("game") or {}).get("clips") or {}).get("edges") or []):
                nd = ed["node"]
                if (nd.get("viewCount") or 0) >= vmin and nd.get("broadcaster"):
                    if langs:
                        fr_logins.add(nd["broadcaster"]["login"].lower())
                    keep(nd["broadcaster"]["login"], nd["broadcaster"].get("displayName"), nd)
        except Exception as e:
            print("twitch catégorie:", e)
    first = [best.pop(p) for p in prefer if p in best]
    # streamers qui marchent sur ton TikTok et sujets qui percent en ce moment : un peu devant
    score = lambda c: -c["views"] * perf_factor(c["display"]) * _tf(c["title"])
    fr = sorted((c for c in best.values() if c["streamer"].lower() in fr_logins), key=score)
    other = sorted((c for c in best.values() if c["streamer"].lower() not in fr_logins), key=score)
    for c in fr + first:
        c["fr"] = True
    if t.get("fr_only", True):
        return (first + fr)[:n]  # FR uniquement : jamais de streamer étranger, même pour compléter
    return (first + fr + other)[:n]


def prepare_theme_twitch(day, accounts, n=3, period="LAST_WEEK", prefer=None, label=None):
    clips = theme_twitch_clips(period, n, prefer)
    if len(clips) < 2:
        raise RuntimeError("pas assez de clips Twitch sur le thème")
    t = theme() or GTA_THEME
    names = ", ".join(c["display"] for c in clips[:4])
    cand = {"streamer": clips[0]["streamer"], "clips": clips, "creator": names,
            "title": label or f"{t['name']} : les meilleurs moments Twitch ({names})"}
    sid = prepare_twitch(cand, day, accounts, angle=theme_angle(), n_plan=len(clips) if len(clips) != 3 else None,
                         extra=theme_opts([_tag(c["display"]) for c in clips]), cap=t.get("dmax"))
    db.x("UPDATE sources SET creator=? WHERE id=?", (names, sid))
    return sid, names


def prepare_twitch(cand, day, accounts, angle=None, n_plan=None, extra=None, cap=None, min_parts=2):
    """Télécharge les clips Twitch, les assemble (1080p, 30 i/s), et crée la vidéo du jour avec un moment par clip.
    Compilation de plusieurs streamers : chaque clip garde son propre crédit (« Source : Michou (lien) »)."""
    import subprocess, tempfile, yt_dlp, app, autopost, pipeline
    from pathlib import Path
    tmp = Path(tempfile.mkdtemp(prefix="twitch_", dir=pipeline.JOBS_DIR / "_uploads"))
    parts, fixed, credits, t = [], [], [], 0.0
    for i, e in enumerate(cand["clips"]):
        out = tmp / f"c{i}.mp4"
        with yt_dlp.YoutubeDL({"quiet": True, "outtmpl": str(out), "format": "best[height<=1080]/best"}) as y:
            y.download([e["url"]])
        if not out.exists():
            continue
        norm = tmp / f"n{i}.mp4"
        subprocess.run([pipeline.FFMPEG, "-y", "-i", str(out), "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,"
                        "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-c:a", "aac", "-ar", "48000", "-ac", "2", str(norm)], check=True, capture_output=True)
        d = float(e.get("duration") or 30)
        end = t + d - 0.05 if not cap or d <= cap + 5 else t + cap  # clip trop long : coupé à ~40 s
        fixed.append([round(t + 0.05, 2), round(end, 2), 9 - i])
        if e.get("streamer"):
            credits.append([round(t, 2), round(t + d, 2), e.get("display") or e["streamer"], f"https://www.twitch.tv/{e['streamer']}"])
        parts.append(norm)
        t += d
    if len(parts) < min_parts:
        raise RuntimeError("clips Twitch introuvables")
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    final = tmp / "best-of.mp4"
    subprocess.run([pipeline.FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(final)],
                   check=True, capture_output=True)
    opts = {"n": len(fixed), "dmin": 5, "dmax": 60, "mode": "fit", "angle": angle or ANGLE, "autoclips": True, "fixed": fixed}
    if credits:
        opts["credits"] = credits
    opts.update(extra or {})
    sid = app._new_source(cand["title"] + ".mp4", opts, move_from=final, url=f"https://www.twitch.tv/{cand['streamer']}")
    if n_plan:
        db.set_setting(f"plan_n_{sid}", str(n_plan))
    if day:  # sans jour : clip « flash », programmé dès qu'il est prêt (flash_tick)
        autopost.set_plan(sid, day, accounts)
    db.x("UPDATE sources SET creator=? WHERE id=?", (cand["creator"], sid))
    used = json.loads(db.get_setting("autoclips_twitch_used") or "[]") + [e["url"].split("?")[0] for e in cand["clips"]]
    db.set_setting("autoclips_twitch_used", json.dumps(used[-500:]))
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    return sid


WEEK_MIX = {"twitch": 2, "niche": 1}  # sur 7 jours ; le reste (4) : vidéos populaires / tendances


def _kinds():
    try:
        return json.loads(db.get_setting("autoclips_kinds") or "{}")
    except Exception:
        return {}


def _set_kind(sid, kind):
    k = _kinds()
    k[sid] = kind
    db.set_setting("autoclips_kinds", json.dumps(k))


def _week_mix(missing):
    """Type de vidéo pour chaque jour à remplir : on compte ce qui est déjà rattaché sur les 7 jours,
    puis on complète jusqu'à 2 Twitch + 1 niche, répartis dans la semaine (pas deux Twitch d'affilée)."""
    if not missing:
        return []
    start = date.fromisoformat(missing[0])
    window = {(start + timedelta(days=k)).isoformat() for k in range(7)}
    kinds = _kinds()
    have = {"twitch": 0, "niche": 0}
    for p in db.q("SELECT a.source_id, a.day, s.url FROM auto_plans a LEFT JOIN sources s ON s.id=a.source_id WHERE a.day IS NOT NULL"):
        if p["day"] in window and p["day"] not in missing:
            k = kinds.get(p["source_id"]) or ("twitch" if "twitch.tv" in (p["url"] or "") else "trend")
            if k in have:
                have[k] += 1
    twitch_on = db.get_setting("autoclips_twitch_on", "1") == "1"
    n_norm = sum(1 for d in window if not theme_day(d))  # jours « normaux » de la semaine (hors thème)
    q_tw = round(WEEK_MIX["twitch"] * n_norm / 7)
    q_ni = WEEK_MIX["niche"] if n_norm >= 3 else 0
    need = []
    if twitch_on:
        need += ["twitch"] * max(0, q_tw - have["twitch"])
    need += ["niche"] * max(0, q_ni - have["niche"])
    n = len(missing)
    out = ["trend"] * n
    special = need[:n]
    # placement réparti : ex. 7 jours → Twitch mercredi et samedi, niche vendredi
    order = sorted(special, key=lambda k: k != "twitch")
    slots = [min(n - 1, round((i + 1) * n / (len(order) + 1))) for i in range(len(order))]
    for k, i in zip(order, slots):
        while out[i] != "trend":
            i = (i + 1) % n
        out[i] = k
    return list(zip(missing, out))


def _heal_sources():
    """Vidéo d'un jour à venir en erreur (téléchargement refusé, vidéo retirée…) : relancée une fois, puis remplacée
    (le jour redevient libre et le pilote y met une autre vidéo)."""
    import pipeline
    for r in db.q("""SELECT a.source_id, a.day, s.error FROM auto_plans a JOIN sources s ON s.id=a.source_id
                     WHERE s.status='error' AND a.planned IS NULL AND a.day>=?""", (date.today().isoformat(),)):
        key = f"autoclips_heal_{r['source_id']}"
        if not db.get_setting(key):
            db.set_setting(key, "1")
            try:
                pipeline.enqueue_source(r["source_id"])
                continue
            except Exception as e:
                print("relance vidéo:", e)
        db.x("DELETE FROM auto_plans WHERE source_id=?", (r["source_id"],))
        print("vidéo remplacée:", r["source_id"], r["day"], str(r["error"])[:80])


def _specials():
    """Jours spéciaux du thème, ex. jeudi 19/11 : 4 meilleurs moments Twitch de la nuit de sortie de GTA 6."""
    try:
        return json.loads(db.get_setting("autoclips_specials") or "[]")
    except Exception:
        return []


def _theme_mix(theme_days, specials):
    """Jours thème : vidéo YouTube sur le thème, sauf 2 jours par semaine en compilation Twitch (jours spéciaux compris)."""
    if not theme_days:
        return []
    start = date.fromisoformat(theme_days[0])
    window = {(start + timedelta(days=k)).isoformat() for k in range(7)}
    kinds = _kinds()
    have = sum(1 for p in db.q("SELECT source_id, day FROM auto_plans WHERE day IS NOT NULL")
               if p["day"] in window and p["day"] not in theme_days and kinds.get(p["source_id"]) == "theme_twitch")
    out = {d: ("theme_twitch" if d in specials else "theme") for d in theme_days}
    have += sum(1 for d in theme_days if d in specials and d in window)
    free = [d for d in theme_days if d not in specials and d in window]
    need = max(0, int((theme() or {}).get("twitch_per_week") or 2) - have)
    if need and free:
        for i in range(min(need, len(free))):
            out[free[min(len(free) - 1, round((i + 1) * len(free) / (need + 1)))]] = "theme_twitch"
    return sorted(out.items())


def _niche_pool(cands):
    """Vidéos « un peu niche » : créateurs plus petits (moitié basse en vues), mais leur vidéo qui marche le mieux."""
    best = {}
    for v in cands:
        best[v["creator"]] = max(best.get(v["creator"], 0), v["views"])
    if len(best) < 4:
        return []
    cut = sorted(best.values())[len(best) // 2]
    return [v for v in cands if best[v["creator"]] < cut]


def _planned_days():
    """Jours (YYYY-MM-DD) des 7 prochains jours qui ont déjà une vidéo rattachée (par toi ou par le pilote)."""
    return {r["day"] for r in db.q("SELECT day FROM auto_plans WHERE day IS NOT NULL")}


def run(theme_only=False):
    """Remplit les jours sans vidéo des 7 prochains jours (une vidéo par jour, créateurs variés).
    theme_only : hors lundi, seuls les jours du thème (GTA 6) sont complétés."""
    if _busy["on"]:
        return
    _busy.update(on=True, msg="Recherche des vidéos…")
    try:
        import app, autopost
        _heal_sources()
        today = date.today()
        days = [(today + timedelta(days=k)).isoformat() for k in range(0, DAYS_AHEAD + 1)]
        if datetime.now().hour >= 20 or db.q("SELECT 1 FROM auto_plans WHERE planned_day=? AND note IS NULL", (days[0],), one=True):
            days = days[1:]  # aujourd'hui : déjà parti, ou trop tard pour qu'une nouvelle vidéo soit prête
        missing = [d for d in days if d not in _planned_days()]
        if not missing:
            return
        accounts = autopost.default_accounts()
        done = []
        # 1. les liens que tu as collés (tweets, TikTok, Twitch, YouTube…) passent en premier, un par jour
        links = get_links()
        while links and missing:
            l, d = links.pop(0), missing.pop(0)
            try:
                sid = app._new_source((l.get("title") or "Vidéo en ligne")[:120] + ".mp4",
                                      {"n": 3, "dmin": 10, "dmax": 60, "mode": "fit", "angle": ANGLE, "autoclips": True}, url=l["url"])
                autopost.set_plan(sid, d, accounts)
                done.append(f"{JOURS[date.fromisoformat(d).weekday()]} {d[8:]}: ton lien")
            except Exception as e:
                print("clips auto lien:", l["url"], e)
                missing.insert(0, d)
            db.set_setting("autoclips_links", json.dumps(links))
        if not missing:
            notify.send("trend", f"Clips auto : {len(done)} jour(s) préparé(s)", " · ".join(done), "#/publications", "film")
            return
        # 2. jours « thème » (GTA 6) : vidéos YouTube FR sur le thème + compilations Twitch (jours spéciaux d'abord)
        theme_days = [d for d in missing if theme_day(d)]
        gate = gameplay_ts()
        if theme_days and gate and time.time() < gate:
            for d in theme_days:  # pas encore d'images du jeu : ces jours attendent (complétés dès que possible)
                missing.remove(d)
            theme_days = []
        if theme_days and rush():  # semaine de sortie : jamais plus d'un jour d'avance (le contenu doit être frais)
            limit = (today + timedelta(days=int((theme() or {}).get("rush_ahead") or 1))).isoformat()
            for d in [d for d in theme_days if d > limit]:
                theme_days.remove(d)
                missing.remove(d)
        if theme_days:
            specials = {s["day"]: s for s in _specials()}
            yt, last = None, None
            for d, k in _theme_mix(theme_days, specials):
                sp = specials.get(d)
                tag = f"{JOURS[date.fromisoformat(d).weekday()]} {d[8:]}"
                if sp and datetime.now() < datetime.fromisoformat(sp["not_before"]):
                    missing.remove(d)  # on attend les clips de la nuit de sortie : préparé dès que possible
                    continue
                ok = False
                per_day = per_day_for(d)
                # compilation Twitch : au moins 2 h de gameplay, pour avoir les vrais meilleurs moments (jours spéciaux : leur heure)
                tw_ready = bool(sp) or not gate or time.time() >= gate + 7200
                if k == "theme_twitch" and tw_ready:
                    try:
                        sid, names = prepare_theme_twitch(d, accounts, n=max(int((sp or {}).get("n") or 0), per_day),
                                                          period=(sp or {}).get("period", "LAST_DAY" if gate else "LAST_WEEK"),
                                                          prefer=(sp or {}).get("prefer"))
                        _set_kind(sid, "theme_twitch")
                        done.append(f"{tag}: {theme()['name']} Twitch ({names})")
                        ok = True
                    except Exception as e:
                        print("thème Twitch:", e)
                if not ok:
                    if yt is None:
                        yt = theme_candidates()
                    pick = next((v for v in yt if v["creator"] != last), None) or (yt[0] if yt else None)
                    if pick:
                        yt.remove(pick)
                        last = pick["creator"]
                        sid = app._new_source(pick["title"][:120] + ".mp4",
                                              dict({"n": max(per_day, 3), "dmin": 20,  # 3 découpés, les 2 meilleurs publiés "dmax": int(theme().get("dmax") or 60), "mode": "fit",
                                                    "angle": theme_angle(), "autoclips": True},
                                                   **theme_opts([_tag(pick["creator"])] * per_day)), url=pick["url"])
                        if per_day != 3:
                            db.set_setting(f"plan_n_{sid}", str(per_day))
                        autopost.set_plan(sid, d, accounts)
                        _set_kind(sid, "theme")
                        db.x("UPDATE sources SET creator=COALESCE(creator, ?) WHERE id=?", (pick["creator"], sid))
                        done.append(f"{tag}: {theme()['name']} ({pick['creator']})")
                        ok = True
                if not ok and k != "theme_twitch" and tw_ready:
                    try:  # pas (encore) de vidéo YouTube de gameplay : les meilleurs clips Twitch du jeu à la place
                        sid, names = prepare_theme_twitch(d, accounts, n=per_day, period="LAST_DAY" if gate else "LAST_WEEK")
                        _set_kind(sid, "theme_twitch")
                        done.append(f"{tag}: {theme()['name']} Twitch ({names})")
                    except Exception as e:
                        print("thème Twitch (secours):", e)
                missing.remove(d)  # jour du thème : jamais rempli avec autre chose (réessayé au prochain passage)
        if not missing or theme_only:
            if done:
                notify.send("trend", f"Clips auto : {len(done)} jour(s) préparé(s)", " · ".join(done), "#/publications", "film")
            return
        # 3. le mélange de la semaine (sur 7 jours) : 2 best-of Twitch, 1 vidéo plus niche, le reste en tendances
        plan = _week_mix(missing)
        tw_days = [d for d, k in plan if k == "twitch"]
        if tw_days:
            tw = twitch_candidates()
            for d in tw_days:
                ok = False
                while tw and not ok:
                    cand = tw.pop(0)
                    try:
                        sid = prepare_twitch(cand, d, accounts)
                        _set_kind(sid, "twitch")
                        done.append(f"{JOURS[date.fromisoformat(d).weekday()]} {d[8:]}: Twitch {cand['creator']}")
                        ok = True
                    except Exception as e:
                        print("clips auto Twitch:", cand["streamer"], e)
                if ok:
                    missing.remove(d)
            plan = [(d, "trend" if k == "twitch" else k) for d, k in plan if d in missing]  # Twitch raté : vidéo tendance
        if not missing:
            notify.send("trend", f"Clips auto : {len(done)} jour(s) préparé(s)", " · ".join(done), "#/publications", "film")
            return
        cands = candidates()
        if not cands:
            if not db.get_setting(f"autoclips_empty_{today}"):
                db.set_setting(f"autoclips_empty_{today}", "1")
                notify.send("failed", "Clips auto : aucune vidéo disponible",
                            "Coche des créateurs « Clipping autorisé » (Publications → Pilote automatique des clips).", "#/publications", "warning")
            return
        niche = _niche_pool(cands)
        last_creator = None
        for d, kind in plan:
            pool = niche if kind == "niche" and niche else cands
            pick = next((v for v in pool if v["creator"] != last_creator and v in cands), None) or \
                next((v for v in cands if v["creator"] != last_creator), None) or (cands[0] if cands else None)
            if not pick:
                break
            cands.remove(pick)
            last_creator = pick["creator"]
            sid = app._new_source(pick["title"][:120] + ".mp4", {"n": 3, "dmin": 20, "dmax": 60, "mode": "fit",
                                                                   "angle": ANGLE, "autoclips": True}, url=pick["url"])
            autopost.set_plan(sid, d, accounts)
            is_niche = kind == "niche" and pick in niche
            _set_kind(sid, "niche" if is_niche else "trend")
            db.x("UPDATE sources SET creator=COALESCE(creator, ?) WHERE id=?", (pick["creator"], sid))
            done.append(f"{JOURS[date.fromisoformat(d).weekday()]} {d[8:]}: {pick['creator']}{' (niche)' if is_niche else ''}")
        if done:
            notify.send("trend", f"Clips auto : {len(done)} jour{'s' if len(done) > 1 else ''} préparé{'s' if len(done) > 1 else ''}",
                        " · ".join(done), "#/publications", "film")
    except Exception as e:
        print("clips auto:", e)
    finally:
        _busy.update(on=False, msg="")
        _last["run"] = time.time()


# ---------------- Clips « flash » (semaine de sortie) ----------------
# Un clip Twitch du jeu qui explose (beaucoup de vues en peu de temps) est monté seul et programmé sur le prochain
# créneau libre (dans l'heure), en plus des clips du jour : être parmi les premiers à le poster.
_flash = {"busy": False, "at": 0.0}


def _flash_pending():
    try:
        return json.loads(db.get_setting("flash_pending") or "[]")
    except Exception:
        return []


def _target():
    """Objectif du jour (« poste-en 6 d'ici minuit ») : {day, n, done}, ou None."""
    try:
        tg = json.loads(db.get_setting("flash_target") or "{}")
    except Exception:
        return None
    if "days" in tg:  # plusieurs jours : {"days": {"2026-11-19": {"n": 5, "done": 0}}}
        d = tg["days"].get(date.today().isoformat())
        return dict(d, day=date.today().isoformat()) if d and d.get("n") else None
    return tg if tg.get("day") == date.today().isoformat() and tg.get("n") else None


def _target_done(k):
    tg = json.loads(db.get_setting("flash_target") or "{}")
    today = date.today().isoformat()
    if "days" in tg:
        tg["days"].setdefault(today, {"n": 0})["done"] = int(tg["days"][today].get("done") or 0) + k
    else:
        tg["done"] = int(tg.get("done") or 0) + k
    db.set_setting("flash_target", json.dumps(tg))


def _target_left():
    tg = _target()
    if not tg:
        return 0
    return int(tg["n"]) - int(tg.get("done") or 0) - sum(int(f.get("n") or 1) for f in _flash_pending())


def _flash_slot(accs, extra=()):
    """Prochain créneau (:00 ou :30) dans 45 min au moins, à 1 h de tout autre post sur chaque compte, avant 23 h
    (avant minuit les jours avec un objectif)."""
    import autopost
    now = datetime.now()
    t = (now + timedelta(minutes=45)).replace(second=0, microsecond=0)
    t += timedelta(minutes=(30 - t.minute % 30) % 30)
    d0 = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    taken = [x for a in accs for x in autopost._day_taken(a["id"], d0)] + list(extra)
    last = 24 if _target() else autopost.LAST_SLOT
    while t.date() == now.date() and t.hour < last:
        if not any(abs(t.timestamp() - x) < autopost.MIN_GAP for x in taken):
            return t.timestamp()
        t += timedelta(minutes=30)
    return None


def _flash_schedule():
    """Clips flash prêts : programmés tout de suite sur les comptes du thème (TikTok, YouTube, Instagram)."""
    import autopost
    left = []
    for f in sorted(_flash_pending(), key=lambda f: not f.get("prio")):  # vidéo prioritaire servie en premier
        src = db.q("SELECT status FROM sources WHERE id=?", (f["sid"],), one=True)
        if not src or src["status"] == "error" or time.time() - f["at"] > 8 * 3600:
            continue  # vidéo ratée ou trop tard : plus d'intérêt
        if src["status"] != "done":
            left.append(f)
            continue
        accs = [a for a in (db.q("SELECT * FROM accounts WHERE id=?", (i,), one=True) for i in f["accounts"]) if a]
        clips = autopost._source_clips(f["sid"])[:int(f.get("n") or 1)]
        slots = []
        for _ in clips:
            s = _flash_slot(accs, slots)
            if not s:
                break
            slots.append(s)
        if clips and not slots and f.get("prio"):
            _prio_rest(f["sid"], f["accounts"], len(clips))  # plus de créneau aujourd'hui : tout au prochain jour libre
            continue
        if not clips or not slots:
            continue
        rest = clips[len(slots):]
        clips = clips[:len(slots)]
        served = autopost._send(f["sid"], accs, clips, slots)
        if f.get("prio") and rest:  # vidéo prioritaire : les clips restants font le prochain jour libre (6 max)
            _prio_rest(f["sid"], f["accounts"], len(rest))
        if _target():  # objectif du jour : clips programmés comptés
            _target_done(len(clips))
        hrs = ", ".join(f"{datetime.fromtimestamp(s):%H h %M}" for s in slots)
        notify.send("published", f"{len(clips)} clip{'s' if len(clips) > 1 else ''} {(theme() or GTA_THEME)['name']} programmé{'s' if len(clips) > 1 else ''} à {hrs}",
                    f"« {clips[0]['title'][:70]} » ({f['who']}) sur {', '.join(served)}.", "#/publications", "calendar")
    db.set_setting("flash_pending", json.dumps(left))


def flash_find():
    """Cherche LE clip Twitch du jeu qui monte le plus vite en ce moment et le prépare (au plus 3 par jour)."""
    import autopost
    t = theme() or {}
    cfg = t.get("flash") or {}
    today = date.today().isoformat()
    log = json.loads(db.get_setting("flash_log") or "{}")
    tg, left = _target(), _target_left()
    if any(f.get("prio") for f in _flash_pending()):
        return  # une vidéo prioritaire (LaSalle) est en préparation : les créneaux du jour lui sont gardés
    if tg:  # objectif du jour : on en fait autant que demandé (2 en préparation au plus), pas plus
        if left <= 0 or len(_flash_pending()) >= 2:
            return
    elif len(log.get(today, [])) >= int(cfg.get("max_per_day") or 3) or _flash_pending():
        return
    now = time.time()
    best, best_v = None, 0.0
    # avec un objectif, le jour de la sortie : seuils plus bas (peu de vues encore) et clips jusqu'à 10 h d'âge
    low = 0.2 if tg else 1
    for c in theme_twitch_clips("LAST_DAY", n=60):
        try:
            age_h = (now - datetime.fromisoformat(c["created"].replace("Z", "+00:00")).timestamp()) / 3600
        except ValueError:
            continue
        vmin = int(cfg.get("min_views") or 5000) * (0.3 if c.get("fr") else 1) * low  # FR : 1 500 vues (300 si objectif)
        if c["views"] < vmin or age_h > float(cfg.get("max_age_h") or 6) * (1.7 if tg else 1):
            continue
        if any(c["url"] == f.get("url") for f in _flash_pending()):
            continue
        prio = c["streamer"].lower() in {p.get("twitch", "").lower() for p in t.get("priority") or []}
        v = (c["views"] / max(age_h, 0.5) * perf_factor(c["display"]) * _tf(c["title"]) * (3 if c.get("fr") else 1)
             * (10 if prio else 1))
        if v > best_v:
            best, best_v = c, v
    if not best:
        if tg and now - _flash.get("yt", 0) > 40 * 60 and not any(f.get("yt") for f in _flash_pending()):
            _flash["yt"] = now
            _flash_youtube(min(left, 3))  # pas de clip Twitch assez fort : une vidéo YouTube de gameplay (FR d'abord)
        return
    accounts = autopost.default_accounts()
    cand = {"streamer": best["streamer"], "clips": [best], "creator": best["display"],
            "title": f"{t['name']} : {best['display']} — {best['title'][:80]}"}
    sid = prepare_twitch(cand, None, accounts, angle=theme_angle(), extra=theme_opts([_tag(best["display"])]),
                         cap=t.get("dmax"), min_parts=1)
    db.x("UPDATE sources SET creator=? WHERE id=?", (best["display"], sid))
    _set_kind(sid, "flash")
    db.set_setting("flash_pending", json.dumps(_flash_pending() + [{"sid": sid, "accounts": accounts, "at": now,
                                                                     "who": best["display"], "url": best["url"]}]))
    log = {today: log.get(today, []) + [sid]}
    db.set_setting("flash_log", json.dumps(log))
    print("clip flash:", best["display"], best["views"], "vues", best["url"])


def _prio_rest(sid, accounts, left):
    """Clips restants d'une vidéo prioritaire : rattachés au premier jour à venir sans vidéo (ni jour spécial)."""
    import autopost
    planned = {r["day"] for r in db.q("SELECT day FROM auto_plans WHERE day IS NOT NULL")}
    special = {s.get("day") for s in _specials()}
    for k in range(1, DAYS_AHEAD + 1):
        d = (date.today() + timedelta(days=k)).isoformat()
        if d not in planned and d not in special:
            db.set_setting(f"plan_n_{sid}", str(min(left, 6)))
            autopost.set_plan(sid, d, accounts)
            notify.send("published", f"Suite de la vidéo prioritaire le {d[8:10]}/{d[5:7]}",
                        f"{min(left, 6)} autres clips de cette vidéo programmés ce jour-là.", "#/publications", "calendar")
            return d
    return None


def priority_watch():
    """Toutes les 15 min : nouvelle vidéo sur le jeu d'un créateur prioritaire (LaSalle) ? Découpée tout de suite,
    au maximum de clips, et programmée avant tout le reste."""
    import yt_dlp, autopost
    t = theme() or {}
    gate = gameplay_ts()
    seen = json.loads(db.get_setting("priority_seen") or "[]")
    used = _used_urls()
    for p in t.get("priority") or []:
        try:
            r = _list(_yt_url(p["yt"]), 3)
        except Exception as e:
            print("prioritaire", p["name"], e)
            continue
        for e in r.get("entries") or []:
            vid = e.get("id")
            url = f"https://www.youtube.com/watch?v={vid}"
            if not vid or vid in seen or url in used:
                continue
            title = e.get("title") or ""
            low = title.lower()
            if not _theme_match(title) and not ("gta" in low and "gta 5" not in low and "gta v " not in low):
                seen.append(vid)  # vidéo hors sujet : on ne la regarde plus
                continue
            try:
                with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as y:
                    i = y.extract_info(url, download=False, process=False)
            except Exception as ex:
                print("prioritaire détail:", url, str(ex)[:80])
                continue
            ts = i.get("timestamp") or i.get("release_timestamp") or 0
            if i.get("live_status") in ("is_live", "is_upcoming"):
                continue  # live en cours : on attend le replay
            seen.append(vid)
            if (gate and ts and ts < gate) or not 180 <= (i.get("duration") or 0) <= 4 * 3600:
                continue
            n = max(4, min(int(p.get("n") or 12), int((i.get("duration") or 600) // 60)))
            sid = _quick_source(url, i.get("title") or title, p["name"], n, autopost.default_accounts())
            pend = _flash_pending()
            for f in pend:
                if f["sid"] == sid:
                    f["prio"] = True
            db.set_setting("flash_pending", json.dumps(pend))
            notify.send("trend", f"Nouvelle vidéo {p['name']} sur {t.get('name', 'le jeu')} !",
                        f"« {title[:80]} » : découpée en {n} clips, programmés en priorité.", "#/publications", "rotating_light")
            print("prioritaire:", p["name"], url, n, "clips")
    db.set_setting("priority_seen", json.dumps(seen[-200:]))


def _flash_youtube(n):
    """La vidéo YouTube de gameplay (publiée après les premières images, FR d'abord) qui marche le mieux : découpée
    tout de suite, ses n meilleurs clips programmés dès qu'ils sont prêts."""
    import autopost
    cands = theme_candidates()
    if not cands:
        return
    v = cands[0]
    _quick_source(v["url"], v["title"], v["creator"], n, autopost.default_accounts(), yt=True)
    print("objectif du jour : vidéo YouTube", v["creator"], v["views"], "vues", v["url"])


def _quick_source(url, title, creator, n, accounts, yt=False):
    import app
    t = theme() or GTA_THEME
    sid = app._new_source(str(title or "Vidéo")[:120] + ".mp4",
                          dict({"n": n, "dmin": 20, "dmax": int(t.get("dmax") or 40), "mode": "fit", "angle": theme_angle(),
                                "autoclips": True}, **theme_opts([_tag(creator)] * n)), url=url)
    db.x("UPDATE sources SET creator=COALESCE(creator, ?) WHERE id=?", (creator, sid))
    _set_kind(sid, "flash")
    db.set_setting("flash_pending", json.dumps(_flash_pending() + [{"sid": sid, "accounts": accounts, "at": time.time(),
                                                                     "n": n, "who": creator or "", "yt": yt}]))
    return sid


@router.post("/api/autoclips/target")
def set_target(body: dict = Body(...)):
    """« Poste-en 6 d'ici minuit » : objectif de clips du thème pour aujourd'hui (0 pour l'annuler)."""
    n = max(0, min(int(body.get("n") or 0), 10))
    day = str(body.get("day") or date.today().isoformat())
    try:
        tg = json.loads(db.get_setting("flash_target") or "{}")
    except Exception:
        tg = {}
    days = tg.get("days") or ({tg["day"]: {"n": tg.get("n"), "done": tg.get("done") or 0}} if tg.get("day") else {})
    days = {d: v for d, v in days.items() if d >= date.today().isoformat()}
    if n:
        days[day] = {"n": n, "done": (days.get(day) or {}).get("done", 0)}
    else:
        days.pop(day, None)
    db.set_setting("flash_target", json.dumps({"days": days}))
    _flash["at"] = 0
    return {"target": _target(), "left": _target_left()}


@router.post("/api/autoclips/tonight")
def tonight(body: dict = Body(...)):
    """« Mets une vidéo sur GTA pour ce soir » : la vidéo (lien) est découpée tout de suite et ses n meilleurs clips
    partent dès qu'ils sont prêts, sur les prochains créneaux libres de la soirée (comptes des clips auto)."""
    import app, autopost
    url, n = str(body.get("url") or ""), max(1, min(int(body.get("n") or 3), 4))
    if not url.startswith("https://"):
        raise HTTPException(400, "Lien manquant.")
    t = theme() or GTA_THEME
    sid = app._new_source(str(body.get("title") or "Vidéo")[:120] + ".mp4",
                          dict({"n": n, "dmin": 20, "dmax": int(t.get("dmax") or 40), "mode": "fit", "angle": theme_angle(),
                                "autoclips": True}, **theme_opts([_tag(body.get("creator"))] * n)), url=url)
    db.x("UPDATE sources SET creator=COALESCE(creator, ?) WHERE id=?", (body.get("creator"), sid))
    _set_kind(sid, "flash")
    db.set_setting("flash_pending", json.dumps(_flash_pending() + [{"sid": sid, "accounts": autopost.default_accounts(),
                                                                     "at": time.time(), "n": n, "who": body.get("creator") or ""}]))
    return {"sid": sid}


def flash_tick():
    t = theme()
    if _flash_pending():  # clips flash ou vidéo « pour ce soir » prêts : programmés tout de suite
        try:
            _flash_schedule()
        except Exception as e:
            print("flash (programmation):", e)
    gate = gameplay_ts()
    h = datetime.now().hour
    if t and t.get("priority") and gate and time.time() >= gate and 8 <= h < 24 and not _flash.get("pw_busy") \
            and time.time() - _flash.get("pw", 0) > 15 * 60:
        _flash.update(pw=time.time(), pw_busy=True)

        def watch():
            try:
                priority_watch()  # nouvelle vidéo GTA de LaSalle : avant tout le reste
            except Exception as e:
                print("prioritaire:", e)
            finally:
                _flash["pw_busy"] = False
        threading.Thread(target=watch, daemon=True).start()
    if not t or not t.get("flash") or not (rush() or _target()) or not gate or time.time() < gate:
        return
    if _flash["busy"] or time.time() - _flash["at"] < 20 * 60 or not 9 <= h < (23 if _target() else 21):
        return
    _flash.update(busy=True, at=time.time())

    def go():
        try:
            flash_find()
        except Exception as e:
            print("flash:", e)
        finally:
            _flash["busy"] = False
    threading.Thread(target=go, daemon=True).start()


def tick():
    """Le lundi seulement : préparation de la semaine dès l'allumage du PC (une fois), puis revue toutes les heures
    tant que le PC reste allumé ce jour-là. Les autres jours : rien de nouveau n'est cherché."""
    try:
        _week_report_check()
    except Exception as e:
        print("bilan semaine:", e)
    if not enabled():
        return
    flash_tick()
    try:
        import gta_insights
        gta_insights.tick()  # tendances toutes les 2 h + analyse de nos posts + bilan à 22 h
    except Exception as e:
        print("tendances (tick):", e)
    if not prep_day():
        # thème du moment (GTA 6) : les jours encore vides (ex. la compilation de la nuit de sortie) sont préparés
        # dès qu'ils peuvent l'être, quel que soit le jour, si le PC est allumé
        if theme() and not _busy["on"] and time.time() - _last["run"] > 1800:
            _last["run"] = time.time()
            # 3 jours d'avance seulement : on complète tous les jours, plus seulement le lundi
            threading.Thread(target=run, kwargs={"theme_only": False}, daemon=True).start()
        return
    today = date.today().isoformat()
    if db.get_setting("week_last_run") != today and not _busy["on"]:
        db.set_setting("week_last_run", today)
        week_run()  # comme le raccourci « Lancer la semaine » : vidéos, découpes, reels, programmation
        return
    if not _busy["on"] and time.time() - _last["run"] > 3600:
        _last["run"] = time.time()
        threading.Thread(target=run, daemon=True).start()


@router.get("/api/autoclips")
def state():
    import autopost
    today = date.today()
    plans = {}
    for r in db.q("""SELECT a.*, COALESCE(s.title, s.filename) name, s.url, s.status, s.creator, s.opts FROM auto_plans a
                     JOIN sources s ON s.id=a.source_id WHERE a.day>=?""", (today.isoformat(),)):
        try:
            auto = bool(json.loads(r["opts"] or "{}").get("autoclips"))
        except Exception:
            auto = False
        plans[r["day"]] = {"name": r["name"], "url": r["url"], "status": r["status"], "creator": r["creator"],
                           "auto": auto, "planned": bool(r["planned"]), "note": r["note"]}
    days = [{"day": (today + timedelta(days=k)).isoformat(), **(plans.get((today + timedelta(days=k)).isoformat()) or {})}
            for k in range(DAYS_AHEAD + 1)]
    return {"on": enabled(), "busy": _busy, "creators": creators(), "days": days, "links": get_links(),
            "all": db.get_setting("autoclips_all", "1") == "1", "twitch_on": db.get_setting("autoclips_twitch_on", "1") == "1",
            "streamers": twitch_streamers(),
            "accounts": [a["name"] + " " + autopost.platform_name(a["platform"]) for a in
                         (db.q("SELECT * FROM accounts WHERE id=?", (i,), one=True) for i in autopost.default_accounts()) if a]}


@router.post("/api/autoclips/settings")
def settings(body: dict = Body(...)):
    if "on" in body:
        db.set_setting("autoclips_on", "1" if body["on"] else "0")
        _last["run"] = 0
    if "all" in body:
        db.set_setting("autoclips_all", "1" if body["all"] else "0")
    if "twitch_on" in body:
        db.set_setting("autoclips_twitch_on", "1" if body["twitch_on"] else "0")
    if "creator" in body:
        cid = str(body["creator"])
        if not db.q("SELECT 1 FROM trend_channels WHERE id=?", (cid,), one=True):
            raise HTTPException(404, "Créateur introuvable.")
        if "rights" in body and body["rights"] in ("unknown", "authorized", "own"):
            db.x("UPDATE trend_channels SET rights=? WHERE id=?", (body["rights"], cid))
        if "twitch" in body:
            tw = twitch_map()
            h = str(body["twitch"] or "").strip().lstrip("@").split("/")[-1].lower()
            if h:
                tw[cid] = h
            else:
                tw.pop(cid, None)
            db.set_setting("autoclips_twitch", json.dumps(tw))
    return state()


@router.post("/api/autoclips/links")
def add_links(body: dict = Body(...)):
    """Colle un ou plusieurs liens (un par ligne) : ils seront repris en priorité, un par jour."""
    import re
    links, seen = get_links(), _used_urls()
    added = 0
    for u in re.findall(r"https?://\S+", str(body.get("text") or "")):
        u = u.strip().rstrip(".,;)").replace("twitter.com", "x.com").split("?")[0]
        if u in seen or any(l["url"] == u for l in links):
            continue
        links.append({"url": u, "added": time.time()})
        added += 1
    db.set_setting("autoclips_links", json.dumps(links))
    _last["run"] = 0  # le pilote les prend au prochain passage (moins d'une minute)
    return {"added": added, "links": links}


@router.delete("/api/autoclips/links")
def clear_link(url: str):
    db.set_setting("autoclips_links", json.dumps([l for l in get_links() if l["url"] != url]))
    return {"links": get_links()}


JOURS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]
REPORT_IDLE = 10 * 60      # tout est calme depuis 10 min → c'est fini
REPORT_MAX = 14 * 3600     # au pire, bilan au bout de 14 h même si quelque chose traîne


def _working():
    import autopost, reels
    if _busy["on"] or reels._busy["on"]:
        return True
    if db.q("SELECT 1 FROM sources WHERE status IN ('queued','running')", one=True):
        return True
    if db.q("SELECT 1 FROM studio_queue WHERE status IN ('waiting','sending','verify')", one=True):
        return True
    return bool(db.q("SELECT 1 FROM publications WHERE status='uploading'", one=True))


def _week_report_check():
    due = float(db.get_setting("week_report_due") or 0)
    if not due:
        return
    now = time.time()
    if now - due < 20 * 60:
        return
    if _working() and now - due < REPORT_MAX:
        _last["idle"] = 0.0
        return
    if not _last.get("idle"):
        _last["idle"] = now
    if now - _last["idle"] < REPORT_IDLE and now - due < REPORT_MAX:
        return
    db.set_setting("week_report_due", "")
    title, body = week_report()
    notify.send("done", title, body, "#/publications", "calendar", force=True)


@router.get("/api/week/report")
def week_report_view():
    t, b = week_report()
    return {"title": t, "body": b}


def week_report():
    """Bilan de la semaine (7 prochains jours) : vidéo de chaque jour et clips programmés par réseau."""
    import reels
    base = datetime.combine(date.today(), datetime.min.time())
    days = [base + timedelta(days=k) for k in range(7)]
    kinds = _kinds()
    acc = {a["id"]: a["platform"] for a in db.q("SELECT id, platform FROM accounts")}
    reel_src = {s["id"] for s in reels._reel_sources()}
    tot = {"TikTok": 0, "YouTube": 0, "Instagram": 0, "Reels FB": 0}
    yt_wait = 0
    lines = []
    KIND = {"twitch": "Twitch", "niche": "niche", "trend": "tendance", "theme": "GTA 6", "theme_twitch": "GTA 6 Twitch"}
    for d in days:
        a, b = d.timestamp(), (d + timedelta(days=1)).timestamp()
        n = {k: 0 for k in tot}
        n["TikTok"] = db.q("SELECT COUNT(*) c FROM studio_queue WHERE status='sent' AND when_ts>=? AND when_ts<?", (a, b), one=True)["c"]
        for p in db.q("""SELECT p.account_id, p.status, c.source_id FROM publications p JOIN clips c ON c.id=p.clip_id
                         WHERE COALESCE(p.scheduled_at, p.published_at)>=? AND COALESCE(p.scheduled_at, p.published_at)<?""", (a, b)):
            pf = acc.get(p["account_id"])
            ok = p["status"] in ("scheduled", "published")
            if pf == "youtube":
                n["YouTube"] += ok
                yt_wait += p["status"] in ("failed", "uploading")
            elif pf == "instagram":
                n["Instagram"] += ok
            elif pf == "facebook" and p["source_id"] in reel_src:
                n["Reels FB"] += ok
        for k in tot:
            tot[k] += min(n[k], 3)
        vid = db.q("""SELECT a.source_id, s.url, COALESCE(s.creator, s.title, s.filename) AS who FROM auto_plans a
                      JOIN sources s ON s.id=a.source_id WHERE a.day=?""", (d.date().isoformat(),))
        who = " + ".join(f"{(v['who'] or '?')[:28]} ({KIND.get(kinds.get(v['source_id']) or ('twitch' if 'twitch.tv' in (v['url'] or '') else 'trend'))})"
                         for v in vid) or "aucune vidéo"
        lines.append(f"{JOURS[d.weekday()]} {d:%d} : {who} — TT {n['TikTok']} · YT {n['YouTube']} · IG {n['Instagram']} · Reels {n['Reels FB']}")
    full = 7 * 3
    title = "Semaine prête : " + " · ".join(f"{k} {v}/{full}" for k, v in tot.items())
    notes = []
    if yt_wait:
        notes.append(f"YouTube : {yt_wait} clip(s) bloqué(s) par la limite d'envois de la chaîne, renvoyés dès que le PC est allumé.")
    if tot["Instagram"]:
        notes.append("Instagram : publié à l'heure si le PC est allumé ; sinon rattrapé dans l'ordre quand il se rallume "
                     "(un toutes les 2 h, 4 par jour max).")
    missing = [l.split(" :")[0] for l in lines if "aucune vidéo" in l]
    if missing:
        notes.append("Jours sans vidéo : " + ", ".join(missing) + ".")
    return title, "\n".join(lines + ([""] + notes if notes else []))


@router.post("/api/week/run")
def week_run():
    """Bouton / raccourci « Lancer la semaine » : remplit les 7 prochains jours (vidéos YouTube + best-of Twitch +
    tes liens), relance les découpes en pause, et tout ce qui est prêt est programmé à l'avance (TikTok, YouTube,
    Instagram) au fur et à mesure ; reels Facebook complétés aussi."""
    import autopost, reels
    db.set_setting("autoclips_on", "1")
    db.set_setting("week_report_due", str(time.time()))  # bilan unique à la fin (pas une notif par envoi)
    _last["idle"] = 0.0
    for s in db.q("SELECT id, opts FROM sources WHERE status='paused'"):
        try:
            if json.loads(s["opts"] or "{}").get("autoclips"):
                import pipeline
                pipeline.enqueue_source(s["id"])  # reprend là où elle s'était arrêtée
        except Exception as e:
            print("reprise:", e)
    _last["run"] = time.time()
    threading.Thread(target=run, daemon=True).start()
    autopost._last["fill"] = 0
    reels._last["plan"] = 0
    reels._last["force"] = True  # recherche de vidéos du Parlement autorisée même si ce n'est pas lundi (lancement à la main)
    return {"ok": True}


@router.post("/api/autoclips/run")
def run_now():
    _last["run"] = time.time()
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}
