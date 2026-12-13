"""Suivi des tendances du thème (GTA 6) et analyse de nos propres posts TikTok, pour faire des clips qui percent.

1. Tendances (toutes les 2 h, 8 h-23 h) : les clips Twitch du jeu qui prennent le plus de vues par heure et les
   vidéos YouTube les plus vues du jour → Gemini en tire les SUJETS qui montent (police, Lucia, bugs, carte…),
   les formats de titres qui marchent et ce qui s'essouffle.
2. Nos posts (vues lues dans TikTok Studio par l'extension, setting tt_post_stats) : vues médianes par sujet,
   heure, créateur et style de titre (question, emoji, longueur), meilleurs et pires titres.
3. Adaptation automatique :
   - trend_factor(titre) : les vidéos / clips Twitch sur un sujet qui monte (et qui marche chez nous) passent devant
     (choix des vidéos du jour et des clips flash) ;
   - hint() : ajouté à la consigne Gemini (choix des moments + titres) : sujets du moment, formats qui marchent,
     nos meilleurs / pires titres comme exemples.
4. Bilan chaque soir à 22 h sur le téléphone ; tout est visible dans /api/gta/insights."""
import json, re, statistics, threading, time
from datetime import date, datetime

from fastapi import APIRouter

import db, notify

router = APIRouter()
SCAN_EVERY = 2 * 3600
_state = {"busy": False, "at": 0.0}


def _load(key, default):
    try:
        return json.loads(db.get_setting(key) or "") or default
    except Exception:
        return default


def trends():
    return _load("gta_trends", {})


def insights():
    return _load("gta_insights", {})


# ---------------- 1. Tendances du marché ----------------
def _market():
    """Ce qui marche en ce moment ailleurs : clips Twitch (vues / heure) et vidéos YouTube les plus vues du jour."""
    import yt_dlp, autoclips
    t = autoclips.theme() or autoclips.GTA_THEME
    now, out = time.time(), []
    try:
        for c in autoclips.theme_twitch_clips("LAST_DAY", n=80):
            try:
                age = max((now - datetime.fromisoformat(c["created"].replace("Z", "+00:00")).timestamp()) / 3600, 0.5)
            except ValueError:
                age = 12
            out.append({"src": "Twitch", "title": c["title"], "who": c["display"], "views": c["views"],
                        "vph": round(c["views"] / age)})
    except Exception as e:
        print("tendances Twitch:", e)
    ydl = {"quiet": True, "extract_flat": True, "skip_download": True, "playlistend": 20}
    for q in (t.get("queries_world") or [])[:3] + (t.get("queries") or [])[:2]:
        try:  # plus vues, publiées aujourd'hui
            with yt_dlp.YoutubeDL(ydl) as y:
                r = y.extract_info(f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}&sp=CAMSBAgCEAE",
                                   download=False)
            for e in r.get("entries") or []:
                if autoclips._theme_match(e.get("title")) and not any(x["title"] == e.get("title") for x in out):
                    out.append({"src": "YouTube", "title": e.get("title") or "", "who": e.get("channel") or "",
                                "views": e.get("view_count") or 0, "vph": round((e.get("view_count") or 0) / 12)})
        except Exception as e:
            print("tendances YouTube:", q, e)
    return sorted(out, key=lambda x: -x["vph"])[:70]


def scan():
    """Relevé des tendances + analyse de nos posts, rangés dans les réglages gta_trends / gta_insights."""
    import autoclips, meta
    t = autoclips.theme() or autoclips.GTA_THEME
    market = _market()
    if len(market) >= 8:
        lines = "\n".join(f"- [{m['src']}] {m['vph']} vues/h, {m['views']} vues — {m['who']} : {m['title'][:110]}"
                          for m in market)
        prev = ", ".join(s["sujet"] for s in (trends().get("sujets") or [])[:8]) or "aucun"
        prompt = f"""Tu analyses les tendances de contenus courts (TikTok / Shorts) sur {t['name']}, sorti cette semaine.
Voici les clips Twitch et vidéos YouTube du jeu qui prennent le plus de vues en ce moment (vues par heure) :
{lines}

Sujets relevés au passage précédent : {prev}.
Réponds en JSON :
{{"sujets": [{{"sujet": "nom court en français", "mots": ["5 à 10 mots-clés en minuscules, français ET anglais, qu'on
retrouve dans les titres, ex. police, cops, wanted, étoiles"], "poids": 1-10 (force de la tendance maintenant),
"evolution": "monte" | "stable" | "baisse", "angle": "quel moment de clip choisir sur ce sujet"}}] (5 à 10 sujets,
du plus fort au moins fort),
 "formats": ["3 à 5 formules de titres courts EN FRANÇAIS, écrites comme un jeune de 16-20 ans sur TikTok (mots
comme dinguerie, c'est chaud, cramé, wesh, en PLS, j'suis mort ; jamais « révélé », « incroyable », « tout savoir »),
ex. « Il vole une voiture de flic, la dinguerie 💀 »"],
 "a_eviter": ["2 ou 3 sujets ou formats saturés / qui s'essoufflent"],
 "resume": "2 phrases en français : ce qui perce en ce moment et pourquoi"}}"""
        try:
            data = json.loads(meta.gemini_json(prompt))
            data.update(at=time.time(), top=market[:15])
            for s in data.get("sujets") or []:
                s["mots"] = [str(w).lower().strip() for w in s.get("mots") or [] if len(str(w).strip()) >= 3][:12]
            db.set_setting("gta_trends", json.dumps(data, ensure_ascii=False))
        except Exception as e:
            print("tendances Gemini:", e)
    analyze()


# ---------------- 2. Nos posts ----------------
EMOJI = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")


def _topics_of(title):
    t = (title or "").lower()
    return [s["sujet"] for s in trends().get("sujets") or [] if any(w in t for w in s.get("mots") or [])]


def analyze():
    """Vues médianes de nos posts TikTok du thème par sujet, heure, créateur et style de titre."""
    import autoclips
    t = autoclips.theme() or autoclips.GTA_THEME
    start = datetime.fromisoformat(t["start"]).timestamp()
    posts = [p for p in _load("tt_post_stats", {}).values()
             if p.get("views") is not None and (p.get("when") or 0) >= start and autoclips._theme_match(p.get("title"))]
    res = {"at": time.time(), "n": len(posts)}
    if not posts:
        db.set_setting("gta_insights", json.dumps(res, ensure_ascii=False))
        return res
    med = statistics.median(p["views"] for p in posts) or 1
    res["median"] = med

    def groups(keyf, min_n=2):
        g = {}
        for p in posts:
            for k in keyf(p):
                if k:
                    g.setdefault(k, []).append(p["views"])
        return sorted(({"k": k, "n": len(v), "median": statistics.median(v), "x": round(statistics.median(v) / med, 2)}
                       for k, v in g.items() if len(v) >= min_n), key=lambda r: -r["x"])

    res["sujets"] = groups(lambda p: _topics_of(p["title"]))
    res["heures"] = groups(lambda p: [f"{datetime.fromtimestamp(p['when']).hour} h"])
    res["createurs"] = groups(lambda p: [p.get("creator") or ""])
    res["style"] = groups(lambda p: ["question" if "?" in p["title"] else "sans question",
                                     "emoji" if EMOJI.search(p["title"]) else "sans emoji",
                                     "titre court" if len(p["title"]) < 45 else "titre long"])
    eng = [p for p in posts if p.get("likes") is not None and p["views"] >= 200]
    if eng:
        res["likes_pct"] = round(100 * sum(p["likes"] for p in eng) / sum(p["views"] for p in eng), 1)
    by = sorted(posts, key=lambda p: -p["views"])
    res["meilleurs"] = [{"title": p["title"], "views": p["views"]} for p in by[:5]]
    res["pires"] = [{"title": p["title"], "views": p["views"]} for p in by[-3:]] if len(by) >= 8 else []
    db.set_setting("gta_insights", json.dumps(res, ensure_ascii=False))
    return res


# ---------------- 3. Adaptation ----------------
def trend_factor(title):
    """× 1 à 1,7 : le titre parle d'un sujet qui monte (encore plus s'il marche aussi sur notre TikTok)."""
    tr = trends()
    if not tr or time.time() - float(tr.get("at") or 0) > 12 * 3600:
        return 1.0  # relevé trop vieux : on ne s'y fie plus
    low = (title or "").lower()
    ours = {r["k"]: r["x"] for r in insights().get("sujets") or [] if r["n"] >= 3}
    f = 1.0
    for s in tr.get("sujets") or []:
        if any(w in low for w in s.get("mots") or []):
            boost = 0.05 * float(s.get("poids") or 5) * (0.5 if s.get("evolution") == "baisse" else 1)
            f = max(f, 1 + boost * max(0.6, min(1.6, ours.get(s["sujet"], 1.0))))
    return round(min(f, 1.7), 2)


def hint():
    """Texte ajouté à la consigne Gemini des vidéos du thème (choix des moments et des titres)."""
    tr, ins = trends(), insights()
    out = []
    if tr and time.time() - float(tr.get("at") or 0) < 12 * 3600:
        suj = [f"{s['sujet']} ({s.get('evolution', '')}) : {s.get('angle', '')}" for s in (tr.get("sujets") or [])[:6]]
        if suj:
            out.append("Sujets qui percent en ce moment (choisis en priorité ces moments-là s'il y en a) :\n- " + "\n- ".join(suj))
        if tr.get("formats"):
            out.append("Formats de titres qui marchent en ce moment : " + " / ".join(tr["formats"][:5]))
        if tr.get("a_eviter"):
            out.append("Sujets / formats saturés à éviter : " + ", ".join(tr["a_eviter"][:3]))
    if ins.get("n", 0) >= 6:
        if ins.get("meilleurs"):
            out.append("Nos titres qui ont fait le plus de vues (inspire-toi du style, sans copier) : "
                       + " | ".join(f"« {p['title'][:60]} » ({p['views']} vues)" for p in ins["meilleurs"][:4]))
        if ins.get("pires"):
            out.append("Nos titres qui ont fait le moins de vues (évite ce style) : "
                       + " | ".join(f"« {p['title'][:60]} »" for p in ins["pires"]))
        st = {r["k"]: r["x"] for r in ins.get("style") or []}
        if st.get("titre court", 1) > 1.2 * st.get("titre long", 1):
            out.append("Chez nous, les titres courts (moins de 45 caractères) marchent mieux.")
    return ("\n" + "\n".join(out)) if out else ""


# ---------------- 4. Bilan du soir ----------------
def report():
    tr, ins = trends(), insights()
    lines = []
    if tr.get("resume"):
        lines.append(tr["resume"])
    if tr.get("sujets"):
        lines.append("Sujets qui montent : " + ", ".join(f"{s['sujet']} {'↗' if s.get('evolution') == 'monte' else '↘' if s.get('evolution') == 'baisse' else '→'}"
                                                     for s in tr["sujets"][:5]))
    if ins.get("n"):
        lines.append(f"Nos posts : {ins['n']} relevés, {int(ins.get('median') or 0)} vues en médiane"
                     + (f", {ins['likes_pct']} % de likes" if ins.get("likes_pct") else "") + ".")
        if ins.get("meilleurs"):
            b = ins["meilleurs"][0]
            lines.append(f"Meilleur : « {b['title'][:60]} » ({b['views']} vues).")
        for lab, key in (("Meilleur sujet", "sujets"), ("Meilleure heure", "heures"), ("Meilleur créateur", "createurs")):
            r = (ins.get(key) or [None])[0]
            if r and r["n"] >= 2:
                lines.append(f"{lab} : {r['k']} (× {r['x']} la médiane, {r['n']} posts).")
    else:
        lines.append("Pas encore de vues relevées dans TikTok Studio (premier relevé dans la journée).")
    return f"Analyse {datetime.now():%d/%m} : ce qui perce sur GTA 6", "\n".join(lines)


def tick():
    """Appelé par le pilote des clips (toutes les minutes environ)."""
    import autoclips
    if not autoclips.theme():
        return
    now = time.time()
    h = datetime.now().hour
    if 8 <= h < 23 and not _state["busy"] and now - float(trends().get("at") or 0) > SCAN_EVERY \
            and now - _state["at"] > 30 * 60:
        _state.update(busy=True, at=now)

        def go():
            try:
                scan()
            except Exception as e:
                print("tendances:", e)
            finally:
                _state["busy"] = False
        threading.Thread(target=go, daemon=True).start()
    today = date.today().isoformat()
    if h >= 22 and db.get_setting("gta_report_day") != today and trends():
        db.set_setting("gta_report_day", today)
        title, body = report()
        notify.send("trend", title, body, "#/publications", "chart_with_upwards_trend", force=True)


@router.get("/api/gta/insights")
def view():
    title, body = report()
    return {"title": title, "report": body, "trends": trends(), "insights": insights()}


@router.post("/api/gta/insights/run")
def run_now():
    if _state["busy"]:
        return {"busy": True}
    _state.update(busy=True, at=time.time())
    try:
        scan()
    finally:
        _state["busy"] = False
    return view()
