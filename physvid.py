"""BUBBLEVIBE — vidéos « satisfaisantes » générées (jeux de physique, textes en anglais) pour TikTok / Instagram /
YouTube Shorts. Demande du 30/11/2026, onglet « BUBBLEVIBE » depuis le 01/12 (static/bubblevibe.js).

1. Rendu : ../satisfying/games.py <jeu> <sortie> <graine> --handle <pseudo>. Un rendu à la fois, en priorité basse,
   jamais pendant le traitement d'une vidéo. On garde toujours STOCK vidéos prêtes d'avance. Chaque vidéo = une source
   terminée avec 1 clip noté 9 (règle des 8/10 respectée).
   Le jeu suivant est tiré selon les poids réglés dans l'onglet (setting bv_games, JSON {jeu: poids}), le moins utilisé
   récemment en premier, jamais deux fois le même d'affilée.
2. Programmation : PER_DAY par jour (setting physvid_per_day), aux heures SLOTS, 3 jours d'avance, via autopost._send
   (file TikTok Studio + YouTube / Instagram programmés), sur les comptes du setting physvid_accounts (liste JSON d'id).
   Liste vide = rien n'est publié : les vidéos sont prêtes et attendent qu'un compte soit choisi.
Setting physvid_off = "1" pour tout arrêter. Setting bv_handle = pseudo écrit sur les éléments des jeux."""
import json, os, random, shutil, subprocess, sys, threading, time, traceback, uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

import db, notify

router = APIRouter()
GAMES_PY = Path(__file__).resolve().parent.parent / "satisfying" / "games.py"
EX_DIR = Path(__file__).resolve().parent / "static" / "bv_examples"   # 1 vidéo exemple par jeu (bv_examples.py)

# Catalogue : id -> (nom affiché, famille, exemple d'origine / description courte)
CATALOG = {
    # BUBBLEVIBE (DA bulles, anglais, pseudo + suspense) — inspirés des 19 TikToks d'exemple du 01/12
    "paint": ("Peindre l'arène", "bubblevibe", "Chaque rebond peint le mur ; mur fini = il devient l'arène (6,1 M de vues)"),
    "bv_rings": ("Anneaux à points de vie", "bubblevibe", "Chaque choc = -1 ; anneau cassé = toutes les bulles ×2 (4,7 M)"),
    "double": ("1 milliard ou ×3 par étage", "bubblevibe", "Course : étages à points de vie, la bulle ×3 contre le milliard (3,7 M)"),
    "heavy": ("Bulle lourde", "bubblevibe", "2× plus lourde chaque seconde, les cordes élastiques claquent (4,9 M)"),
    "focus": ("Ellipse : la porte", "bubblevibe", "Toutes les bulles visent le même point ; la porte tiendra-t-elle ? (430 k)"),
    "carats": ("Diamant 100 carats", "bubblevibe", "Chaque rebond pose un cristal là où il touche (1,3 M)"),
    "reveal": ("Image à deviner", "bubblevibe", "Chaque rebond révèle un morceau d'une image connue : qui est-ce ?"),
    "splits": ("Écrase = ×2", "bubblevibe", "Deux éventails de lames bougent dans le cercle ; chaque balle écrasée = ×2, le cercle éclate (@splitworks)"),
    "wake": ("Réveille la plus grosse", "bubblevibe", "Escalier : chaque bulle réveille la suivante, plus grosse, dès qu'elle la touche, et tout le monde dévale (@only.potatoes)"),
    "wake_quiz": ("Quiz des légumes", "bubblevibe", "Même escalier ; 3 des 11 ne sont pas des légumes, tu les trouves ? (@youbouletube)"),
    "curl": ("Barre qui se courbe", "bubblevibe", "Chaque rebond courbe la barre jusqu'au cercle (1,5 M)"),
    "wheel": ("Triangle → roue", "bubblevibe", "Chaque atterrissage ajoute un coin (2 M)"),
    "path": ("Devine la chanson", "bubblevibe", "Chaque rebond = 1 note d'une mélodie connue (3,8 M)"),
    "maze": ("Course labyrinthe", "bubblevibe", "4 couleurs, la 1re à la sortie gagne (4,8 M)"),
    "crusher": ("Broyeur de bulles", "bubblevibe", "Des lames cassent les bulles en 2 jusqu'à l'éclatement (1,5 M)"),
    "territory": ("Bataille de stratégies", "bubblevibe", "4 stratégies se disputent un cercle (340 k)"),
    "planets": ("Planètes qui fusionnent", "bubblevibe", "Une pale en V écrase les planètes jusqu'au Soleil (2,4 M)"),
    "sculpture": ("Sculpture 3D", "bubblevibe", "Des anneaux de bulles en 3D changent de forme (7,7 M)"),
    # anciens jeux (autres styles)
    "race": ("Course des légumes", "classique", "Course de billes avec personnages et voix française"),
    "merge": ("Fusion des légumes", "classique", "Jeu de fusion jusqu'à la Citrouille Suprême, voix française"),
    "merge_xl": ("Fusion noms à rallonge", "classique", "Fusion d'engins de chantier ou de patates héros, la voix lit leurs noms interminables (@clash2glucide)"),
    "cuts": ("Découpe", "classique", "1 coupe vs 1 000 coupes"),
    "claws": ("Pinces", "classique", "Quelle pince attrape le plus de balles ?"),
    "jaws": ("Mâchoires (particules)", "classique", "1 balle devient 50 000"),
    "needles": ("Aiguilles (particules)", "classique", "Jusqu'à l'explosion"),
    "rings": ("Anneaux néon (ancien)", "classique", "S'échapper des anneaux"),
    "grow": ("Balle qui grossit", "classique", "La balle grossit à chaque rebond"),
    "colors": ("Quelle couleur gagne (ancien)", "classique", "Les balles repeignent les cases"),
}
DEFAULT_WEIGHTS = {g: (1 if fam == "bubblevibe" else 0) for g, (_, fam, _) in CATALOG.items()}
SLOTS = [(13, 0), (18, 0), (22, 30), (10, 0)]   # heure de Paris ; 22 h 30 = après-midi aux États-Unis (public anglophone)
DAYS_AHEAD = 3
STOCK = 3                                        # vidéos prêtes non programmées gardées d'avance
_busy = {"on": False, "msg": "", "game": None, "error": ""}
_last = {"tick": 0.0}
LOG = Path(__file__).resolve().parent / "jobs" / "physvid.log"


def _log(msg):
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%d/%m %H:%M:%S} {msg}\n")
    except Exception:
        pass


def enabled():
    return db.get_setting("physvid_off", "0") != "1"


def handle():
    return db.get_setting("bv_handle", "@bubblevibe") or "@bubblevibe"


def weights():
    try:
        w = json.loads(db.get_setting("bv_games", "") or "{}")
    except Exception:
        w = {}
    out = dict(DEFAULT_WEIGHTS)
    out.update({k: max(0, min(3, int(v))) for k, v in w.items() if k in CATALOG})
    return out


def per_day():
    try:
        return max(1, min(int(db.get_setting("physvid_per_day", "2")), len(SLOTS)))
    except Exception:
        return 2


def accounts():
    try:
        ids = [int(i) for i in json.loads(db.get_setting("physvid_accounts", "[]"))]
    except Exception:
        ids = []
    return [a for a in (db.q("SELECT * FROM accounts WHERE id=?", (i,), one=True) for i in ids)
            if a and a["platform"] in ("tiktok", "youtube", "instagram")]


def _sources():
    out = []
    for s in db.q("SELECT id, status, opts, created_at, title, duration FROM sources ORDER BY created_at"):
        try:
            o = json.loads(s["opts"] or "{}")
        except Exception:
            continue
        if o.get("physvid"):
            s["game"] = o.get("game")
            s["test"] = bool(o.get("test"))
            out.append(s)
    return out


def ready_clips():
    import autopost
    used = autopost._used()
    ids = [s["id"] for s in _sources() if s["status"] == "done" and not s["test"]]
    rows = []
    for sid in ids:
        rows += [c for c in db.q("SELECT * FROM clips WHERE source_id=? AND file IS NOT NULL", (sid,))
                 if c["id"] not in used and autopost.good(c)]
    return sorted(rows, key=lambda c: c["created_at"] or 0)


def _busy_pipeline():
    """Une vidéo en cours de découpe ou un rendu de clip : on ne charge pas le PC en plus."""
    return bool(db.q("SELECT 1 FROM sources WHERE status IN ('running','queued') LIMIT 1", one=True)
                or db.q("SELECT 1 FROM clips WHERE rendering=1 LIMIT 1", one=True))


def _next_game():
    """Tirage selon les poids de l'onglet : le jeu le moins utilisé ces dernières vidéos (rapporté à son poids),
    jamais deux fois le même d'affilée."""
    w = {g: p for g, p in weights().items() if p > 0} or {"paint": 1}
    recent = [s["game"] for s in _sources()[-12:]]
    score = {g: recent.count(g) / p for g, p in w.items()}
    pool = [g for g in w if not recent or g != recent[-1]] or list(w)
    low = min(score[g] for g in pool)
    return random.choice([g for g in pool if score[g] <= low + 1e-9])


def render_one(game=None, test=False):
    import app
    game = game or _next_game()
    seed = random.randint(1, 10 ** 6)
    sid = uuid.uuid4().hex[:10]
    d = app.JOBS_DIR / sid
    d.mkdir(parents=True)
    out = d / "clip_1.mp4"
    _busy.update(msg=f"Rendu « {CATALOG.get(game, (game,))[0]} »", game=game)
    flags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    p = subprocess.run([sys.executable, str(GAMES_PY), game, str(out), str(seed), "--meta", str(d / "meta.json"),
                        "--handle", handle()],
                       cwd=str(GAMES_PY.parent), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                       timeout=3 * 3600, creationflags=flags)
    if p.returncode or not out.exists() or not (d / "meta.json").exists():
        _log(f"rendu raté {game} rc={p.returncode}\n{(p.stderr or '')[-1500:]}")
        _busy["error"] = f"Le rendu de « {CATALOG.get(game, (game,))[0]} » a raté."
        shutil.rmtree(d, ignore_errors=True)
        return None
    m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if not (EX_DIR / f"{game}.mp4").exists():      # 1re vidéo d'un jeu = son exemple dans l'onglet
        try:
            import bv_examples
            bv_examples.make(game, src=out)
        except Exception as e:
            print("physvid exemple:", game, e)
    now = time.time()
    desc = m.get("description") or ""
    if game in CATALOG and CATALOG[game][1] == "bubblevibe":
        desc = f"Follow {handle()} for more satisfying bubbles 🫧"
        if m.get("song") and game != "path":            # « guess the song » : on ne donne pas la réponse
            desc = f"🎵 {m['song']}\n" + desc
    db.x("""INSERT INTO sources(id,filename,duration,status,stage,progress,opts,created_at,title)
            VALUES(?,?,?,?,?,?,?,?,?)""",
         (sid, f"BUBBLEVIBE – {game}.mp4", m["duration"], "done", "Terminé", 1,
          db.dumps({"physvid": True, "game": game, "seed": seed, "n": 1, "test": test}), now, m["title"]))
    db.x("""INSERT INTO clips(source_id,idx,title,description,hashtags,score,start,end,file,thumb,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
         (sid, 0, m["title"], desc, m.get("tags") or "#satisfying #fyp", 9, 0, m["duration"],
          "clip_1.mp4", m.get("thumb"), now, now))
    return sid


def free_slots(accs):
    import autopost
    now, out = time.time(), []
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for k in range(DAYS_AHEAD + 1):
        day = base + timedelta(days=k)
        taken = [t for a in accs for t in autopost._day_taken(a["id"], day.timestamp())]
        mine = _mine(day.timestamp())
        left = per_day() - mine
        for h, m in SLOTS:
            if left <= 0:
                break
            ts = day.replace(hour=h, minute=m).timestamp()
            if ts < now + 45 * 60 or any(abs(ts - t) < autopost.MIN_GAP for t in taken):
                continue
            out.append(ts)
            taken.append(ts)
            left -= 1
    return sorted(out)


def _mine(d0):
    ids = {s["id"] for s in _sources()}
    rows = db.q("""SELECT DISTINCT clip_id, source_id FROM studio_queue WHERE when_ts>=? AND when_ts<?
                   AND status IN ('waiting','sending','verify','sent')""", (d0, d0 + 86400))
    rows += db.q("""SELECT DISTINCT p.clip_id, c.source_id FROM publications p JOIN clips c ON c.id=p.clip_id
                    WHERE p.status NOT IN ('failed','cancelled','removed') AND p.scheduled_at>=? AND p.scheduled_at<?""",
                 (d0, d0 + 86400))
    return len({r["clip_id"] for r in rows if r["source_id"] in ids})


def plan():
    import autopost
    accs = accounts()
    if not accs:
        return 0
    n, lines = 0, []
    for ts, c in zip(free_slots(accs), ready_clips()):
        if autopost._send(c["source_id"], accs, [c], [ts]):
            n += 1
            lines.append(f"{datetime.fromtimestamp(ts):%d/%m %H h%M} « {c['title'][:40]} »")
    if n:
        notify.send("published", f"{n} vidéo{'s' if n > 1 else ''} BUBBLEVIBE programmée{'s' if n > 1 else ''}",
                    " · ".join(lines[:4]), "#/bubblevibe", "calendar")
    return n


def run(force=False, game=None, test=False):
    if _busy["on"]:
        return
    _busy.update(on=True, error="")
    try:
        if game:                                   # rendu demandé depuis l'onglet (bouton « Tester »)
            if render_one(game, test=test):
                _log(f"test ok {game}")
        else:
            accs = accounts()
            need = len(free_slots(accs)) if accs else 0
            if len(ready_clips()) < need + STOCK and (force or not _busy_pipeline()):
                render_one()  # une seule par passage (10 min) : le PC reste libre pour le reste
        _busy["msg"] = "Programmation"
        plan()
    except Exception as e:
        _log("erreur " + traceback.format_exc())
        _busy["error"] = f"Erreur : {e}"
    finally:
        _busy.update(on=False, msg="", game=None)   # garde "error" pour l'afficher dans l'onglet


def tick():
    """Toutes les 10 min : stock de vidéos prêtes + 3 jours programmés sur les comptes choisis."""
    if enabled() and not _busy["on"] and time.time() - _last["tick"] > 600:
        _last["tick"] = time.time()
        threading.Thread(target=run, daemon=True).start()


def _video(s):
    c = db.q("SELECT id, title, thumb, file FROM clips WHERE source_id=? ORDER BY idx LIMIT 1", (s["id"],), one=True) or {}
    pubs = db.q("SELECT a.name, a.platform, p.status, p.scheduled_at FROM publications p JOIN accounts a ON a.id=p.account_id "
                "WHERE p.clip_id=?", (c.get("id"),)) if c else []
    q = db.q("SELECT when_ts, status FROM studio_queue WHERE clip_id=? AND status IN ('waiting','sending','verify','sent')",
             (c.get("id"),)) if c else []
    return {"id": s["id"], "game": s["game"], "name": CATALOG.get(s["game"], (s["game"],))[0], "title": s["title"],
            "duration": s["duration"], "created": s["created_at"], "test": s["test"],
            "video": f"/files/{s['id']}/clip_1.mp4" if c.get("file") else None,
            "thumb": f"/files/{s['id']}/{c['thumb']}" if c.get("thumb") else None,
            "planned": [{"account": p["name"], "platform": p["platform"], "status": p["status"], "at": p["scheduled_at"]} for p in pubs]
                       + [{"account": "TikTok Studio", "platform": "tiktok", "status": r["status"], "at": r["when_ts"]} for r in q]}


@router.get("/api/physvid")
def physvid_state():
    accs = accounts()
    w = weights()
    return {"on": enabled(), "busy": _busy, "handle": handle(),
            "accounts": [{"id": a["id"], "name": a["name"], "platform": a["platform"]} for a in accs],
            "per_day": per_day(), "ready": len(ready_clips()), "stock": STOCK,
            "free_slots": [datetime.fromtimestamp(t).strftime("%d/%m %H:%M") for t in free_slots(accs)] if accs else [],
            "catalog": [{"id": g, "name": n, "family": f, "desc": d, "weight": w.get(g, 0),
                         "example": f"/bv_examples/{g}.mp4" if (EX_DIR / f"{g}.mp4").exists() else None,
                         "example_thumb": f"/bv_examples/{g}.jpg" if (EX_DIR / f"{g}.jpg").exists() else None}
                        for g, (n, f, d) in CATALOG.items()],
            "videos": [_video(s) for s in reversed(_sources()[-40:]) if s["status"] == "done"]}


@router.post("/api/physvid/run")
def physvid_run():
    _last["tick"] = time.time()
    threading.Thread(target=run, kwargs={"force": True}, daemon=True).start()
    return {"ok": True}


@router.post("/api/physvid/render")
def physvid_render(body: dict = Body(...)):
    """{"game": "paint"} : fabrique tout de suite une vidéo de ce jeu (test, pas publiée automatiquement)."""
    g = body.get("game")
    if g not in CATALOG:
        raise HTTPException(400, "Jeu inconnu")
    if _busy["on"]:
        raise HTTPException(409, "Un rendu est déjà en cours, réessaie dans un moment.")
    threading.Thread(target=run, kwargs={"game": g, "test": bool(body.get("test", True))}, daemon=True).start()
    return {"ok": True}


@router.post("/api/physvid/video/{sid}/keep")
def physvid_keep(sid: str):
    """Une vidéo de test passe dans le stock publiable."""
    s = db.q("SELECT opts FROM sources WHERE id=?", (sid,), one=True)
    if not s:
        raise HTTPException(404)
    o = json.loads(s["opts"] or "{}")
    o["test"] = False
    db.x("UPDATE sources SET opts=? WHERE id=?", (db.dumps(o), sid))
    return {"ok": True}


@router.post("/api/physvid/settings")
def physvid_settings(body: dict = Body(...)):
    """{"accounts": [id, ...], "per_day": 2, "off": false, "handle": "@bubblevibe", "games": {"paint": 2, ...}}"""
    if "accounts" in body:
        db.set_setting("physvid_accounts", json.dumps([int(i) for i in body["accounts"] or []]))
    if "per_day" in body:
        db.set_setting("physvid_per_day", str(int(body["per_day"])))
    if "off" in body:
        db.set_setting("physvid_off", "1" if body["off"] else "0")
    if "handle" in body:
        h = str(body["handle"] or "").strip().replace(" ", "")[:30]
        db.set_setting("bv_handle", (h if h.startswith("@") else "@" + h) if h else "@bubblevibe")
    if "games" in body:
        w = weights()
        w.update({k: max(0, min(3, int(v))) for k, v in (body["games"] or {}).items() if k in CATALOG})
        db.set_setting("bv_games", json.dumps(w))
    return physvid_state()
