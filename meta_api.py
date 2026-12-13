"""Facebook et Instagram via l'API officielle de Meta (Graph API).
Une seule connexion Facebook ajoute :
  - chaque Page Facebook gérée (compte « facebook ») : publication en Reel ;
  - chaque compte Instagram professionnel relié à une de ces Pages (compte « instagram ») : publication en Reel.
App Meta en mode développement : fonctionne sans validation pour les comptes ayant un rôle dans l'app
(administrateur, développeur, testeur). Adresse de retour : http://localhost:8000/oauth/meta/callback."""
import json, time, urllib.parse

import db
from platforms import JOBS_DIR, PlatformError, http, upsert_account, add_stat

V = "v23.0"
G = f"https://graph.facebook.com/{V}"
SCOPES = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "read_insights", "business_management",
          "instagram_basic", "instagram_content_publish", "instagram_manage_insights"]
# app « ClipMaker Reels » (publiée le 19/11/2026) : Pages seulement, Instagram reste sur l'ancienne app
PAGE_SCOPES = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "read_insights", "business_management"]


def configured():
    return bool(db.get_setting("meta_app_id") and db.get_setting("meta_app_secret"))


def redirect_uri():
    # app Meta publiée (« ClipMaker Reels », 19/11/2026) : HTTPS obligatoire, donc l'adresse fixe Tailscale Funnel.
    # Setting meta_redirect pour revenir à http://localhost:8000/oauth/meta/callback avec une app en développement.
    return db.get_setting("meta_redirect") or "http://127.0.0.1:8000/oauth/meta/callback"


def auth_url(state):
    q = {"client_id": db.get_setting("meta_app_id"), "redirect_uri": redirect_uri(), "state": state, "response_type": "code"}
    cfg = (db.get_setting("meta_config_id") or "").strip()
    if cfg:  # app « Entreprise » (Facebook Login for Business) : les autorisations sont dans la configuration
        q["config_id"] = cfg
    else:
        q["scope"] = ",".join(PAGE_SCOPES if db.get_setting("meta_pages_only", "1") == "1" else SCOPES)
    return f"https://www.facebook.com/{V}/dialog/oauth?" + urllib.parse.urlencode(q)


def _get(path, token, **params):
    params["access_token"] = token
    r, _ = http("GET", f"{G}/{path}?" + urllib.parse.urlencode(params))
    return r


def _post(path, token, **params):
    params["access_token"] = token
    r, _ = http("POST", f"{G}/{path}", params, form=True)
    return r


def callback(code, only=None):
    """only = « instagram » ou « facebook » : n'ajoute que ce type de compte (bouton cliqué dans Comptes)."""
    app_id, secret = db.get_setting("meta_app_id"), db.get_setting("meta_app_secret")
    tok, _ = http("GET", f"{G}/oauth/access_token?" + urllib.parse.urlencode({
        "client_id": app_id, "client_secret": secret, "redirect_uri": redirect_uri(), "code": code}))
    if "access_token" not in tok:
        raise PlatformError("Connexion Meta refusée : " + str(tok)[:150])
    # jeton longue durée (60 jours) : les jetons de Page qui en découlent n'expirent pas
    long, _ = http("GET", f"{G}/oauth/access_token?" + urllib.parse.urlencode({
        "grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": secret,
        "fb_exchange_token": tok["access_token"]}))
    user_tok = long.get("access_token") or tok["access_token"]
    fields = ("id,name,access_token,picture{url},followers_count,fan_count,"
              "instagram_business_account{id,username,name,profile_picture_url,followers_count}")
    pages = _get("me/accounts", user_tok, limit=100, fields=fields).get("data", [])
    granted = []
    if not pages:
        # Pages autorisées mais absentes de me/accounts (nouvelle expérience des Pages, Page d'un portefeuille business) :
        # leurs identifiants figurent dans le détail du jeton
        try:
            dbg, _ = http("GET", f"{G}/debug_token?" + urllib.parse.urlencode(
                {"input_token": user_tok, "access_token": f"{app_id}|{secret}"}))
            d = dbg.get("data", {})
            granted = d.get("scopes") or []
            ids = {t for s in d.get("granular_scopes") or [] if s.get("scope", "").startswith("pages_")
                   for t in s.get("target_ids") or []}
            for pid in ids:
                p = _get(pid, user_tok, fields=fields)
                if p.get("id") and p.get("access_token"):
                    pages.append(p)
        except Exception as e:
            print("meta debug_token:", e)
    if not pages:
        print("meta: aucune Page, autorisations accordées =", granted)
        miss = [s for s in ("pages_show_list", "pages_read_engagement", "pages_manage_posts") if s not in granted]
        raise PlatformError("Aucune Page Facebook trouvée. Reclique sur Connecter, choisis « Modifier les paramètres » et "
                            "coche ta Page à l'étape « Pages »"
                            + (f" (autorisations non accordées : {', '.join(miss)})" if granted and miss else "") + ".")
    if only == "instagram" and not any(p.get("instagram_business_account") for p in pages):
        raise PlatformError("Aucun compte Instagram trouvé. Il doit être professionnel (Créateur ou Entreprise) et relié "
                            "à une de tes Pages Facebook, et il faut cocher cette Page pendant la connexion.")
    first = None
    for p in pages:
        if only != "instagram":
            pic = ((p.get("picture") or {}).get("data") or {}).get("url", "")
            aid = upsert_account("facebook", p["id"], p["name"], "", pic, p.get("followers_count") or p.get("fan_count"),
                                 {"access_token": p["access_token"], "user_token": user_tok})
            first = first or aid
        ig = p.get("instagram_business_account")
        if ig and only != "facebook":
            aid = upsert_account("instagram", ig["id"], ig.get("name") or ig.get("username", "Instagram"),
                                 "@" + ig.get("username", ""), ig.get("profile_picture_url", ""), ig.get("followers_count"),
                                 {"access_token": p["access_token"], "page_id": p["id"]})
            first = first or aid
    return first


def _token(acc):
    return json.loads(acc["token"])["access_token"]


def _caption(clip):
    import extras
    return extras.caption(clip)[:2200]  # titre, description, « Source : … », hashtags


def _rupload(url, token, path):
    size = path.stat().st_size
    r, _ = http("POST", url, raw=path.read_bytes(), timeout=900,
                headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
                         "Content-Type": "application/octet-stream"})
    return r


# ---------- Instagram ----------
def ig_upload(acc, clip, pub):
    token, ig = _token(acc), acc["remote_id"]
    path = JOBS_DIR / clip["source_id"] / clip["file"]
    c = _post(f"{ig}/media", token, media_type="REELS", upload_type="resumable", caption=_caption(clip),
              share_to_feed="true")
    if not c.get("id") or not c.get("uri"):
        raise PlatformError("Instagram n'a pas créé l'envoi : " + str(c)[:150])
    _rupload(c["uri"], token, path)
    status = ""
    for _ in range(72):  # Instagram traite la vidéo (jusqu'à 6 min)
        time.sleep(5)
        s = _get(c["id"], token, fields="status_code,status")
        status = s.get("status_code", "")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise PlatformError("Instagram a refusé la vidéo : " + (s.get("status") or status))
    if status != "FINISHED":
        raise PlatformError("Instagram n'a pas fini de traiter la vidéo après 6 min, réessaie plus tard.")
    m = _post(f"{ig}/media_publish", token, creation_id=c["id"])
    mid = m.get("id")
    if not mid:
        raise PlatformError("Publication Instagram refusée : " + str(m)[:150])
    link = _get(mid, token, fields="permalink").get("permalink")
    return {"status": "published", "remote_id": mid, "url": link}


def ig_sync(acc):
    token, ig = _token(acc), acc["remote_id"]
    u = _get(ig, token, fields="followers_count")
    if u.get("followers_count") is not None:
        db.update("accounts", acc["id"], followers=u["followers_count"])
    for p in db.q("SELECT * FROM publications WHERE account_id=? AND remote_id IS NOT NULL", (acc["id"],)):
        try:
            m = _get(p["remote_id"], token, fields="like_count,comments_count")
        except PlatformError:
            continue
        views = shares = None
        try:
            ins = _get(f"{p['remote_id']}/insights", token, metric="views,shares").get("data", [])
            vals = {i["name"]: (i.get("values") or [{}])[0].get("value") for i in ins}
            views, shares = vals.get("views"), vals.get("shares")
        except PlatformError:
            pass
        add_stat(p["id"], views, m.get("like_count"), m.get("comments_count"), shares)


# ---------- Facebook ----------
def fb_upload(acc, clip, pub):
    token, page = _token(acc), acc["remote_id"]
    path = JOBS_DIR / clip["source_id"] / clip["file"]
    s = _post(f"{page}/video_reels", token, upload_phase="start")
    vid, url = s.get("video_id"), s.get("upload_url")
    if not vid or not url:
        raise PlatformError("Facebook n'a pas créé l'envoi : " + str(s)[:150])
    _rupload(url, token, path)
    desc = _caption(clip).replace("#fyp", "#reels #jeuxvideo")  # #fyp ne sert à rien sur Facebook
    src = db.q("SELECT url, opts FROM sources WHERE id=?", (clip["source_id"],), one=True) or {}
    if src.get("url") and json.loads(src.get("opts") or "{}").get("reels"):  # reels politiques : lien de la vidéo complète
        desc = (desc + f"\n\n🎥 Vidéo complète : {src['url']}")[:2200]
    at = pub.get("scheduled_at") if pub.get("mode") == "fb_at" else None
    extra = {}
    if at and at > time.time() + 11 * 60:
        # sortie programmée par Facebook lui-même : le reel sort à l'heure, PC éteint possible
        extra = {"video_state": "SCHEDULED", "scheduled_publish_time": str(int(at))}
    f = _post(f"{page}/video_reels", token, upload_phase="finish", video_id=vid, video_state=extra.pop("video_state", "PUBLISHED"),
              description=desc, **extra)
    if not f.get("success"):
        raise PlatformError("Publication Facebook refusée : " + str(f)[:150])
    out = {"status": "published", "remote_id": vid, "url": f"https://www.facebook.com/reel/{vid}"}
    if at and at > time.time() + 11 * 60:
        out.update(published_at=at, note="Programmé sur Facebook", quiet=True)
    return out


def fb_unschedule(pub_id):
    """Retire de Facebook un reel programmé (pas encore sorti) : la vidéo est supprimée de la Page.
    Le clip reste dans ClipMaker ; la publication passe en « cancelled » (créneau libéré, reprogrammable)."""
    p = db.q("SELECT p.*, a.token FROM publications p JOIN accounts a ON a.id=p.account_id "
             "WHERE p.id=? AND a.platform='facebook'", (pub_id,), one=True)
    if not p or not p.get("remote_id"):
        raise PlatformError("Reel Facebook introuvable.")
    if (p.get("scheduled_at") or 0) <= time.time():
        raise PlatformError("Ce reel est déjà sorti : supprime-le directement sur Facebook.")
    r, _ = http("DELETE", f"{G}/{p['remote_id']}?" + urllib.parse.urlencode({"access_token": json.loads(p["token"])["access_token"]}))
    if r and r.get("success") is False:
        raise PlatformError("Facebook a refusé le retrait : " + str(r)[:150])
    db.update("publications", pub_id, status="cancelled", error="retiré de Facebook avant sa sortie")
    return True


def fb_sync(acc):
    token, page = _token(acc), acc["remote_id"]
    u = _get(page, token, fields="followers_count,fan_count")
    f = u.get("followers_count") or u.get("fan_count")
    if f is not None:
        db.update("accounts", acc["id"], followers=f)
    for p in db.q("SELECT * FROM publications WHERE account_id=? AND remote_id IS NOT NULL", (acc["id"],)):
        try:
            v = _get(p["remote_id"], token, fields="likes.summary(true).limit(0),comments.summary(true).limit(0)")
        except PlatformError:
            continue
        likes = ((v.get("likes") or {}).get("summary") or {}).get("total_count")
        comments = ((v.get("comments") or {}).get("summary") or {}).get("total_count")
        views = None
        try:
            ins = _get(f"{p['remote_id']}/video_insights", token, metric="blue_reels_play_count").get("data", [])
            views = (ins[0].get("values") or [{}])[0].get("value") if ins else None
        except PlatformError:
            pass
        add_stat(p["id"], views, likes, comments, None)
