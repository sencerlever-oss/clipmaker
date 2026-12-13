"""Sons d'intro des clips, synthétisés localement (aucun fichier téléchargé, aucun droit d'auteur).
Chaque son commence au tout début du clip, en même temps que le flash blanc."""
import wave
from pathlib import Path

import numpy as np

DIR = Path(__file__).parent / "assets" / "sfx"
SR = 48000
SOUNDS = {"whoosh": "Whoosh", "impact": "Impact", "clic": "Déclic photo"}


def _lowpass(x, fc):
    """Passe-bas à une pôle, fréquence de coupure variable dans le temps (tableau ou nombre)."""
    fc = np.broadcast_to(np.asarray(fc, dtype=np.float64), x.shape)
    a = 1 - np.exp(-2 * np.pi * fc / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc += a[i] * (x[i] - acc)
        y[i] = acc
    return y


def _whoosh(rng):
    n = int(0.75 * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    cut = 7000 * np.exp(-t / 0.22) + 500  # le souffle descend dans les graves : effet de passage
    band = _lowpass(noise, cut) - _lowpass(noise, cut * 0.25)
    env = (1 - np.exp(-t / 0.012)) * np.exp(-t / 0.2)
    body = np.sin(2 * np.pi * np.cumsum(140 * np.exp(-t / 0.3) + 50) / SR) * np.exp(-t / 0.12) * 0.35
    return band * env * 2.2 + body


def _impact(rng):
    n = int(1.0 * SR)
    t = np.arange(n) / SR
    freq = 38 + 70 * np.exp(-t / 0.06)  # coup grave qui chute
    boom = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t / 0.32)
    crack = _lowpass(rng.standard_normal(n), 3500) * np.exp(-t / 0.025) * 1.4
    tail = _lowpass(rng.standard_normal(n), 900) * np.exp(-t / 0.35) * 0.25
    return boom + crack + tail


def _clic(rng):
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for start, amp in ((0.0, 1.0), (0.07, 0.7)):  # deux claquements : ouverture puis fermeture
        tt = t - start
        on = tt >= 0
        hp = rng.standard_normal(n) - _lowpass(rng.standard_normal(n), 2500)
        out += np.where(on, hp * np.exp(-np.clip(tt, 0, None) / 0.008) * amp, 0)
    return out


def path(name):
    """Chemin du fichier .wav (créé au premier usage)."""
    if name not in SOUNDS:
        return None
    p = DIR / f"{name}.wav"
    if not p.exists():
        DIR.mkdir(parents=True, exist_ok=True)
        rng = np.random.default_rng(7)
        x = {"whoosh": _whoosh, "impact": _impact, "clic": _clic}[name](rng)
        x = x / (np.abs(x).max() + 1e-9) * 0.89
        fade = int(0.02 * SR)
        x[-fade:] *= np.linspace(1, 0, fade)
        pcm = (np.stack([x, x], axis=1) * 32767).astype(np.int16)
        tmp = p.with_suffix(".tmp")
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        tmp.replace(p)
    return p
