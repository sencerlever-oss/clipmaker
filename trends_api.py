"""API de la page Tendances."""
import json, threading

from fastapi import APIRouter, Body, HTTPException

import db, trends

router = APIRouter()
trends.init()
trends.seed_if_empty()


@router.get("/api/trends")
def get_trends(kind: str = "all", days: int = 60, channel: str = "", niche: str = ""):
    days = max(1, min(int(days), 90))
    chans = db.q("SELECT * FROM trend_channels WHERE rights != 'cc' ORDER BY name COLLATE NOCASE")
    counts = {r["channel_id"]: r["n"] for r in db.q("SELECT channel_id, COUNT(*) n FROM trend_videos GROUP BY channel_id")}
    for c in chans:
        c["videos"] = counts.get(c["id"], 0)
    active = trends.active_niches()
    vids = trends.ranked(kind, days, channel, niche)
    if kind == "niche":  # seulement les niches encore choisies
        names = {n["name"] for n in active}
        vids = [v for v in vids if v["niche"] in names]
    return {"videos": vids[:150], "channels": chans, "status": trends.status(),
            "niches": active, "catalog": list(trends.NICHES),
            "rights": trends.RIGHTS,
            "topics": json.loads(db.get_setting("trend_cc_topics") or "null") or trends.CC_TOPICS}


@router.post("/api/trends/refresh")
def refresh():
    if trends.status()["on"]:
        return {"ok": True, "already": True}
    trends.refresh_async()
    return {"ok": True}


@router.post("/api/trends/channels")
def add_channel(body: dict = Body(...)):
    h = str(body.get("channel") or "").strip()
    if not h:
        raise HTTPException(400, "Donne le lien ou le @nom de la chaîne.")
    rights = body.get("rights") if body.get("rights") in trends.RIGHTS else "unknown"
    try:
        cid = trends.refresh_channel(h, rights)
    except Exception as e:
        raise HTTPException(400, f"Chaîne introuvable : {str(e)[:150]}")
    db.update("trend_channels", cid, rights=rights)
    return {"id": cid}


@router.patch("/api/trends/channels/{cid}")
def set_rights(cid: str, body: dict = Body(...)):
    if body.get("rights") not in trends.RIGHTS:
        raise HTTPException(400)
    db.update("trend_channels", cid, rights=body["rights"])
    return {"ok": True}


@router.delete("/api/trends/channels/{cid}")
def remove_channel(cid: str):
    db.x("DELETE FROM trend_videos WHERE channel_id=? AND license IS NULL", (cid,))
    db.x("DELETE FROM trend_channels WHERE id=?", (cid,))
    return {"ok": True}


@router.post("/api/trends/topics")
def set_topics(body: dict = Body(...)):
    topics = [str(t).strip()[:40] for t in body.get("topics") or [] if str(t).strip()][:12]
    db.set_setting("trend_cc_topics", json.dumps(topics or trends.CC_TOPICS, ensure_ascii=False))
    return {"ok": True}


@router.post("/api/trends/niches")
def set_niches(body: dict = Body(...)):
    """body.niches = [{"name": str, "queries": [str] (facultatif, pour une niche perso)}]"""
    out = []
    for n in body.get("niches") or []:
        name = str(n.get("name") or "").strip()[:50]
        if not name or any(o["name"] == name for o in out):
            continue
        item = {"name": name}
        if name not in trends.NICHES:
            qs = [str(q).strip()[:60] for q in (n.get("queries") or [name]) if str(q).strip()][:3]
            item["queries"] = qs or [name]
        out.append(item)
    before = {n["name"] for n in trends.active_niches()}
    db.set_setting("trend_niches", json.dumps(out[:15], ensure_ascii=False))
    new = [n["name"] for n in out[:15] if n["name"] not in before]
    if new:  # les niches ajoutées sont relevées tout de suite
        threading.Thread(target=trends.refresh_niches, args=(set(new),), daemon=True).start()
    return {"ok": True, "count": len(out), "new": new}