"""Tendances : suit une liste de chaînes YouTube et classe leurs vidéos récentes par vitesse de vues.
Aucune clé API : liste de l'onglet « Vidéos » via yt-dlp (titres FR + dates approximatives),
dates exactes des vidéos les plus récentes via le flux RSS public de la chaîne.
Recherche « libres de droits » : vidéos sous licence Creative Commons (republication autorisée)."""
import calendar, json, re, threading, time, urllib.parse, urllib.request

import db

# chaînes suivies au départ (top des vidéos les plus vues en France, sept.-nov. 2026)
SEED = ["@Amixem", "@Mastu", "@Inoxtag", "@Squeezie", "@Joyca", "@Gotaga", "@MaximeBiaggi",
        "@SylvainLyve", "@McFlyetCarlito", "@limmigreparisien", "@Michou", "@TiboInShape", "@HugoDecrypte"]
RIGHTS = {"unknown": "Droits à vérifier", "authorized": "Clipping autorisé", "own": "Ma chaîne / client"}
CC_TOPICS = ["podcast français", "interview", "débat", "conférence", "humour", "histoire vraie"]
REFRESH = 3 * 3600          # relevé automatique toutes les 3 h
WINDOW_DAYS = 60            # vidéos des 2 derniers mois
CC_FILTER = "EgIwAQ%3D%3D"  # filtre « Creative Commons » de la recherche YouTube
NICHE_FILTER = "CAMSAggE"   # recherche YouTube : mis en ligne ce mois-ci, triée par nombre de vues
# niches proposées : nom -> recherches YouTube (en français)
NICHES = {
    "True crime / faits divers": ["affaire criminelle documentaire", "faits divers enquête"],
    "Histoires vraies": ["histoire vraie incroyable", "il raconte son histoire"],
    "Mystères / paranormal": ["mystère inexpliqué", "paranormal enquête"],
    "Business / entrepreneuriat": ["entrepreneur interview", "business histoire entreprise"],
    "Argent / finance perso": ["investir argent conseils", "finance personnelle"],
    "Immobilier": ["investissement immobilier"],
    "Développement perso / motivation": ["développement personnel", "motivation discours"],
    "Psychologie / couple": ["psychologie relations", "couple séduction conseils"],
    "Muscu / fitness": ["musculation conseils", "transformation physique"],
    "Nutrition / santé": ["nutrition santé médecin", "alimentation conseils santé"],
    "Sciences / espace": ["vulgarisation scientifique", "espace univers documentaire"],
    "Histoire": ["histoire documentaire", "seconde guerre mondiale récit"],
    "Géopolitique": ["géopolitique analyse"],
    "Football": ["football débat", "football analyse"],
    "MMA / boxe": ["MMA interview combattant", "boxe combat analyse"],
    "Gaming": ["jeu vidéo histoire", "gaming fr"],
    "Tech / IA": ["intelligence artificielle", "tech nouveauté"],
    "Cuisine": ["recette facile", "cuisine chef"],
    "Voyage / expatriation": ["vivre à l'étranger", "voyage documentaire"],
    "Automobile": ["voiture essai", "automobile histoire"],
    "Religion / spiritualité": ["spiritualité témoignage"],
    "Humour / stand-up": ["stand up spectacle", "sketch humour"],
}
DEFAULT_NICHES = ["True crime / faits divers", "Histoires vraies", "Business / entrepreneuriat", "Psychologie / couple"]

_lock = threading.Lock()
_busy = {"on": False, "msg": "", "done": 0, "total": 0}


def init():
    with db.conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS trend_channels(
          id TEXT PRIMARY KEY, handle TEXT, name TEXT, followers INTEGER, rights TEXT DEFAULT 'unknown',
          added_at REAL, fetched_at REAL, error TEXT);
        CREATE TABLE IF NOT EXISTS trend_videos(
          id TEXT PRIMARY KEY, channel_id TEXT, title TEXT, duration INTEGER, published REAL, exact INTEGER DEFAULT 0,
          views INTEGER, views_prev INTEGER, prev_at REAL, thumb TEXT, license TEXT, topic TEXT,
          first_seen REAL, updated_at REAL);""")
        cols = {r[1] for r in c.execute("PRAGMA table_info(trend_videos)")}
        for col in ("niche", "channel_name"):  # vidéos trouvées par niche (chaîne pas forcément suivie)
            if col not in cols:
                c.execute(f"ALTER TABLE trend_videos ADD COLUMN {col} TEXT")


def _ydl_list(url, n, lang_fr):
    import yt_dlp
    args = {"youtube": {"lang": ["fr"]}} if lang_fr else {"youtubetab": {"approximate_date": [""]}}
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "playlistend": n,
            "skip_download": True, "extractor_args": args}
    with yt_dlp.YoutubeDL(opts) as y:
        return y.extract_info(url, download=False)


def _thumb(e):
    th = [t for t in (e.get("thumbnails") or []) if t.get("url")]
    return th[-1]["url"] if th else f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg"


def _rss_dates(channel_id):
    """{video_id: (timestamp exact, vues exactes)} pour les ~15 dernières publications."""
    try:
        x = urllib.request.urlopen(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}",
                                   timeout=20).read().decode("utf-8", "ignore")
    except Exception:
        return {}
    out = {}
    for entry in x.split("<entry>")[1:]:
        vid = re.search(r"<yt:videoId>([^<]+)", entry)
        pub = re.search(r"<published>([^<]+)", entry)
        views = re.search(r'<media:statistics views="(\d+)"', entry)
        if vid and pub:
            ts = calendar.timegm(time.strptime(pub.group(1)[:19], "%Y-%m-%dT%H:%M:%S"))  # date UTC
            out[vid.group(1)] = (ts, int(views.group(1)) if views else None)
    return out


def _save_video(cid, vid, title, duration, published, exact, views, thumb, license=None, topic=None, niche=None, cname=None):
    now = time.time()
    old = db.q("SELECT * FROM trend_videos WHERE id=?", (vid,), one=True)
    if old:
        prev, prev_at = old["views_prev"], old["prev_at"]
        if views is not None and (not prev_at or now - prev_at >= 20 * 3600):  # point de comparaison ~1 fois par jour
            prev, prev_at = old["views"], old["updated_at"]
        if old["exact"] and not exact:
            published, exact = old["published"], 1
        db.x("""UPDATE trend_videos SET title=?, duration=?, published=?, exact=?, views=COALESCE(?, views),
                views_prev=?, prev_at=?, thumb=?, updated_at=?, niche=COALESCE(?, niche),
                channel_name=COALESCE(?, channel_name) WHERE id=?""",
             (title, duration, published, exact, views, prev, prev_at, thumb, now, niche, cname, vid))
    else:
        db.x("""INSERT INTO trend_videos(id,channel_id,title,duration,published,exact,views,thumb,license,topic,
                first_seen,updated_at,niche,channel_name) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             (vid, cid, title, duration, published, exact, views, thumb, license, topic, now, now, niche, cname))


def active_niches():
    """[{"name", "queries"}] : niches choisies (catalogue ou perso)."""
    raw = json.loads(db.get_setting("trend_niches") or "null")
    if raw is None:
        raw = [{"name": n} for n in DEFAULT_NICHES]
    out = []
    for n in raw:
        qs = n.get("queries") or NICHES.get(n.get("name")) or [n.get("name")]
        if n.get("name"):
            out.append({"name": n["name"], "queries": [q for q in qs if q][:3], "custom": n["name"] not in NICHES})
    return out


def search_niche(name, queries, n=20):
    """Vidéos longues mises en ligne ce mois-ci sur une niche, les plus vues d'abord."""
    for q in queries:
        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(q)}&sp={NICHE_FILTER}"
        fr = _ydl_list(url, n, True)          # titres en français
        en = {e["id"]: e for e in (_ydl_list(url, n, False).get("entries") or []) if e.get("id")}  # vues + dates
        for e in fr.get("entries") or []:
            vid = e.get("id")
            if not vid or (e.get("duration") or 0) < 240 or vid not in en:
                continue
            x = en[vid]
            _save_video(e.get("channel_id") or "", vid, e.get("title") or "", int(e.get("duration") or 0),
                        x.get("timestamp"), 0, x.get("view_count"), _thumb(e), niche=name,
                        cname=e.get("channel") or e.get("uploader"))


def channel_url(handle_or_id):
    h = handle_or_id.strip()
    m = re.search(r"youtube\.com/((?:@|channel/|c/|user/)[^/?#\s]+)", h)
    if m:
        h = m.group(1)
    if h.startswith("UC") and len(h) == 24:
        h = "channel/" + h
    if not re.match(r"^(@|channel/|c/|user/)", h):
        h = "@" + h.lstrip("@")
    return "https://www.youtube.com/" + urllib.parse.quote(h, safe="@/") + "/videos"


def find_channel(name):
    """Identifiant de la chaîne la plus pertinente pour un nom (recherche YouTube filtrée sur les chaînes)."""
    q = urllib.parse.quote(re.sub(r"^@|^https?://\S+/@?", "", name.strip()))
    info = _ydl_list(f"https://www.youtube.com/results?search_query={q}&sp=EgIQAg%3D%3D", 3, True)
    for e in info.get("entries") or []:
        cid = e.get("channel_id") or (e.get("id") if str(e.get("id", "")).startswith("UC") else None)
        if cid:
            return cid
    return None


def refresh_channel(handle, rights=None):
    """Relève les 30 dernières vidéos longues d'une chaîne. Renvoie l'id de la chaîne."""
    url = channel_url(handle)
    try:
        fr = _ydl_list(url, 30, True)
    except Exception:
        cid = find_channel(handle)  # @nom inexact : on cherche la chaîne par son nom
        if not cid:
            raise
        url = channel_url(cid)
        fr = _ydl_list(url, 30, True)
    cid = fr.get("channel_id")
    if not cid:
        raise RuntimeError("Chaîne introuvable.")
    # 2e passage sans le français : dates approximatives et vues bien lues (« 1,2 M » est mal compris en français)
    en = _ydl_list(url, 30, False)
    dates = {e["id"]: e.get("timestamp") for e in en.get("entries") or [] if e.get("id")}
    en_views = {e["id"]: e.get("view_count") for e in en.get("entries") or [] if e.get("id")}
    exact = _rss_dates(cid)
    now = time.time()
    if not db.q("SELECT id FROM trend_channels WHERE id=?", (cid,), one=True):
        db.x("INSERT INTO trend_channels(id,handle,name,rights,added_at) VALUES(?,?,?,?,?)",
             (cid, handle, fr.get("channel"), rights or "unknown", now))
    db.update("trend_channels", cid, name=fr.get("channel") or handle, followers=fr.get("channel_follower_count"),
              fetched_at=now, error=None)
    for e in fr.get("entries") or []:
        vid = e.get("id")
        if not vid or (e.get("duration") or 0) < 180:  # pas les Shorts ni les vidéos de moins de 3 min
            continue
        ts, ex = (exact[vid][0], 1) if vid in exact else (dates.get(vid), 0)
        if ts and now - ts > (WINDOW_DAYS + 10) * 86400:
            continue
        views = (exact.get(vid) or (None, None))[1] or en_views.get(vid)
        _save_video(cid, vid, e.get("title") or "", int(e.get("duration") or 0), ts, ex, views, _thumb(e))
    return cid


def search_cc(topic, n=20):
    """Vidéos sous licence Creative Commons sur un sujet, les plus vues d'abord."""
    q = urllib.parse.quote(topic)
    url = f"https://www.youtube.com/results?search_query={q}&sp={CC_FILTER}"
    info = _ydl_list(url, n, True)
    en = _ydl_list(url, n, False)  # vues bien lues
    en_views = {e["id"]: e.get("view_count") for e in en.get("entries") or [] if e.get("id")}
    for e in info.get("entries") or []:
        if not e.get("id") or (e.get("duration") or 0) < 300:
            continue
        cid = e.get("channel_id") or ""
        _save_video(cid, e["id"], e.get("title") or "", int(e.get("duration") or 0), None, 0, en_views.get(e["id"]),
                    _thumb(e), license="cc", topic=topic)
        if cid and not db.q("SELECT id FROM trend_channels WHERE id=?", (cid,), one=True):
            db.x("INSERT INTO trend_channels(id,handle,name,rights,added_at) VALUES(?,?,?,?,?)",
                 (cid, cid, e.get("channel") or e.get("uploader") or "", "cc", time.time()))


def refresh_all():
    with _lock:
        if _busy["on"]:
            return
        _busy.update(on=True, done=0)
    try:
        chans = db.q("SELECT id, handle, name, rights FROM trend_channels WHERE rights != 'cc' ORDER BY added_at")
        topics = json.loads(db.get_setting("trend_cc_topics") or "null") or CC_TOPICS
        niches = active_niches()
        _busy["total"] = len(chans) + len(topics) + len(niches)
        for ch in chans:
            _busy["msg"] = ch["name"] or ch["handle"]
            try:
                cid = refresh_channel(ch["handle"] if str(ch["handle"]).startswith("@") else ch["id"], ch["rights"])
                if cid != ch["id"]:  # chaîne ajoutée par son @nom : on garde la ligne au vrai identifiant
                    db.update("trend_channels", cid, rights=ch["rights"])
                    db.x("DELETE FROM trend_channels WHERE id=?", (ch["id"],))
            except Exception as e:
                db.update("trend_channels", ch["id"], error=str(e)[:200], fetched_at=time.time())
            _busy["done"] += 1
        for t in topics:
            _busy["msg"] = f"Libres de droits : {t}"
            try:
                search_cc(t)
            except Exception as e:
                print("tendances CC:", e)
            _busy["done"] += 1
        for n in niches:
            _busy["msg"] = f"Niche : {n['name']}"
            try:
                search_niche(n["name"], n["queries"])
            except Exception as e:
                print("tendances niche:", e)
            _busy["done"] += 1
        db.x("DELETE FROM trend_videos WHERE license IS NULL AND published < ?", (time.time() - (WINDOW_DAYS + 30) * 86400,))
        db.set_setting("trend_last", str(time.time()))
    finally:
        _busy.update(on=False, msg="")


def refresh_niches(names):
    """Relève tout de suite les niches qu'on vient d'ajouter (sans attendre le relevé des 3 h)."""
    with _lock:
        if _busy["on"]:
            return
        _busy.update(on=True, done=0)
    try:
        todo = [n for n in active_niches() if n["name"] in names]
        _busy["total"] = len(todo)
        for n in todo:
            _busy["msg"] = f"Niche : {n['name']}"
            try:
                search_niche(n["name"], n["queries"])
            except Exception as e:
                print("tendances niche:", e)
            _busy["done"] += 1
    finally:
        _busy.update(on=False, msg="")


def refresh_async():
    threading.Thread(target=refresh_all, daemon=True).start()


def seed_if_empty():
    if not db.q("SELECT id FROM trend_channels LIMIT 1", one=True) and not db.get_setting("trend_seeded"):
        db.set_setting("trend_seeded", "1")
        for h in SEED:  # ajoutées à la volée au premier relevé
            db.x("INSERT OR IGNORE INTO trend_channels(id,handle,name,rights,added_at) VALUES(?,?,?,?,?)",
                 (h, h, h.lstrip("@"), "unknown", time.time()))


def tick():
    """Appelé par le planificateur : relevé toutes les 3 h, jamais pendant un traitement de vidéo."""
    last = float(db.get_setting("trend_last") or 0)
    if time.time() - last >= REFRESH and not _busy["on"]:
        if not db.q("SELECT id FROM sources WHERE status='running' LIMIT 1", one=True):
            refresh_async()


def status():
    return dict(_busy, last=float(db.get_setting("trend_last") or 0))


def ranked(kind="all", days=WINDOW_DAYS, channel="", niche=""):
    """Vidéos classées par vues/jour depuis leur sortie (ou progression sur 24 h si connue)."""
    now = time.time()
    rows = db.q("""SELECT v.*, COALESCE(c.name, v.channel_name) channel, c.rights, c.followers FROM trend_videos v
                   LEFT JOIN trend_channels c ON c.id=v.channel_id""")
    out = []
    for r in rows:
        if kind == "cc" and r["license"] != "cc":
            continue
        if kind != "cc" and r["license"] == "cc":
            continue
        if kind == "niche" and (not r["niche"] or (niche and r["niche"] != niche)):
            continue
        if kind == "all" and r["rights"] in (None, "cc"):  # onglet « Chaînes suivies » : seulement les chaînes suivies
            continue
        if channel and r["channel_id"] != channel:
            continue
        if r["license"] != "cc" and (not r["published"] or now - r["published"] > days * 86400):
            continue
        age = max((now - r["published"]) / 86400, 0.5) if r["published"] else None
        r["per_day"] = round((r["views"] or 0) / age) if age else None
        r["growth"] = None
        if r["views_prev"] is not None and r["prev_at"] and r["views"] is not None:
            span = max((r["updated_at"] - r["prev_at"]) / 86400, 0.2)
            r["growth"] = round((r["views"] - r["views_prev"]) / span)
        r["importable"] = r["license"] == "cc" or r["rights"] in ("authorized", "own")
        r["followed"] = r["rights"] not in (None, "cc")
        r["url"] = f"https://www.youtube.com/watch?v={r['id']}"
        out.append(r)
    key = (lambda r: -(r["views"] or 0)) if kind == "cc" else (lambda r: -(r["per_day"] or 0))
    return sorted(out, key=key)
