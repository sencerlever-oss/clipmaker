"""Connexion OAuth, publication et statistiques YouTube / TikTok (API officielles)."""
import json, os, re, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

import db

JOBS_DIR = Path(__file__).parent / "jobs"


class PlatformError(Exception):
    pass


def http(method, url, data=None, headers=None, form=False, raw=None, timeout=60):
    headers = dict(headers or {})
    body = raw
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        else:
            body = json.dumps(data).encode()
            headers.setdefault("Content-Type", "application/json; charset=UTF-8")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = r.read().decode() or "{}"
            return json.loads(txt) if txt.strip().startswith(("{", "[")) else {}, dict(r.headers)
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="ignore")
        try:
            j = json.loads(msg)
            msg = (j.get("error", {}) or {}).get("message") if isinstance(j.get("error"), dict) else j.get("error_description") or msg
        except Exception:
            pass
        raise PlatformError(f"{e.code} {str(msg)[:300]}")


def base_url():
    return db.get_setting("public_url", "http://127.0.0.1:8000").rstrip("/")


def redirect_uri(platform):
    if platform == "youtube":
        # l'app Google n'autorise que l'adresse locale ; public_url (Tailscale, pour Meta) donnait redirect_uri_mismatch
        base = db.get_setting("yt_redirect_base", "http://127.0.0.1:8000").rstrip("/")
        return f"{base}/oauth/youtube/callback"
    return f"{base_url()}/oauth/{platform}/callback"


NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "facebook": "Facebook"}


def handlers(platform):
    """(envoi, relevé des stats) pour une plateforme."""
    import meta_api
    return {"youtube": (yt_upload, yt_sync), "tiktok": (tt_upload, tt_sync),
            "instagram": (meta_api.ig_upload, meta_api.ig_sync), "facebook": (meta_api.fb_upload, meta_api.fb_sync)}[platform]


def configured(platform):
    if platform in ("meta", "instagram", "facebook"):
        return bool(db.get_setting("meta_app_id") and db.get_setting("meta_app_secret"))
    if platform == "youtube":
        return bool(db.get_setting("google_client_id") and db.get_setting("google_client_secret"))
    return bool(db.get_setting("tiktok_client_key") and db.get_setting("tiktok_client_secret"))


# ================= YouTube =================
YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
             "https://www.googleapis.com/auth/youtube.readonly",
             # 25/11 : pour retirer un Short programmé dont la note est sous 8 (videos.delete)
             "https://www.googleapis.com/auth/youtube"]


def yt_auth_url(state):
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": db.get_setting("google_client_id"), "redirect_uri": redirect_uri("youtube"),
        "response_type": "code", "scope": " ".join(YT_SCOPES), "access_type": "offline",
        "prompt": "consent select_account", "include_granted_scopes": "true", "state": state})


def yt_callback(code):
    tok, _ = http("POST", "https://oauth2.googleapis.com/token", {
        "code": code, "client_id": db.get_setting("google_client_id"),
        "client_secret": db.get_setting("google_client_secret"),
        "redirect_uri": redirect_uri("youtube"), "grant_type": "authorization_code"}, form=True)
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    ch, _ = http("GET", "https://www.googleapis.com/youtube/v3/channels?part=snippet,statistics&mine=true",
                 headers={"Authorization": f"Bearer {tok['access_token']}"})
    if not ch.get("items"):
        raise PlatformError("Ce compte Google n'a pas de chaîne YouTube.")
    c = ch["items"][0]
    return upsert_account("youtube", c["id"], c["snippet"]["title"], c["snippet"].get("customUrl", ""),
                          c["snippet"]["thumbnails"]["default"]["url"],
                          int(c["statistics"].get("subscriberCount", 0) or 0), tok)


def yt_token(acc):
    tok = json.loads(acc["token"])
    if time.time() > tok.get("expires_at", 0):
        new, _ = http("POST", "https://oauth2.googleapis.com/token", {
            "client_id": db.get_setting("google_client_id"),
            "client_secret": db.get_setting("google_client_secret"),
            "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}, form=True)
        tok.update(access_token=new["access_token"], expires_at=time.time() + new.get("expires_in", 3600) - 60)
        db.update("accounts", acc["id"], token=db.dumps(tok))
    return tok["access_token"]


def yt_upload(acc, clip, pub):
    token = yt_token(acc)
    path = JOBS_DIR / clip["source_id"] / clip["file"]
    import extras
    desc = extras.caption(clip, title=False, tags_extra="#Shorts")  # description, « Source : … », hashtags
    meta = {"snippet": {"title": clip["title"][:100], "description": desc[:4900], "categoryId": "22"},
            "status": {"privacyStatus": pub.get("privacy") or "public", "selfDeclaredMadeForKids": False}}
    at = pub.get("scheduled_at") if pub.get("mode") == "youtube_at" else None
    if at and at > time.time() + 60:
        # sortie programmée par YouTube lui-même : privée jusqu'à l'heure, puis publique automatiquement
        from datetime import datetime, timezone
        meta["status"].update(privacyStatus="private",
                              publishAt=datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    _, h = http("POST", "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                meta, headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Type": "video/mp4",
                               "X-Upload-Content-Length": str(path.stat().st_size)})
    loc = h.get("Location") or h.get("location")
    res, _ = http("PUT", loc, raw=path.read_bytes(), headers={"Authorization": f"Bearer {token}",
                                                             "Content-Type": "video/mp4"}, timeout=600)
    vid = res["id"]
    out = {"status": "published", "remote_id": vid, "url": f"https://youtube.com/shorts/{vid}"}
    if "publishAt" in meta["status"]:
        ok = bool((res.get("status") or {}).get("publishAt"))
        # pas de nouvel essai automatique ici : la vidéo existe déjà (en privé) sur la chaîne
        out.update(published_at=at, note="Programmé sur YouTube" if ok
                   else "Envoyé en privé (heure de sortie refusée, à régler dans YouTube Studio)")
    return out


def yt_sync(acc):
    token = yt_token(acc)
    ch, _ = http("GET", "https://www.googleapis.com/youtube/v3/channels?part=statistics&mine=true",
                 headers={"Authorization": f"Bearer {token}"})
    if ch.get("items"):
        db.update("accounts", acc["id"], followers=int(ch["items"][0]["statistics"].get("subscriberCount", 0) or 0))
    pubs = db.q("SELECT * FROM publications WHERE account_id=? AND remote_id IS NOT NULL", (acc["id"],))
    for i in range(0, len(pubs), 50):
        chunk = pubs[i:i + 50]
        ids = ",".join(p["remote_id"] for p in chunk)
        r, _ = http("GET", f"https://www.googleapis.com/youtube/v3/videos?part=statistics&id={ids}",
                    headers={"Authorization": f"Bearer {token}"})
        by = {v["id"]: v["statistics"] for v in r.get("items", [])}
        for p in chunk:
            s = by.get(p["remote_id"])
            if s:
                add_stat(p["id"], s.get("viewCount"), s.get("likeCount"), s.get("commentCount"), None)


# ================= TikTok =================
TT_SCOPES = "user.info.basic,user.info.stats,video.list,video.upload,video.publish"
TT = "https://open.tiktokapis.com/v2"


# App TikTok de type « Desktop » : adresse de retour locale (http://127.0.0.1:8000) autorisée, mais PKCE
# obligatoire. Particularité TikTok : le code_challenge est le SHA-256 du verifier encodé en HEXADÉCIMAL.
_tt_verifiers: dict[str, str] = {}


def tt_auth_url(state):
    import hashlib, secrets
    verifier = secrets.token_urlsafe(64)[:96]
    _tt_verifiers[state] = verifier
    return "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode({
        "client_key": db.get_setting("tiktok_client_key"), "scope": TT_SCOPES, "response_type": "code",
        "redirect_uri": redirect_uri("tiktok"), "state": state,
        "disable_auto_auth": 1,  # toujours afficher l'écran TikTok (permet de changer de compte)
        "code_challenge": hashlib.sha256(verifier.encode()).hexdigest(), "code_challenge_method": "S256"})


def tt_callback(code, state=""):
    tok, _ = http("POST", f"{TT}/oauth/token/", {
        "client_key": db.get_setting("tiktok_client_key"), "client_secret": db.get_setting("tiktok_client_secret"),
        "code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri("tiktok"),
        "code_verifier": _tt_verifiers.pop(state, "")}, form=True)
    if "access_token" not in tok:
        raise PlatformError(tok.get("error_description") or str(tok))
    tok["expires_at"] = time.time() + tok.get("expires_in", 86400) - 60
    u = tt_user(tok["access_token"])
    return upsert_account("tiktok", u.get("open_id") or tok["open_id"], u.get("display_name", "TikTok"),
                          u.get("username", ""), u.get("avatar_url", ""), u.get("follower_count"), tok)


def tt_user(access):
    r, _ = http("GET", f"{TT}/user/info/?fields=open_id,display_name,avatar_url,follower_count",
                headers={"Authorization": f"Bearer {access}"})
    return r.get("data", {}).get("user", {})


def tt_token(acc):
    tok = json.loads(acc["token"])
    if time.time() > tok.get("expires_at", 0):
        new, _ = http("POST", f"{TT}/oauth/token/", {
            "client_key": db.get_setting("tiktok_client_key"), "client_secret": db.get_setting("tiktok_client_secret"),
            "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]}, form=True)
        if "access_token" not in new:
            raise PlatformError("Session TikTok expirée : reconnecte le compte.")
        new["expires_at"] = time.time() + new.get("expires_in", 86400) - 60
        tok.update(new)
        db.update("accounts", acc["id"], token=db.dumps(tok))
    return tok["access_token"]


TT_FAIL = {  # raisons d'échec du traitement TikTok, en clair
    "file_format_check_failed": "format de fichier non accepté",
    "duration_check_failed": "durée de la vidéo refusée (trop courte ou trop longue pour ce compte)",
    "frame_rate_check_failed": "fréquence d'images non acceptée",
    "picture_size_check_failed": "dimensions de l'image non acceptées",
    "internal": "erreur interne de TikTok, réessaie dans quelques minutes",
    "video_pull_failed": "TikTok n'a pas pu récupérer la vidéo",
    "auth_removed": "l'accès de ClipMaker au compte a été retiré : reconnecte le compte",
    "spam_risk_too_many_posts": "trop de publications aujourd'hui sur ce compte",
    "spam_risk_user_banned_from_posting": "ce compte n'a pas le droit de publier pour l'instant",
    "spam_risk": "TikTok a bloqué l'envoi (risque de spam)",
}
PRIVACY_FR = {"PUBLIC_TO_EVERYONE": "Tout le monde", "MUTUAL_FOLLOW_FRIENDS": "Amis",
              "FOLLOWER_OF_CREATOR": "Abonnés", "SELF_ONLY": "Moi uniquement"}


def tt_upload(acc, clip, pub):
    token = tt_token(acc)
    path = JOBS_DIR / clip["source_id"] / clip["file"]
    size = path.stat().st_size
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size, "total_chunk_count": 1}
    auth = {"Authorization": f"Bearer {token}"}
    if pub.get("mode") == "direct":
        import extras
        caption = "\n\n".join(x for x in [clip["title"], extras.source_line(clip), (clip.get("hashtags") or "").strip()] if x)[:2200]
        privacy = pub.get("privacy") or "SELF_ONLY"
        # TikTok impose de vérifier les options du compte avant une publication directe
        try:
            ci, _ = http("POST", f"{TT}/post/publish/creator_info/query/", {}, headers=auth)
            allowed = (ci.get("data") or {}).get("privacy_level_options") or []
        except PlatformError:
            allowed = []
        if allowed and privacy not in allowed:
            raise PlatformError(
                "TikTok n'autorise pas cette visibilité pour ce compte (possibles : "
                + ", ".join(PRIVACY_FR.get(a, a) for a in allowed) + "). Tant que ton appli TikTok n'a pas passé "
                "l'audit, choisis « Brouillon dans l'app TikTok » ou « Moi uniquement ».")
        try:
            r, _ = http("POST", f"{TT}/post/publish/video/init/", {
                "post_info": {"title": caption, "privacy_level": privacy,
                              "disable_comment": False, "disable_duet": False, "disable_stitch": False},
                "source_info": source}, headers=auth)
        except PlatformError as e:
            if str(e).startswith("403") or "unaudited" in str(e):
                raise PlatformError(
                    "TikTok refuse la publication directe : ton appli n'a pas encore passé l'audit TikTok. En attendant, "
                    "seule la publication en « Moi uniquement » sur un compte TikTok privé est possible. Le plus simple : "
                    "publie en mode « Brouillon dans l'app TikTok » (la vidéo arrive dans tes notifications TikTok).")
            raise
    else:
        try:
            r, _ = http("POST", f"{TT}/post/publish/inbox/video/init/", {"source_info": source}, headers=auth)
        except PlatformError as e:
            if str(e).startswith("403"):
                raise PlatformError("TikTok refuse l'envoi en brouillon : vérifie que le produit « Content Posting API » "
                                    "est ajouté à ton appli TikTok et que le compte est dans « Target Users » (sandbox).")
            raise
    err = r.get("error", {})
    if err.get("code") not in (None, "ok"):
        raise PlatformError(err.get("message") or err.get("code"))
    data = r["data"]
    http("PUT", data["upload_url"], raw=path.read_bytes(), timeout=600,
         headers={"Content-Type": "video/mp4", "Content-Range": f"bytes 0-{size - 1}/{size}"})
    # TikTok traite la vidéo après l'envoi : on suit le traitement jusqu'au bout (2 min max)
    pid, state = data.get("publish_id"), None
    for _ in range(24):
        time.sleep(5)
        try:
            st, _ = http("POST", f"{TT}/post/publish/status/fetch/", {"publish_id": pid}, headers=auth)
        except PlatformError:
            continue
        d = st.get("data") or {}
        state = d.get("status")
        if state == "FAILED":
            raise PlatformError("TikTok a refusé la vidéo après l'envoi : " + TT_FAIL.get(d.get("fail_reason"), d.get("fail_reason") or "raison inconnue"))
        if state in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            break
    # direct : publié (la vidéo apparaît après traitement) ; inbox : brouillon à finaliser dans l'app
    return {"status": "published" if pub.get("mode") == "direct" else "draft_sent",
            "publish_id": pid, "tt_state": state}


def _norm(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())[:30]


def tt_sync(acc):
    token = tt_token(acc)
    auth = {"Authorization": f"Bearer {token}"}
    u = tt_user(token)
    if u.get("follower_count") is not None:
        db.update("accounts", acc["id"], followers=u["follower_count"])
    fields = "id,title,video_description,view_count,like_count,comment_count,share_count,share_url,create_time"
    r, _ = http("POST", f"{TT}/video/list/?fields={fields}", {"max_count": 20}, headers=auth)
    videos = r.get("data", {}).get("videos", [])
    pubs = db.q("""SELECT p.*, c.title FROM publications p JOIN clips c ON c.id=p.clip_id
                   WHERE p.account_id=? AND p.status IN ('published','draft_sent')""", (acc["id"],))
    by_remote = {p["remote_id"]: p for p in pubs if p["remote_id"]}
    pending = [p for p in pubs if not p["remote_id"]]
    # programmé via TikTok Studio mais noté sur un autre compte TikTok (ex. publié en fait sur moodclip) :
    # si la vidéo apparaît ici, la publication est rattachée à ce compte
    pending += db.q("""SELECT p.*, c.title FROM publications p JOIN clips c ON c.id=p.clip_id
                       JOIN accounts a ON a.id=p.account_id
                       WHERE a.platform='tiktok' AND p.account_id<>? AND p.mode='studio'
                         AND p.status='draft_sent' AND p.remote_id IS NULL""", (acc["id"],))
    for v in videos:
        p = by_remote.get(v["id"])
        if not p:  # rattache la vidéo TikTok au clip dont le titre correspond
            text = _norm((v.get("title") or "") + (v.get("video_description") or ""))
            p = next((x for x in pending if _norm(x["title"]) and _norm(x["title"]) in text), None)
            if p:
                pending = [x for x in pending if x["id"] != p["id"]]
                db.update("publications", p["id"], remote_id=v["id"], url=v.get("share_url"), status="published",
                          published_at=v.get("create_time") or db.now(), account_id=acc["id"])
                by_remote[v["id"]] = p
        if p:
            add_stat(p["id"], v.get("view_count"), v.get("like_count"), v.get("comment_count"), v.get("share_count"))


# ================= commun =================
def upsert_account(platform, remote_id, name, handle, avatar, followers, tok):
    ex = db.q("SELECT id, token FROM accounts WHERE platform=? AND remote_id=?", (platform, remote_id), one=True)
    if ex:
        old = json.loads(ex["token"] or "{}")
        if not tok.get("refresh_token"):
            tok["refresh_token"] = old.get("refresh_token")
        db.update("accounts", ex["id"], name=name, handle=handle, avatar=avatar, followers=followers,
                  token=db.dumps(tok), error=None)
        return ex["id"]
    return db.x("""INSERT INTO accounts(platform,remote_id,name,handle,avatar,followers,token,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""", (platform, remote_id, name, handle, avatar, followers,
                                                db.dumps(tok), db.now()))


def add_stat(pub_id, views, likes, comments, shares):
    def n(v):
        return int(v) if v not in (None, "") else None
    db.x("INSERT INTO stats(publication_id,fetched_at,views,likes,comments,shares) VALUES(?,?,?,?,?,?)",
         (pub_id, db.now(), n(views), n(likes), n(comments), n(shares)))


def publish(pub_id):
    pub = db.q("SELECT * FROM publications WHERE id=?", (pub_id,), one=True)
    clip = db.q("SELECT * FROM clips WHERE id=?", (pub["clip_id"],), one=True)
    acc = db.q("SELECT * FROM accounts WHERE id=?", (pub["account_id"],), one=True)
    import notify
    db.update("publications", pub_id, status="uploading", error=None)
    where = f"{acc['name']} ({NAMES.get(acc['platform'], acc['platform'])})"
    try:
        res = handlers(acc["platform"])[0](acc, clip, pub)
        if res.get("publish_id"):  # journal : identifiant TikTok + dernier état connu (diagnostic)
            print(f"tiktok publication {pub_id}: publish_id={res['publish_id']} état={res.get('tt_state')}", flush=True)
            db.set_setting(f"tt_pub_{pub_id}", db.dumps({"publish_id": res["publish_id"], "state": res.get("tt_state")}))
        db.update("publications", pub_id, status=res["status"], remote_id=res.get("remote_id"),
                  url=res.get("url"), published_at=res.get("published_at") or db.now(),
                  error=None if acc["platform"] != "tiktok" or res.get("tt_state") in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE")
                  else f"Envoyé, mais TikTok n'a pas confirmé la livraison après 2 min (état : {res.get('tt_state') or 'inconnu'}).")
        msg = ("Brouillon prêt dans l'app TikTok : ouvre tes notifications TikTok sur ton téléphone"
               if res["status"] == "draft_sent" else res.get("note") or "Publié")
        if not res.get("quiet"):  # reels programmés en série : un seul résumé est envoyé par reels.py
          notify.send("published", f"{msg} sur {where}", clip["title"][:100], res.get("url") or "#/publications",
                    "white_check_mark")
    except Exception as e:
        db.update("publications", pub_id, status="failed", error=str(e)[:500])
        notify.send("failed", f"Échec de publication sur {where}", f"{clip['title'][:60]} : {str(e)[:120]}",
                    "#/publications", "warning")


def sync_all():
    errors = []
    for acc in db.q("SELECT * FROM accounts"):
        try:
            handlers(acc["platform"])[1](acc)
            db.update("accounts", acc["id"], error=None)
        except Exception as e:
            db.update("accounts", acc["id"], error=str(e)[:300])
            errors.append(f"{acc['name']} : {e}")
    db.set_setting("last_sync", str(db.now()))
    return errors
