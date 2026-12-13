"""Montage automatique léger : zooms calés sur la voix. N'altère jamais le découpage, le son ni la durée :
seule l'image de la vidéo est agrandie ; le titre et les sous-titres, posés par-dessus, ne bougent pas."""
import re, subprocess, tempfile, wave
from pathlib import Path

import numpy as np

# amp = agrandissement max (0,06 = +6 %), gap = écart mini entre deux zooms (s), drift = poussée lente sur tout le clip
LEVELS = {
    "light": {"amp": 0.055, "gap": 6.5, "drift": 0.0, "label": "Léger"},
    "normal": {"amp": 0.09, "gap": 4.8, "drift": 0.025, "label": "Normal"},
    "dynamic": {"amp": 0.13, "gap": 3.4, "drift": 0.045, "label": "Dynamique"},
}
RIN, ROUT = 0.20, 0.45  # montée rapide (punch), retour plus doux


# ---------- énergie de la voix ----------
def _rms(outdir: Path, start, end, step=0.05):
    wav = outdir / "audio.wav"
    if not wav.exists():
        return None
    with wave.open(str(wav)) as w:
        sr = w.getframerate()
        w.setpos(max(0, int(start * sr)))
        raw = w.readframes(int((end - start) * sr))
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    n = max(1, int(sr * step))
    k = len(x) // n
    if k < 4:
        return None
    return np.sqrt((x[: k * n].reshape(k, n) ** 2).mean(axis=1))  # un point toutes les 50 ms


def _z(env, a, b, step=0.05):
    """Énergie moyenne sur [a, b] en écarts-types par rapport au reste du clip."""
    seg = env[int(a / step): max(int(a / step) + 1, int(b / step))]
    if not len(seg):
        return 0.0
    mu, sd = float(env.mean()), float(env.std()) or 1e-6
    return (float(seg.mean()) - mu) / sd


# ---------- plan des zooms ----------
def plan(outdir: Path, start, end, words, level):
    """Retourne {"events": [{"t", "hold", "amp"}], "drift": float, "dur": float} ou None si désactivé."""
    cfg = LEVELS.get(level)
    dur = end - start
    if not cfg or dur < 5 or not words:
        return None
    env = _rms(outdir, start, end)
    # phrases : on coupe sur une pause > 0,35 s ou une ponctuation forte
    phrases, cur = [], [words[0]]
    for prev, w in zip(words, words[1:]):
        if w["s"] - prev["e"] > 0.35 or re.search(r"[.!?…]$", prev["w"]):
            phrases.append(cur); cur = []
        cur.append(w)
    phrases.append(cur)
    cands = []
    last_end = 0.0
    for p in phrases:
        t0, t1 = p[0]["s"], p[-1]["e"]
        L = t1 - t0
        pause = t0 - last_end
        last_end = t1
        if L < 0.8:
            continue
        score = (_z(env, t0, t0 + 0.6) if env is not None else 0.0)
        score += 1.0 if pause >= 0.5 else 0.0
        score += 0.7 if re.search(r"[?!]$", p[-1]["w"]) else 0.0
        score += 0.3 if 1.5 <= L <= 4.5 else 0.0
        cands.append({"t": t0, "hold": min(max(L - RIN, 0.9), 2.6), "score": score})
        if env is not None:  # mot martelé au milieu d'une phrase : zoom court
            for w in p[2:-1]:
                zz = _z(env, w["s"], w["e"])
                if zz > 1.6 and len(w["w"]) > 2:
                    cands.append({"t": w["s"], "hold": 1.0, "score": zz + 0.2})
    # sélection : meilleurs scores d'abord, jamais deux zooms trop proches, rien au tout début / à la toute fin
    chosen = []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if c["t"] < 1.0 or c["t"] > dur - 1.6:
            continue
        if all(abs(c["t"] - o["t"]) >= cfg["gap"] for o in chosen):
            chosen.append(c)
    chosen.sort(key=lambda c: c["t"])
    events = []
    for i, c in enumerate(chosen):
        nxt = chosen[i + 1]["t"] if i + 1 < len(chosen) else dur
        hold = min(c["hold"], nxt - c["t"] - RIN - ROUT - 0.25, dur - c["t"] - RIN - ROUT - 0.1)
        if hold < 0.5:
            continue
        events.append({"t": round(c["t"], 2), "hold": round(hold, 2),
                       "amp": round(cfg["amp"] * (1.0, 0.8, 0.92)[i % 3], 4)})  # variation : pas de rythme mécanique
    if not events and not cfg["drift"]:
        return None
    return {"events": events, "drift": cfg["drift"], "dur": dur}


# ---------- visage à suivre ----------
def focus_point(ffmpeg, src: Path, start, end, model: Path):
    """Centre (fx, fy) normalisé des visages vus dans le clip ; (0.5, 0.45) par défaut."""
    try:
        import cv2
        centers = []
        with tempfile.TemporaryDirectory() as tmp:
            for i, f in enumerate((0.2, 0.5, 0.8)):
                p = Path(tmp) / f"{i}.jpg"
                subprocess.run([ffmpeg, "-y", "-ss", f"{start + (end - start) * f:.1f}", "-i", str(src), "-frames:v", "1",
                                "-vf", "scale=640:-2", str(p)], capture_output=True)
                img = cv2.imread(str(p))
                if img is None:
                    continue
                h, w = img.shape[:2]
                det = cv2.FaceDetectorYN.create(str(model), "", (w, h), 0.75)
                _, faces = det.detect(img)
                if faces is None or not len(faces):
                    continue
                big = max(float(fc[2]) for fc in faces)
                grp = [fc for fc in faces if float(fc[2]) >= 0.6 * big]  # le plus grand visage (+ ses voisins de même taille)
                centers.append((sum((fc[0] + fc[2] / 2) for fc in grp) / len(grp) / w,
                                sum((fc[1] + fc[3] / 2) for fc in grp) / len(grp) / h))
        if centers:
            fx = sum(c[0] for c in centers) / len(centers)
            fy = sum(c[1] for c in centers) / len(centers)
            return float(min(max(fx, 0.25), 0.75)), float(min(max(fy, 0.25), 0.7))
    except Exception:
        pass
    return 0.5, 0.45


# ---------- expressions ffmpeg ----------
def _sm(x):
    return f"(({x})*({x})*(3-2*({x})))"  # smoothstep


def zoom_expr(p, tshift=0.0, delay=0.0, hook_amp=0.0):
    """Z(t) : 1 + poussée lente + une « bosse » douce par zoom (montée rapide, palier, retour).
    `delay` : le clip commence après une ouverture choc de `delay` s (zoomée de `hook_amp`)."""
    t = f"max(t-{delay:.3f},0)" if delay else (f"(t+{tshift:.3f})" if tshift else "t")
    terms = [f"{p['drift']:.4f}*{t}/{p['dur']:.2f}"] if p["drift"] else []
    if delay and hook_amp:
        terms.append(f"{hook_amp:.3f}*lt(t,{delay:.3f})")
    for e in p["events"]:
        up = f"clip(({t}-{e['t']})/{RIN},0,1)"
        down = f"clip(({t}-{e['t'] + RIN + e['hold']})/{ROUT},0,1)"
        terms.append(f"{e['amp']}*{_sm(up)}*(1-{_sm(down)})")
    return "1+" + "+".join(terms) if terms else "1"


def video_size(ffmpeg, src: Path):
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", str(src)], capture_output=True, text=True, errors="ignore")
    m = re.search(r"Video:.*?,\s(\d{2,5})x(\d{2,5})", r.stderr)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def zoom_spec(outdir, ffmpeg, src, start, end, words, style, face_model, tshift=0.0):
    """Tout ce qu'il faut à ffmpeg pour zoomer, ou None si le montage est désactivé pour ce clip."""
    m = (style or {}).get("montage") or {}
    p = plan(outdir, start, end, words, m.get("level", "off"))
    if not p:
        return None
    fx, fy = focus_point(ffmpeg, src, start, end, face_model) if m.get("faces", True) else (0.5, 0.45)
    sw, sh = video_size(ffmpeg, src)
    return {"Z": zoom_expr(p, tshift), "fx": fx, "fy": fy, "sw": sw, "sh": sh, "plan": p}
