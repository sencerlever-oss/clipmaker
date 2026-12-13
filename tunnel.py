"""Tunnel Cloudflare « quick tunnel » : adresse https publique temporaire, sans compte ni domaine."""
import os, re, subprocess, threading, time, urllib.request
from pathlib import Path

EXE = Path(__file__).parent / "bin" / "cloudflared.exe"
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

_proc = None
_state = {"status": "stopped", "url": None, "error": None, "started_at": None}


# pas dans le dépôt GitHub (55 Mo) : téléchargé la première fois depuis la page officielle de Cloudflare
DL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"


def available() -> bool:
    return EXE.exists() or os.name == "nt"


def ensure():
    if EXE.exists():
        return
    EXE.parent.mkdir(exist_ok=True)
    tmp = EXE.with_suffix(".part")
    urllib.request.urlretrieve(DL, tmp)
    os.replace(tmp, EXE)


def status() -> dict:
    global _proc
    if _proc and _proc.poll() is not None and _state["status"] in ("running", "starting"):
        _state.update(status="stopped", url=None, error=_state["error"] or "Le tunnel s'est arrêté.")
        _proc = None
    return dict(_state, available=available())


def _reader(proc):
    for line in proc.stderr:
        m = URL_RE.search(line)
        if m and not _state["url"]:
            _state.update(status="running", url=m.group(0), error=None)
        if "failed to" in line.lower() and "error" in line.lower() and not _state["url"]:
            _state["error"] = line.strip()[-200:]


def start(port=8000):
    global _proc
    try:
        ensure()
    except Exception as e:
        raise RuntimeError(f"Impossible de télécharger cloudflared.exe ({str(e)[:80]}). Mets-le à la main dans le dossier bin.")
    if _proc and _proc.poll() is None:
        return status()
    _state.update(status="starting", url=None, error=None, started_at=time.time())
    _proc = subprocess.Popen(
        [str(EXE), "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="ignore",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    threading.Thread(target=_reader, args=(_proc,), daemon=True).start()
    for _ in range(60):  # attend l'adresse (quelques secondes)
        time.sleep(0.5)
        if _state["url"] or _proc.poll() is not None:
            break
    return status()


def stop():
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(5)
        except Exception:
            _proc.kill()
    _proc = None
    _state.update(status="stopped", url=None, started_at=None)
    return status()
