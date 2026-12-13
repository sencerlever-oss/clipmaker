"""Publication soignée :
- source (créateur de la vidéo d'origine) ajoutée à chaque légende ;
- vérifications avant envoi (durée, légende, hashtags, créateur, doublon, heure) ;
- bandeau « mise à jour installée » + redémarrage en un clic ;
- alertes téléphone : bilan TikTok Studio, clip resté en attente, sortie YouTube, paliers de vues ;
- bilan de la semaine par mail ;
- titres qui ont le mieux marché, donnés à Gemini pour les prochains."""
import email.utils, os, smtplib, subprocess, sys, threading, time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request

import auth, db, notify

router = APIRouter()
ROOT = Path(__file__).parent


def _local_only(request: Request):
    if auth.is_remote(request):
        raise HTTPException(403, "Réservé au PC où tourne ClipMaker.")


# =============== 1. source dans la légende ===============
def creator(clip):
    r = db.q("SELECT creator FROM sources WHERE id=?", (clip["source_id"],), one=True)
    return ((r or {}).get("creator") or "").strip()


def source_line(clip):
    """« Source : créateur » ; pour les vidéos reprises par le pilote automatique, avec le lien de l'originale."""
    import json
    r = db.q("SELECT creator, url, opts FROM sources WHERE id=?", (clip["source_id"],), one=True) or {}
    c = (r.get("creator") or "").strip()
    try:
        o = json.loads(r.get("opts") or "{}")
        auto = o.get("autoclips")
    except Exception:
        o, auto = {}, False
    mid = ((clip.get("start") or 0) + (clip.get("end") or 0)) / 2
    for a, b, name, link in o.get("credits") or []:  # compilation : le streamer de ce moment-là
        if a <= mid <= b:
            return f"Source : {name} ({link})"
    if auto and r.get("url"):
        return f"Source : {c} ({r['url']})" if c else f"Source : {r['url']}"
    return f"Source : {c}" if c else ""


def caption(clip, title=True, tags_extra=""):
    """Légende complète : titre, description, « Source : … », hashtags."""
    tags = " ".join(t for t in [(clip.get("hashtags") or "").strip(), tags_extra] if t)
    parts = [clip["title"] if title else "", clip.get("description") or "", source_line(clip), tags]
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def with_source(text, clip):
    """Ajoute « Source : … » à une légende déjà écrite (avant les hashtags), sauf si elle y est déjà."""
    line = source_line(clip)
    if not line or line.lower() in text.lower():
        return text
    parts = text.rstrip().split("\n\n")
    if len(parts) > 1 and parts[-1].strip().startswith("#"):
        return "\n\n".join(parts[:-1] + [line, parts[-1]])
    return text.rstrip() + "\n\n" + line


# =============== 5. vérifications avant envoi ===============
LIMITS = {  # durée en secondes, longueur de légende, nombre de hashtags
    "youtube": {"label": "YouTube Shorts", "max": 180, "cap": 5000, "tags": 60},
    "tiktok": {"label": "TikTok", "max": 600, "cap": 4000, "tags": 100},
    "instagram": {"label": "les Reels Instagram", "min": 3, "max": 900, "cap": 2200, "tags": 30},
    "facebook": {"label": "les Reels Facebook", "min": 3, "max": 90, "cap": 5000, "tags": 100},
}
LIVE = ("published", "scheduled", "uploading", "draft_sent")


def duplicate(clip_id, account_id):
    """Publication existante de ce clip sur ce compte (en ligne, programmée, en cours ou via TikTok Studio)."""
    if not account_id:
        return None
    # un envoi vers TikTok Studio jamais retrouvé sur le compte 2 h après l'heure prévue n'a pas abouti
    # (pas validé dans Studio) : il ne bloque plus un nouvel envoi
    return db.q(f"SELECT * FROM publications WHERE clip_id=? AND account_id=? AND status IN {LIVE} "
                "AND NOT (mode='studio' AND remote_id IS NULL AND COALESCE(scheduled_at, created_at) < ?) "
                "ORDER BY id DESC LIMIT 1", (clip_id, account_id, db.now() - 2 * 3600), one=True)


def _when_txt(ts):
    return datetime.fromtimestamp(ts).strftime("%d/%m à %H:%M") if ts else "?"


def checks(clip, platform, account_id=None, when=None, studio=False, privacy=None):
    """Liste de {level, msg} : « error » bloque l'envoi, « warn » le signale seulement."""
    out = []
    err = lambda m: out.append({"level": "error", "msg": m})
    warn = lambda m: out.append({"level": "warn", "msg": m})
    L = LIMITS.get(platform, LIMITS["tiktok"])
    if clip.get("rendering"):
        err("Le clip est en cours de rendu : attends qu'il soit prêt.")
    d = float(clip["end"]) - float(clip["start"])
    if d > L["max"]:
        err(f"{d:.0f} s : trop long pour {L['label']} ({L['max']} s maximum). Raccourcis-le dans Découpage.")
    if d < L.get("min", 0):
        err(f"{d:.0f} s : trop court pour {L['label']} ({L['min']} s minimum).")
    cap = caption(clip, title=platform != "youtube", tags_extra="#Shorts" if platform == "youtube" else "")
    if len(cap) > L["cap"]:
        err(f"Légende trop longue pour {L['label']} : {len(cap)} caractères sur {L['cap']}.")
    if platform == "youtube" and len(clip["title"]) > 100:
        err("Titre trop long pour YouTube (100 caractères maximum).")
    n_tags = sum(1 for w in (clip.get("hashtags") or "").split() if w.startswith("#"))
    if n_tags > L["tags"]:
        err(f"{n_tags} hashtags : {L['label']} en accepte {L['tags']} au maximum.")
    if not creator(clip):
        warn("Créateur de la vidéo d'origine inconnu : « Source : … » ne sera pas ajouté. "
             "Renseigne-le dans Bibliothèque → Infos de la vidéo.")
    dup = duplicate(clip["id"], account_id)
    if dup:
        what = {"published": "déjà publié", "scheduled": "déjà programmé", "uploading": "déjà en cours d'envoi",
                "draft_sent": "déjà envoyé"}[dup["status"]]
        err(f"Ce clip est {what} sur ce compte ({_when_txt(dup.get('scheduled_at') or dup.get('published_at') or dup.get('created_at'))}).")
    if when:
        ts = datetime.fromisoformat(when).timestamp()
        if ts < time.time():
            warn("Cette heure est déjà passée : la publication partira tout de suite.")
        elif studio and not (time.time() + 15 * 60 <= ts <= time.time() + 10 * 86400):
            err("TikTok Studio programme entre 15 minutes et 10 jours à l'avance.")
        elif platform == "youtube" and (privacy or "public") == "public" and ts < time.time() + 15 * 60:
            err("Pour une sortie programmée sur YouTube, choisis une heure au moins 15 minutes plus tard.")
    return out


@router.post("/api/clips/{cid}/checks")
def clip_checks(cid: int, body: dict = Body(...)):
    """Vérifie un clip pour chaque destination : {"destinations": ["studio:moodclip", "acc:3"], "when": "..."}."""
    import edits_api
    clip = db.q("SELECT * FROM clips WHERE id=?", (cid,), one=True)
    if not clip:
        raise HTTPException(404, "Clip introuvable.")
    res = {}
    for key in body.get("destinations") or []:
        key = str(key)
        if key.startswith("studio:"):
            acc = edits_api.studio_account(key[7:])
            res[key] = checks(clip, "tiktok", acc["id"] if acc else None, body.get("when"), studio=True)
        elif key.startswith("acc:"):
            acc = db.q("SELECT * FROM accounts WHERE id=?", (int(key[4:]),), one=True)
            if acc:
                res[key] = checks(clip, acc["platform"], acc["id"], body.get("when"),
                                  privacy=(body.get("privacy") or {}).get(key))
    return res


# =============== 6. mise à jour installée : redémarrage ===============
def _stamp():
    return sorted((p.name, p.stat().st_mtime) for p in ROOT.glob("*.py"))


STARTED = _stamp()


@router.get("/api/version")
def version():
    return {"stale": _stamp() != STARTED,
            "running": len(db.q("SELECT id FROM sources WHERE status IN ('queued','running')"))
                       + len(db.q("SELECT id FROM clips WHERE rendering=1"))}


@router.post("/api/restart")
def restart(request: Request):
    """Relance ClipMaker dans une nouvelle fenêtre (le temps que celle-ci libère le port), puis s'arrête."""
    _local_only(request)
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    py = py if py.exists() else Path(sys.executable)
    # chaîne passée telle quelle à cmd (une liste ferait échapper les guillemets en \" , que cmd ne comprend pas)
    cmd = f'cmd /c ping -n 4 127.0.0.1 >nul & start "ClipMaker" /d "{ROOT}" "{py}" -m uvicorn app:app --port 8000'
    subprocess.Popen(cmd, cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    threading.Timer(0.8, lambda: os._exit(0)).start()
    return {"ok": True}


# =============== 8. alertes téléphone ===============
@router.post("/api/studio/report")
def studio_report(request: Request, body: dict = Body(...)):
    """Bilan envoyé par l'extension TikTok Studio : ce qui est prêt, ce qui reste à faire à la main."""
    _local_only(request)
    lines = [str(x)[:160] for x in (body.get("lines") or [])][:6]
    retry = False
    try:  # file de programmation automatique : ce clip est fini (ou sera retenté tout seul)
        import autopost
        retry = autopost.on_report(bool(body.get("ok")), bool(body.get("auto")))
    except Exception as e:
        print("programmation auto:", e)
    if retry:
        pass  # nouvel essai automatique prévu : pas d'alerte inutile
    elif body.get("ok") and body.get("auto"):
        notify.send("published", "TikTok Studio : validé automatiquement", "\n".join(lines), "#/publications", "white_check_mark")
    elif body.get("ok"):
        notify.send("published", "TikTok Studio : prêt, il reste à valider", "\n".join(lines), "", "white_check_mark")
    else:
        notify.send("failed", "TikTok Studio : à finir à la main", "\n".join(lines), "", "warning")
    return {"ok": True}


MILESTONES = (1_000, 10_000, 100_000, 1_000_000)


def _milestones():
    """Prévient quand un clip passe 1 000, 10 000, 100 000 ou 1 million de vues (une seule fois par palier)."""
    init = float(db.get_setting("ms_init") or 0)
    if not init:  # première fois : les paliers déjà atteints avant cette fonction ne sont pas annoncés
        init = time.time()
        db.set_setting("ms_init", str(init))
    rows = db.q("""SELECT p.id, p.published_at, s.views, c.title, a.name AS account FROM publications p
                   JOIN (SELECT publication_id, MAX(views) views FROM stats GROUP BY publication_id) s ON s.publication_id=p.id
                   JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id""")
    for r in rows:
        raw = db.get_setting(f"ms_{r['id']}")
        reached = max((m for m in MILESTONES if (r["views"] or 0) >= m), default=0)
        if raw == "" and (r["published_at"] or 0) < init:
            db.set_setting(f"ms_{r['id']}", str(reached))
            continue
        if reached > int(raw or 0):
            db.set_setting(f"ms_{r['id']}", str(reached))
            notify.send("published", f"{_fmt(reached)} vues dépassées sur {r['account']}", r["title"][:100],
                        "#/stats", "rocket")


def _youtube_live():
    """Prévient quand une sortie programmée chez YouTube vient de passer en public."""
    for p in db.q("""SELECT p.id, p.url, c.title, a.name AS account FROM publications p JOIN clips c ON c.id=p.clip_id
                     JOIN accounts a ON a.id=p.account_id WHERE p.mode='youtube_at' AND p.status='published'
                     AND p.scheduled_at<=? AND p.scheduled_at>?""", (time.time(), time.time() - 86400)):
        if not db.get_setting(f"live_{p['id']}"):
            db.set_setting(f"live_{p['id']}", "1")
            notify.send("published", f"En ligne sur YouTube ({p['account']})", p["title"][:100], p["url"] or "", "tv")


def _studio_stuck():
    """Clip envoyé vers TikTok Studio mais jamais récupéré par l'extension (navigateur fermé, extension absente)."""
    import json
    try:
        p = json.loads(db.get_setting("studio_pending") or "null")
    except Exception:
        return
    if p and 300 < time.time() - p.get("at", 0) < 3600 and db.get_setting("studio_alerted") != str(p["at"]):
        db.set_setting("studio_alerted", str(p["at"]))
        notify.send("failed", "TikTok Studio n'a pas récupéré le clip",
                    "Le navigateur ou l'extension ne s'est pas ouvert : reclique sur « Programmer dans TikTok Studio ».",
                    "#/bibliotheque", "warning")


def _studio_unvalidated():
    """Clip déposé dans TikTok Studio, mais toujours absent du compte 15 min après l'heure prévue :
    la page attend sans doute encore le clic final sur « Publier » / « Programmer » (sur le PC principal)."""
    now = time.time()
    rows = db.q("""SELECT p.id, p.account_id, c.title, a.name AS account FROM publications p
                   JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id
                   WHERE p.mode='studio' AND p.status='draft_sent' AND p.remote_id IS NULL
                   AND COALESCE(p.scheduled_at, p.created_at) BETWEEN ? AND ?""", (now - 6 * 3600, now - 15 * 60))
    rows = [r for r in rows if not db.get_setting(f"unval_{r['id']}")]
    if not rows:
        return
    import platforms
    for aid in {r["account_id"] for r in rows}:  # relevé du compte : la vidéo est peut-être en ligne entre-temps
        try:
            platforms.tt_sync(db.q("SELECT * FROM accounts WHERE id=?", (aid,), one=True))
        except Exception as e:
            print("relevé TikTok:", e)
    for r in rows:
        p = db.q("SELECT remote_id, status FROM publications WHERE id=?", (r["id"],), one=True)
        db.set_setting(f"unval_{r['id']}", "1")
        if p and not p["remote_id"] and p["status"] == "draft_sent":
            notify.send("failed", f"Pas encore en ligne sur {r['account']} (TikTok)",
                        f"« {r['title'][:80]} » attend sans doute ton clic sur Publier / Programmer dans TikTok Studio, sur ton PC principal.",
                        "#/publications", "warning")


PUB_RETRIES, PUB_RETRY_DELAY = 3, 20 * 60


def _retry_failed():
    """Pilote automatique : une publication YouTube / Instagram / Facebook ratée (réseau, serveur occupé, quota…)
    est relancée toute seule 3 fois, à 20 min d'intervalle, puis on te prévient. Les envois coupés par un
    redémarrage ne sont pas relancés (la vidéo est peut-être déjà en ligne : risque de doublon)."""
    import json
    rows = db.q("""SELECT p.id, p.error, c.title, a.name AS account, a.platform FROM publications p
                   JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id
                   WHERE p.status='failed' AND COALESCE(p.mode,'')<>'studio' AND a.platform<>'tiktok'
                   AND COALESCE(p.error,'') NOT LIKE 'Interrompu%' AND COALESCE(p.scheduled_at, p.created_at)>?
                   ORDER BY COALESCE(p.scheduled_at, p.created_at)""",
                (time.time() - 2 * 86400,))
    probed = False  # limite d'envois : un seul essai à la fois, le jour le plus proche d'abord (même ordre que TikTok)
    if db.q("SELECT 1 FROM publications WHERE status='uploading'", one=True):
        probed = True
    for r in rows:
        try:
            st = json.loads(db.get_setting(f"pubretry_{r['id']}") or "{}")
        except Exception:
            st = {}
        n, last = int(st.get("n", 0)), float(st.get("at", 0))
        quota = any(w in str(r["error"] or "").lower() for w in ("exceeded the number of videos", "quota", "uploadlimit"))
        if quota:  # limite d'envois de la plateforme (ex. YouTube par 24 h) : un essai toutes les 2 h, le plus proche d'abord
            if probed:
                continue
            probed = True
            prev = db.q("SELECT status FROM publications WHERE id=?", (int(db.get_setting("quota_probe_id") or 0),), one=True)
            passed = prev and prev["status"] in ("scheduled", "published")  # le dernier essai est passé : on enchaîne
            if n < 20 and (passed or time.time() - last >= 2 * 3600 and time.time() - float(db.get_setting("quota_probe_at") or 0) >= 2 * 3600):
                db.set_setting("quota_probe_at", str(time.time()))
                db.set_setting("quota_probe_id", str(r["id"]))
                db.set_setting(f"pubretry_{r['id']}", json.dumps({"n": n + 1, "at": time.time()}))
                import app, platforms
                db.update("publications", r["id"], status="uploading", error=None)
                app.bg(platforms.publish, r["id"])
            continue
        if n >= PUB_RETRIES:
            if not st.get("told"):
                st["told"] = 1
                db.set_setting(f"pubretry_{r['id']}", json.dumps(st))
                notify.send("failed", f"Publication impossible sur {r['account']}",
                            f"« {r['title'][:70]} » : {PUB_RETRIES} essais automatiques ratés. {str(r['error'] or '')[:90]}",
                            "#/publications", "warning")
            continue
        if time.time() - last < PUB_RETRY_DELAY:
            continue
        db.set_setting(f"pubretry_{r['id']}", json.dumps({"n": n + 1, "at": time.time()}))
        import app, platforms
        db.update("publications", r["id"], status="uploading", error=None)
        app.bg(platforms.publish, r["id"])


# =============== 10. bilan de la semaine par mail ===============
def _views_at(pub_id, ts):
    r = db.q("SELECT views FROM stats WHERE publication_id=? AND fetched_at<=? ORDER BY fetched_at DESC LIMIT 1",
             (pub_id, ts), one=True)
    return (r or {}).get("views") or 0


def week_summary():
    since = time.time() - 7 * 86400
    pubs = db.q("""SELECT p.*, c.title, a.name AS account, a.platform,
                   (SELECT MAX(views) FROM stats s WHERE s.publication_id=p.id) AS views
                   FROM publications p JOIN clips c ON c.id=p.clip_id JOIN accounts a ON a.id=p.account_id
                   WHERE p.status='published'""")
    per_acc, clips = {}, []
    for p in pubs:
        gain = (p["views"] or 0) - _views_at(p["id"], since)
        a = per_acc.setdefault(p["account"] + " · " + p["platform"], {"views": 0, "new": 0})
        a["views"] += max(0, gain)
        a["new"] += 1 if (p["published_at"] or 0) >= since else 0
        if gain > 0:
            clips.append({"title": p["title"], "account": p["account"], "platform": p["platform"], "gain": gain,
                          "url": p["url"]})
    clips.sort(key=lambda c: -c["gain"])
    try:
        import features
        hours = features.best_hours().get("suggested") or []
    except Exception:
        hours = []
    return {"accounts": per_acc, "top": clips[:5], "hours": hours, "total": sum(a["views"] for a in per_acc.values()),
            "published": sum(a["new"] for a in per_acc.values())}


def _fmt(n):
    return f"{int(n):,}".replace(",", " ")


def send_week_report(test=False):
    import mailer
    addr, pw = mailer._creds()
    s = week_summary()
    rows = "".join(f"<tr><td style='padding:6px 12px'>{k}</td><td style='padding:6px 12px;text-align:right'><b>+{_fmt(v['views'])}</b></td>"
                   f"<td style='padding:6px 12px;text-align:right'>{v['new']}</td></tr>" for k, v in
                   sorted(s["accounts"].items(), key=lambda kv: -kv[1]["views"]))
    top = "".join(f"<li style='margin:6px 0'><b>+{_fmt(c['gain'])} vues</b> · {c['title']} <span style='color:#888'>({c['account']})</span>"
                  + (f" <a href='{c['url']}'>voir</a>" if c["url"] else "") + "</li>" for c in s["top"])
    hours = ", ".join(f"{h} h" for h in s["hours"]) or "pas encore assez de publications pour le dire"
    html = f"""<div style="font-family:Arial,sans-serif;font-size:15px;color:#222;max-width:620px">
<h2 style="margin:0 0 4px">Ta semaine sur ClipMaker</h2>
<p style="color:#666;margin:0 0 18px">Du {datetime.fromtimestamp(time.time() - 7 * 86400):%d/%m} au {datetime.now():%d/%m}</p>
<p style="font-size:18px"><b>+{_fmt(s['total'])} vues</b> · {s['published']} clip{'s' if s['published'] > 1 else ''} publié{'s' if s['published'] > 1 else ''}</p>
<table style="border-collapse:collapse;margin:8px 0 18px"><tr style="color:#888;font-size:13px"><td style="padding:6px 12px">Compte</td>
<td style="padding:6px 12px">Vues gagnées</td><td style="padding:6px 12px">Nouveaux clips</td></tr>{rows or "<tr><td style='padding:6px 12px'>Aucune statistique cette semaine.</td></tr>"}</table>
<h3 style="margin:18px 0 6px">Les clips qui ont le plus marché</h3><ol style="padding-left:20px">{top or "<li>Rien encore cette semaine.</li>"}</ol>
<p><b>Tes meilleures heures de publication :</b> {hours}</p></div>"""
    msg = EmailMessage()
    msg["Subject"] = "[ClipMaker] Bilan de la semaine" + (" (test)" if test else "") + f" : +{_fmt(s['total'])} vues"
    msg["From"] = f"ClipMaker <{addr}>"
    msg["To"] = addr
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["X-ClipMaker"] = "weekly-report"  # jamais supprimé automatiquement (seuls les mails « tunnel-url » le sont)
    msg.set_content(f"Ta semaine sur ClipMaker : +{_fmt(s['total'])} vues, {s['published']} clips publiés.")
    msg.add_alternative(html, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(addr, pw)
        smtp.send_message(msg)
    db.set_setting("report_last", str(time.time()))


@router.get("/api/report")
def report_get(request: Request):
    _local_only(request)
    return {"on": db.get_setting("report_on", "1") == "1", "last": float(db.get_setting("report_last") or 0),
            "mail": bool(db.get_setting("mail_address") and db.get_setting("mail_app_password"))}


@router.post("/api/report")
def report_set(request: Request, body: dict = Body(...)):
    _local_only(request)
    db.set_setting("report_on", "1" if body.get("on") else "0")
    return report_get(request)


@router.post("/api/report/test")
def report_test(request: Request):
    _local_only(request)
    try:
        send_week_report(test=True)
    except Exception as e:
        raise HTTPException(400, f"Envoi impossible : {str(e)[:180]}")
    return {"ok": True}


def _weekly():
    """Le lundi à partir de 9 h, une fois par semaine."""
    if db.get_setting("report_on", "1") != "1" or not db.get_setting("mail_app_password"):
        return
    now = datetime.now()
    if now.weekday() != 0 or now.hour < 9 or time.time() - float(db.get_setting("report_last") or 0) < 5 * 86400:
        return
    try:
        send_week_report()
    except Exception as e:
        db.set_setting("report_last", str(time.time() - 6 * 86400))  # nouvel essai dans un jour
        print("bilan:", e)


# =============== 9. titres qui marchent, pour Gemini ===============
def top_titles(n=8):
    rows = db.q("""SELECT COALESCE(p.title, c.title) AS title, MAX(s.views) AS views FROM publications p
                   JOIN clips c ON c.id=p.clip_id JOIN stats s ON s.publication_id=p.id
                   GROUP BY COALESCE(p.title, c.title) HAVING MAX(s.views) > 0 ORDER BY views DESC LIMIT ?""", (n,))
    return rows


def titles_hint():
    rows = top_titles()
    if len(rows) < 3:
        return ""
    lines = "\n".join(f"- {r['title']} ({_fmt(r['views'])} vues)" for r in rows)
    return ("\nTitres qui ont fait le plus de vues sur mes comptes : inspire-toi de leur ton, de leur longueur et de "
            f"leur type d'accroche, sans les copier :\n{lines}\n")


# =============== appelé par le planificateur (toutes les 30 s) ===============
_last = {"slow": 0.0}


def tick():
    _studio_stuck()
    if time.time() - _last["slow"] > 300:
        _last["slow"] = time.time()
        for fn in (_youtube_live, _milestones, _weekly, _studio_unvalidated, _retry_failed):
            try:
                fn()
            except Exception as e:
                print("extras:", fn.__name__, e)
