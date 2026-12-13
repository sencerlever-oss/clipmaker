"""Thème du clipping auto + IA (Gemini) qui le pilote.

Le « profil de thème » (setting theme_profile, JSON) dit à viral.py quoi chercher sur YouTube, quelles chaînes
prendre en priorité, comment titrer les clips et s'il faut des séries « Partie 1/2 ». On le choisit parmi des
préréglages, on le corrige à la main dans l'onglet « Thème / IA », ou on le fait modifier par l'IA en langage
naturel (« je veux des clips sur les fonds marins », « prends surtout la chaîne X », « des titres plus courts »)."""
import copy, json, threading, time

from fastapi import APIRouter, HTTPException

import db

router = APIRouter()

BASE = {
    "name": "", "sujet": "", "recherches": [], "mots_cles": [], "bonus": [], "exclus": [], "chaines": [],
    "series": True, "parties_max": 3, "titres": "", "exemples_titres": [], "hashtags": "#fyp",
    "consigne": "", "par_jour": 3, "vues_min": 20000, "duree_min": 30, "duree_max": 70, "sans_politique": True,
}

PRESETS = {
    "espace": dict(BASE, name="Espace, nature et mystères",
        sujet="l'espace (trous noirs, système solaire, univers), la nature, les fonds marins, les mystères et tout ce que "
              "l'humanité ne sait pas encore expliquer",
        recherches=["trou noir", "système solaire", "univers mystère", "planète inconnue", "fin de l'univers",
                    "astronaute raconte", "James Webb découverte", "exoplanète", "fonds marins", "abysses créatures",
                    "fosse des Mariannes", "océan inexploré", "animaux les plus étranges", "phénomène naturel inexpliqué",
                    "volcan", "mystère non résolu", "énigme scientifique", "civilisation disparue", "Dr Nozman",
                    "Astronogeek", "Hugo Lisoir", "ScienceEtonnante", "Balade Mentale", "Doc Seven", "C'est pas sorcier"],
        mots_cles=["trou noir", "univers", "espace", "planète", "galaxie", "soleil", "étoile", "abysse", "océan", "fond",
                   "profondeur", "créature", "mystère", "inexpliqué", "inconnu", "énigme", "astronaute", "lune", "mars",
                   "nasa", "cosmos", "requin", "baleine", "animal", "animaux", "nature", "volcan", "séisme", "forêt",
                   "dinosaure", "science", "phénomène", "disparu", "civilisation", "pyramide", "space", "ocean"],
        bonus=["trou noir", "univers", "abysse", "mystère", "inexpliqué", "énigme", "jamais"],
        exclus=["complot", "illuminati", "reptilien", "terre plate", "astrologie", "horoscope", "voyance"],
        chaines=[{"name": "Zebroloss", "url": "https://www.youtube.com/channel/UCmeXpPkZYyJ43TJ1VWGiP4w", "filtre": False},
                 {"name": "Christophe Pauly", "url": "https://www.youtube.com/channel/UCcvVoqf_M5i1YpILNu58tBw", "filtre": False},
                 {"name": "ARTE", "url": "https://www.youtube.com/channel/UCwI-JbGNsojunnHbFAc0M4Q", "filtre": True}],
        titres="TOUT EN MAJUSCULES, 30 à 60 caractères, une phrase simple qui intrigue, aucun emoji, ne dévoile pas la réponse",
        exemples_titres=["CE QUI SE PASSE SI TU TOMBES DANS UN TROU NOIR...", "CETTE CRÉATURE VIT À 8 000 M DE PROFONDEUR...",
                         "PERSONNE N'A JAMAIS PU EXPLIQUER CE SIGNAL..."],
        hashtags="#espace #science #mystere #fyp",
        consigne="Passages qui donnent des frissons ou font dire « quoi ?! » : un chiffre vertigineux, une créature incroyable, "
                 "un phénomène inexpliqué. Ne présente jamais une hypothèse comme un fait ; aucune théorie du complot."),
    "gaming": dict(BASE, name="Gaming",
        sujet="les jeux vidéo : moments drôles ou incroyables de youtubeurs et streamers, anecdotes, records, secrets de jeux",
        recherches=["meilleurs moments stream", "fou rire gaming", "record du monde jeu vidéo", "secret jeu vidéo",
                    "speedrun", "Squeezie", "Gotaga", "Locklear", "Domingo", "Amixem", "Joueur du Grenier", "Minecraft",
                    "Fortnite", "GTA", "Valorant", "rage quit"],
        mots_cles=["jeu", "jeux", "gaming", "game", "stream", "minecraft", "fortnite", "gta", "valorant", "league",
                   "zelda", "mario", "pokémon", "pokemon", "call of duty", "speedrun", "record", "boss", "console", "manette"],
        bonus=["fou rire", "record", "rage", "incroyable", "jamais"],
        exclus=["tuto", "unboxing", "trailer", "bande annonce", "patch notes"],
        chaines=[{"name": "SQUEEZIE", "url": "https://www.youtube.com/channel/UCWeg2Pkate69NFdBeuRFTAw", "filtre": False}],
        titres="Phrase courte qui décrit la situation et donne envie (max 55 caractères), un emoji au plus",
        exemples_titres=["Il bat le record du monde en direct 😱", "Quand le boss final bug au pire moment"],
        hashtags="#gaming #jeuxvideo #fyp", vues_min=50000, duree_max=60,
        consigne="Moments drôles, tendus ou impressionnants, compréhensibles sans connaître le jeu."),
    "humour": dict(BASE, name="Humour",
        sujet="l'humour : sketchs, stand-up, fous rires, réactions et moments absurdes de youtubeurs français",
        recherches=["fou rire", "sketch", "stand up", "meilleurs moments drôles", "Mcfly et Carlito", "Squeezie",
                    "Le Montreur", "Jamel Comedy Club", "Inoxtag", "Amixem", "Michou", "Palmashow", "Kevin Razy"],
        mots_cles=[], bonus=["fou rire", "drôle", "sketch", "humour", "stand up", "délire", "jamais"],
        exclus=["tuto", "unboxing", "trailer"], chaines=[],
        series=False, titres="Phrase courte et drôle qui pose la situation (max 50 caractères), un emoji au plus",
        exemples_titres=["Il ne s'attendait pas du tout à ça 😂", "Le pire date de l'histoire"],
        hashtags="#humour #drole #fyp", vues_min=80000, duree_min=20, duree_max=55,
        consigne="Le clip doit faire rire seul, sans contexte : chute nette à la fin."),
    "podcasts": dict(BASE, name="Podcasts et interviews",
        sujet="les podcasts et interviews : témoignages forts, anecdotes incroyables, conseils, histoires vraies",
        recherches=["podcast", "interview", "témoignage", "il raconte", "elle raconte", "histoire vraie", "Legend",
                    "Guillaume Pley", "Popcorn", "Konbini", "Underscore", "Le Code", "Brut"],
        mots_cles=["podcast", "interview", "raconte", "témoignage", "histoire", "legend", "invité", "entretien", "face à"],
        bonus=["raconte", "jamais", "vérité", "secret", "incroyable"],
        exclus=["trailer", "bande annonce"], chaines=[],
        titres="Citation ou situation forte, 40 à 70 caractères, sans emoji, sur le modèle « Il a vécu ... »",
        exemples_titres=["Il a passé 3 ans seul dans la jungle", "Elle raconte le jour où tout a basculé"],
        hashtags="#podcast #interview #histoire #fyp", vues_min=30000, duree_max=80,
        consigne="Histoire complète ou révélation forte ; une citation entre guillemets est copiée mot pour mot."),
    "libre": dict(BASE, name="Thème libre", sujet="(décris ton thème à l'IA ci-contre)"),
}

POLITICS_OFF = ("politique", "élection", "président", "macron", "bardella", "mélenchon", "le pen", "zemmour", "gaza",
                "israël", "palestine", "guerre", "trump", "migrant", "immigration", "extrême-droite",
                "extrême droite", "extrême-gauche", "racisme", "haine", "syrie", "assad", "ukraine", "russie",
                "poutine", "iran", "afghanistan", "terroris", "attentat")


def get():
    raw = db.get_setting("theme_profile")
    p = copy.deepcopy(PRESETS["espace"])
    if raw:
        try:
            p.update(json.loads(raw))
        except Exception:
            pass
    return p


def save(p):
    clean = copy.deepcopy(BASE)
    for k, v in (p or {}).items():
        if k not in BASE:
            continue
        if isinstance(BASE[k], list):
            if isinstance(v, str):
                v = [x.strip() for x in v.replace("\n", ",").split(",")]
            v = [x for x in (v or []) if x] if k != "chaines" else [c for c in (v or []) if isinstance(c, dict) and c.get("name")]
            if k != "chaines":
                v = [str(x).strip() for x in v if str(x).strip()]
        elif isinstance(BASE[k], bool):
            v = bool(v) and v not in ("0", "false", "non")
        elif isinstance(BASE[k], int):
            try:
                v = int(float(v))
            except Exception:
                v = BASE[k]
        else:
            v = str(v or "").strip()
        clean[k] = v
    clean["par_jour"] = max(1, min(5, clean["par_jour"]))
    clean["parties_max"] = max(2, min(4, clean["parties_max"]))
    clean["duree_min"] = max(10, min(90, clean["duree_min"]))
    clean["duree_max"] = max(clean["duree_min"] + 10, min(180, clean["duree_max"]))
    for c in clean["chaines"]:
        c["name"] = str(c["name"]).strip()
        c["url"] = str(c.get("url") or "").strip()
        c["filtre"] = bool(c.get("filtre"))
    db.set_setting("theme_profile", json.dumps(clean, ensure_ascii=False))
    return clean


def angle(p=None):
    """Consigne éditoriale envoyée à Gemini pour choisir les moments, d'après le profil."""
    p = p or get()
    ex = " ; ".join(f"« {t} »" for t in p["exemples_titres"][:4])
    serie = (f"""- SÉRIE : quand une histoire est captivante, découpe-la en "parts" (2 à {p['parties_max']} parties qui se
  SUIVENT dans la vidéo), chacune coupée sur une phrase qui donne envie de voir la suite. Dans "parts", donne pour
  chaque partie [début, fin, "TITRE DE CETTE PARTIE"] : un titre DIFFÉRENT par partie. N'écris PAS « partie 1 » toi-même.
""" if p["series"] else "- Pas de série : chaque clip est une histoire complète, n'ajoute pas \"parts\".\n")
    return f"""Consigne éditoriale : clips pour un compte TikTok / Shorts / Reels, sur ce thème : {p['sujet']}.
- Le clip se comprend seul, commence directement sur l'idée forte (pas d'intro, pas de « salut à tous », pas de pub
  ni de sponsor) et coupe sur la chute ou juste avant la réponse.
{('- ' + p['consigne'] + chr(10)) if p['consigne'] else ''}{serie}- Titres : {p['titres'] or 'max 60 caractères, qui intriguent'}.{(' Exemples : ' + ex + '.') if ex else ''}
- "description" : une phrase courte qui pose le contexte et finit par une question au public.
- "hashtags" : 4 ou 5 sur le sujet, avec {p['hashtags']}.
- Exactitude : une citation entre guillemets est COPIÉE MOT POUR MOT.{' Aucune politique.' if p['sans_politique'] else ''}"""


# ---------------- IA ----------------
def _history():
    try:
        return json.loads(db.get_setting("theme_chat") or "[]")[-20:]
    except Exception:
        return []


def chat(message):
    import meta, pipeline
    if not pipeline.gemini_key():
        raise HTTPException(400, "Ajoute d'abord ta clé Gemini (start.bat ou Réglages).")
    p, hist = get(), _history()
    convo = "\n".join(f"{'Utilisateur' if h['role'] == 'user' else 'IA'} : {h['text']}" for h in hist[-8:])
    prompt = f"""Tu pilotes le clipping automatique d'un créateur de contenus courts (TikTok, Shorts, Reels) en français.
Un « profil de thème » dit quelles vidéos YouTube chercher et comment titrer les clips. Champs :
- name : nom court du thème ; sujet : description du thème (une phrase) ;
- recherches : 12 à 25 recherches YouTube en français (mots-clés ET noms de chaînes connues du thème) ;
- mots_cles : mots dont AU MOINS UN doit être dans le titre ou le nom de chaîne d'une vidéo trouvée par recherche
  (liste vide = pas de filtre ; mets-en 15 à 40, en minuscules, pour rester dans le thème) ;
- bonus : mots qui font passer une vidéo devant ; exclus : mots qui écartent une vidéo ;
- chaines : chaînes YouTube prises EN PRIORITÉ, [{{"name": "...", "url": "", "filtre": false}}] ; url vide = trouvée
  par son nom ; filtre true = n'en garder que les vidéos qui contiennent un mot_cle (chaîne qui parle de tout) ;
- series : true pour découper les histoires en « Partie 1/2/3 » ; parties_max : 2 à 4 ;
- titres : règles de style des titres ; exemples_titres : 2 à 4 exemples ; hashtags : hashtags toujours ajoutés ;
- consigne : ce que les clips doivent montrer ; par_jour : clips publiés par jour (1 à 5) ;
- vues_min : vues minimum d'une vidéo de la semaine (x3 pour le mois, x15 pour l'année) ;
- duree_min / duree_max : durée d'un clip en secondes ; sans_politique : écarter la politique.

Profil actuel :
{json.dumps(p, ensure_ascii=False)}

Conversation récente :
{convo or '(début)'}

Nouvelle demande de l'utilisateur : {message}

Modifie le profil pour répondre à la demande, et SEULEMENT ce que la demande touche (ex. « titres plus courts » :
change la longueur dans titres et raccourcis les exemples, garde le reste du style). Si la demande change de thème,
refais recherches, mots_cles, bonus, exclus, sujet, name, consigne, exemples et hashtags, et retire les chaînes qui ne
parlent pas du nouveau thème. « Prends surtout la chaîne X » : ajoute X en PREMIER dans chaines, garde les autres.
Si la demande est une simple question, ne change rien et réponds-y.
Réponds UNIQUEMENT en JSON : {{"reponse": "1 à 3 phrases en français, avec « tu », qui disent ce que tu as changé",
"profil": {{...profil complet...}}}}"""
    txt = meta.gemini_json(prompt, timeout=90)
    data = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    newp = save(dict(p, **(data.get("profil") or {})))
    reply = str(data.get("reponse") or "C'est fait.")
    hist += [{"role": "user", "text": message, "t": time.time()}, {"role": "ia", "text": reply, "t": time.time()}]
    db.set_setting("theme_chat", json.dumps(hist[-20:], ensure_ascii=False))
    return {"reponse": reply, "profil": newp, "historique": hist[-20:]}


# ---------------- aperçu des vidéos trouvées ----------------
_prev = {"busy": False, "msg": "", "videos": [], "at": 0, "theme": ""}


def _preview_run():
    import viral
    try:
        p = get()
        _prev.update(msg="Recherche en cours…", videos=[], theme=p["name"])
        vids = viral.discover(8, quick=True, status=_prev)
        _prev.update(videos=vids, at=time.time(), msg=f"{len(vids)} vidéo(s) trouvée(s)")
    except Exception as e:
        _prev.update(msg=f"Erreur : {e}")
    finally:
        _prev["busy"] = False


@router.get("/api/theme")
def theme_get():
    import viral
    return {"profil": get(), "presets": {k: v["name"] for k, v in PRESETS.items()}, "historique": _history(),
            "auto": viral.enabled(), "apercu": _prev, "etat": viral.viral_state()}


@router.post("/api/theme")
def theme_save(body: dict):
    return {"profil": save(body.get("profil") or body)}


@router.post("/api/theme/preset")
def theme_preset(body: dict):
    k = body.get("key")
    if k not in PRESETS:
        raise HTTPException(404, "Thème inconnu")
    db.set_setting("theme_chat", "[]")
    return {"profil": save(PRESETS[k])}


@router.post("/api/theme/chat")
def theme_chat(body: dict):
    msg = str(body.get("message") or "").strip()
    if not msg:
        raise HTTPException(400, "Message vide")
    try:
        return chat(msg)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"L'IA n'a pas pu répondre : {str(e)[:160]}")


@router.post("/api/theme/chat/clear")
def theme_chat_clear():
    db.set_setting("theme_chat", "[]")
    return {"ok": True}


@router.post("/api/theme/apercu")
def theme_preview():
    if not _prev["busy"]:
        _prev["busy"] = True
        threading.Thread(target=_preview_run, daemon=True).start()
    return _prev


@router.post("/api/theme/auto")
def theme_auto(body: dict):
    db.set_setting("viral_off", "0" if body.get("on") else "1")
    return {"auto": body.get("on")}
