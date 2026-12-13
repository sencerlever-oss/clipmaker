"""Notifications : journal local (le navigateur les affiche) + téléphone via ntfy (optionnel, sans compte).
ntfy : application gratuite (Android/iPhone). On s'abonne à un « sujet » secret généré par ClipMaker ;
seuls les appareils qui connaissent ce sujet reçoivent les messages."""
import json, secrets, threading, urllib.request

import db


def topic():
    return db.get_setting("ntfy_topic")


def new_topic():
    t = "clipmaker-" + secrets.token_urlsafe(12).replace("_", "").replace("-", "").lower()[:16]
    db.set_setting("ntfy_topic", t)
    return t


def _ntfy(title, body, link, tags):
    t = topic()
    if not t or db.get_setting("ntfy_on") != "1":
        return
    # envoi en JSON : accents et emojis du titre passent correctement (un en-tête HTTP les abîmait)
    msg = {"topic": t, "title": title[:250], "message": body or title, "tags": [x for x in tags.split(",") if x],
           "priority": 4}  # haute : bannière + son sur le téléphone, pas seulement dans l'app
    if link.startswith("http"):
        msg["click"] = link
    elif link.startswith("#"):  # page de ClipMaker : ouverte via l'adresse fixe (Tailscale) si elle existe
        base = db.get_setting("public_url") or ""
        if base:
            msg["click"] = base.rstrip("/") + "/" + link
    try:
        req = urllib.request.Request("https://ntfy.sh", data=json.dumps(msg).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=15).read()
        db.set_setting("ntfy_last_ok", str(db.now()))
    except Exception as e:
        db.set_setting("ntfy_last_error", str(e)[:200])
        print("ntfy:", e)


def quiet():
    """Préparation de la semaine en cours (lundi) : pas de notification par envoi, un seul bilan à la fin."""
    try:
        return db.now() - float(db.get_setting("week_report_due") or 0) < 16 * 3600
    except Exception:
        return False


def send(kind, title, body, link="", tags="clapper", force=False):
    """kind : done / error / published / failed / trend. Pendant la préparation du lundi, tout est noté dans le
    journal de ClipMaker mais seul le bilan final (force=True) part sur le téléphone."""
    db.x("INSERT INTO events(ts,kind,title,body,link) VALUES(?,?,?,?,?)", (db.now(), kind, title, body, link))
    db.x("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 200)")
    if force or not quiet():
        threading.Thread(target=_ntfy, args=(title, body, link, tags), daemon=True).start()


def test():
    _ntfy("ClipMaker", "Les notifications fonctionnent ✔", "", "white_check_mark")
