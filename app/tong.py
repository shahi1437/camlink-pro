"""Tong dokan (v4.0.0): group tables of up to 6 real people.

Text for everyone; video is a mesh between at most 4 members who each tapped
"join video" themselves. Same filters, strikes, reports and bans as 1-to-1.
"""
import asyncio
import json
import random
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from . import moderation
from .models import now
from .play import CHAI_QUESTIONS

router = APIRouter(tags=["tong"])
MAX_SEATS, MAX_VIDEO, MAX_TABLES = 6, 4, 500
MUGS = [("🔴", "লাল কাপ"), ("🔵", "নীল কাপ"), ("🟢", "সবুজ কাপ"),
        ("🟡", "হলুদ কাপ"), ("🟣", "বেগুনি কাপ"), ("🟠", "কমলা কাপ")]
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


@dataclass
class Member:
    conn_id: str
    ws: WebSocket
    loop: object
    seat: int
    anon_hash: str
    ip_hash: str
    district: str = ""
    video_banned: bool = False
    video: bool = False
    recent: list = field(default_factory=list)
    last_shot: float = 0.0
    reported_by: set = field(default_factory=set)

    def public(self):
        return {"id": self.conn_id, "icon": MUGS[self.seat][0], "name": MUGS[self.seat][1],
                "district": self.district, "video": self.video}


@dataclass
class Table:
    code: str
    public: bool
    members: dict = field(default_factory=dict)
    log: deque = field(default_factory=lambda: deque(maxlen=30))


_tables: dict[str, Table] = {}
_lock = threading.Lock()


def tong_stats() -> dict:
    with _lock:
        return {"tables": len(_tables), "people": sum(len(t.members) for t in _tables.values())}


def _take_seat(code: str, private: bool, build):
    """Find or open a table. Returns (table, member) or an error word."""
    from .stranger import _blocked
    with _lock:
        def fits(t, who):
            return len(t.members) < MAX_SEATS and not any(
                m.anon_hash == who or frozenset((m.anon_hash, who)) in _blocked
                for m in t.members.values())
        who = build["anon_hash"]
        if code:
            table = _tables.get(code)
            if not table:
                return "missing"
            if not fits(table, who):
                return "full"
        else:
            table = None
            if not private:  # fill the liveliest table first
                table = max((t for t in _tables.values() if t.public and fits(t, who)),
                            key=lambda t: len(t.members), default=None)
            if table is None:
                if len(_tables) >= MAX_TABLES:
                    return "full"
                table = Table("".join(secrets.choice(_ALPHABET) for _ in range(6)), not private)
                _tables[table.code] = table
        seat = random.choice([i for i in range(MAX_SEATS)
                              if i not in {m.seat for m in table.members.values()}])
        me = Member(seat=seat, **build)
        table.members[me.conn_id] = me
        return table, me


@router.websocket("/ws/tong")
async def ws_tong(websocket: WebSocket, ticket: str = "", room: str = "", private: int = 0):
    from .stranger import (REACTIONS, _ice_servers, _send, add_strike, contains_contact_info,
                           file_report, use_ticket)
    rec = use_ticket(ticket)
    if not rec:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    seat = _take_seat(room.strip().upper()[:6], bool(private), {
        "conn_id": secrets.token_hex(6), "ws": websocket, "loop": asyncio.get_running_loop(),
        "anon_hash": rec["anon_hash"], "ip_hash": rec["ip_hash"], "district": rec["district"],
        "video_banned": rec["video_banned"]})
    if isinstance(seat, str):
        await websocket.send_json({"type": "tong_error", "reason": seat})
        await websocket.close(code=4404)
        return
    table, me = seat

    async def tell(msg, skip=None, video_only=False):
        for m in list(table.members.values()):
            if m is not skip and (m.video or not video_only):
                await _send(m, msg)

    async def roster():
        members = [m.public() for m in list(table.members.values())]
        for m in list(table.members.values()):
            await _send(m, {"type": "tong_table", "code": table.code, "public": table.public,
                            "you": m.conn_id, "members": members, "seats": MAX_SEATS})

    times: list[float] = []
    try:
        await roster()
        await tell({"type": "tong_note", "text": f"{MUGS[me.seat][0]} {MUGS[me.seat][1]} এসে বসল"}, skip=me)
        while True:
            raw = await websocket.receive_text()
            ts = time.time()
            times = [x for x in times if ts - x < 10] + [ts]
            if len(times) > 100 or len(raw) > 500_000:
                await websocket.close(code=4429)
                return
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            kind = msg.get("type")
            if kind == "ping":
                await _send(me, {"type": "pong"})
            elif kind == "chat":
                text = str(msg.get("text", "")).strip()[:500]
                if not text:
                    continue
                verdict = moderation.check(text)
                me.recent = [x for x in me.recent if ts - x < 5] + [ts]
                if len(me.recent) > 6:
                    await _send(me, {"type": "filtered", "message": "🐢 একটু আস্তে লিখুন"})
                elif verdict:
                    count = add_strike(me.anon_hash, verdict.strikes)
                    await _send(me, {"type": "strike", "message": verdict.message +
                                     (f" · সতর্কতা {count}/3" if count < 3 else " · ২৪ ঘণ্টা বন্ধ")})
                    if count >= 3:
                        await websocket.close(code=4403)
                        return
                elif contains_contact_info(text):
                    await _send(me, {"type": "filtered",
                                     "message": "নিরাপত্তার জন্য নম্বর, email বা link পাঠানো যাবে না"})
                else:
                    table.log.append({"by": me.conn_id, "text": text, "at": now().isoformat()})
                    await tell({"type": "tong_chat", "from": me.conn_id, "text": text}, skip=me)
            elif kind == "reaction" and str(msg.get("emoji", "")) in REACTIONS:
                await tell({"type": "reaction", "emoji": msg["emoji"]}, skip=me)
            elif kind == "shot" and ts - me.last_shot > 10:
                me.last_shot = ts
                await tell({"type": "tong_note", "text": f"📸 {MUGS[me.seat][0]} {MUGS[me.seat][1]} screenshot নেওয়ার চেষ্টা করেছে"}, skip=me)
            elif kind == "topic":
                await tell({"type": "tong_note", "text": "☕ " + random.choice(CHAI_QUESTIONS)})
            elif kind == "video_join" and not me.video:
                if me.video_banned:
                    await _send(me, {"type": "video_banned"})
                elif sum(m.video for m in table.members.values()) >= MAX_VIDEO:
                    await _send(me, {"type": "filtered", "message": f"Video-তে {MAX_VIDEO} জনের জায়গা, এখন ভরা"})
                else:
                    others = [m.conn_id for m in table.members.values() if m.video]
                    me.video = True
                    # newcomer offers to everyone already on video
                    await _send(me, {"type": "tong_video", "peers": others, "iceServers": _ice_servers()})
                    await roster()
            elif kind == "video_leave" and me.video:
                me.video = False
                await tell({"type": "tong_peer_left", "id": me.conn_id}, skip=me)
                await roster()
            elif kind in ("offer", "answer", "ice") and me.video:
                peer = table.members.get(str(msg.get("to", "")))
                if peer and peer.video:  # signalling only between people who both joined video
                    await _send(peer, {k: msg[k] for k in ("type", "sdp", "candidate") if k in msg}
                                | {"from": me.conn_id})
            elif kind == "report":
                target = table.members.get(str(msg.get("id", "")))
                if not target or target is me or me.conn_id in target.reported_by:
                    continue
                target.reported_by.add(me.conn_id)
                snapshot = [{"from": "reported" if x["by"] == target.conn_id else "reporter"
                             if x["by"] == me.conn_id else "other", "text": x["text"], "at": x["at"]}
                            for x in list(table.log)[-15:]]
                file_report(me, target, str(msg.get("reason", "abuse")), str(msg.get("frame", "")),
                            snapshot, "T" + table.code, target.district)
                await _send(me, {"type": "tong_reported", "id": target.conn_id})
                if len(target.reported_by) >= 2:  # two people agree: lose the seat now
                    await _send(target, {"type": "tong_error", "reason": "removed"})
                    if target.loop is asyncio.get_running_loop():
                        await target.ws.close(code=4403)
    except WebSocketDisconnect:
        pass
    except RuntimeError:  # socket closed under us (removed from the table)
        pass
    finally:
        with _lock:
            table.members.pop(me.conn_id, None)
            if not table.members:
                _tables.pop(table.code, None)
        await tell({"type": "tong_peer_left", "id": me.conn_id})
        await tell({"type": "tong_note", "text": f"{MUGS[me.seat][0]} {MUGS[me.seat][1]} উঠে গেল"})
        await roster()
