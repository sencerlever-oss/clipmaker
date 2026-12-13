"""Mail de la nouvelle adresse d'accès à distance (Gmail), supprimé automatiquement après 24 h.

Le mail part de ton adresse Gmail vers elle-même (SMTP) avec un « mot de passe d'application » Google.
Le même accès (IMAP) sert à mettre ces mails à la corbeille au bout de 24 h. Seuls les mails portant
l'en-tête X-ClipMaker: tunnel-url sont touchés : rien d'autre dans ta boîte.
"""
import email.utils, imaplib, re, smtplib, time
from email.message import EmailMessage

import db

SUBJECT = "[ClipMaker] Nouvelle adresse d'accès à distance"
TAG = "tunnel-url"
KEEP = 24 * 3600
_last_try = 0.0


def config():
    return {"on": db.get_setting("mail_on") == "1", "address": db.get_setting("mail_address") or "",
            "has_password": bool(db.get_setting("mail_app_password")), "last_sent": db.get_setting("mail_last_sent"),
            "last_error": db.get_setting("mail_last_error")}


def _creds():
    addr, pw = db.get_setting("mail_address"), db.get_setting("mail_app_password")
    if not addr or not pw:
        raise RuntimeError("Adresse Gmail ou mot de passe d'application manquant.")
    return addr, pw.replace(" ", "")


def send(url, test=False):
    addr, pw = _creds()
    msg = EmailMessage()
    msg["Subject"] = SUBJECT + (" (test)" if test else "")
    msg["From"] = f"ClipMaker <{addr}>"
    msg["To"] = addr
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain="clipmaker.local")
    msg["X-ClipMaker"] = TAG
    when = time.strftime("%d/%m/%Y à %H:%M")
    msg.set_content(f"Nouvelle adresse de ClipMaker ({when}) :\n\n{url}\n\n"
                    "Le mot de passe ne change pas. Ce mail sera supprimé automatiquement dans 24 h.")
    msg.add_alternative(f"""<div style="font-family:Arial,sans-serif;font-size:15px;color:#222">
<p>Nouvelle adresse de ClipMaker ({when}) :</p>
<p><a href="{url}" style="display:inline-block;background:#1a0f12;color:#ffb547;padding:12px 18px;border-radius:8px;
text-decoration:none;font-weight:bold">Ouvrir ClipMaker</a></p>
<p style="font-size:13px;color:#555">{url}</p>
<p style="font-size:12px;color:#888">Le mot de passe ne change pas. Ce mail sera supprimé automatiquement dans 24 h.</p>
</div>""", subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(addr, pw)
        s.send_message(msg)


def _folders(m):
    """Dossiers spéciaux Gmail (le nom dépend de la langue : « Tous les messages », « Corbeille »...)."""
    found = {}
    typ, rows = m.list()
    for r in rows or []:
        line = r.decode("utf-8", "ignore")
        mm = re.match(r'\((?P<flags>[^)]*)\) "(?P<sep>[^"]*)" (?P<name>.+)$', line)
        if not mm:
            continue
        name = mm.group("name").strip()
        for f in ("\\All", "\\Trash"):
            if f in mm.group("flags"):
                found[f] = name if name.startswith('"') else f'"{name}"'
    return found


def cleanup():
    """Met à la corbeille les mails d'adresse de plus de 24 h. Renvoie le nombre de mails supprimés."""
    addr, pw = _creds()
    m = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30)
    try:
        m.login(addr, pw)
        f = _folders(m)
        if "\\All" not in f:
            raise RuntimeError("Dossier « Tous les messages » introuvable (IMAP activé dans Gmail ?).")
        m.select(f["\\All"])
        typ, data = m.uid("SEARCH", None, "SUBJECT", '"ClipMaker"', "FROM", f'"{addr}"')
        uids = (data[0] or b"").split()
        old = []
        for uid in uids:
            typ, d = m.uid("FETCH", uid, "(INTERNALDATE BODY.PEEK[HEADER.FIELDS (X-CLIPMAKER)])")
            if not d or not isinstance(d[0], tuple):
                continue
            meta, hdr = d[0]
            if TAG not in hdr.decode("utf-8", "ignore"):
                continue  # pas un mail d'adresse ClipMaker : on n'y touche pas
            t = imaplib.Internaldate2tuple(meta)
            if t and time.time() - time.mktime(t) > KEEP:
                old.append(uid)
        for uid in old:
            m.uid("STORE", uid, "+X-GM-LABELS", "(\\Trash)")  # Gmail : déplace vers la corbeille
        return len(old)
    finally:
        try:
            m.logout()
        except Exception:
            pass


def tick(url):
    """Appelé toutes les 30 s par le planificateur."""
    global _last_try
    if db.get_setting("mail_on") != "1":
        return
    if url and url != db.get_setting("mail_last_url") and time.time() - _last_try > 300:
        _last_try = time.time()
        try:
            send(url)
            db.set_setting("mail_last_url", url)
            db.set_setting("mail_last_sent", str(time.time()))
            db.set_setting("mail_last_error", "")
        except Exception as e:
            db.set_setting("mail_last_error", f"Envoi : {str(e)[:160]}")
            print("mail:", e)
    if time.time() - float(db.get_setting("mail_last_clean") or 0) > 3600:
        db.set_setting("mail_last_clean", str(time.time()))
        try:
            cleanup()
        except Exception as e:
            db.set_setting("mail_last_error", f"Suppression : {str(e)[:160]}")
            print("mail cleanup:", e)
