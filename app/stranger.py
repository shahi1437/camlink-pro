"""Stranger mode (v3.1.0) — Two Strangers BD-like anonymous random chat.

Anonymous text chat, no account. Safety rules:
- 18+ confirmation required before a queue ticket is issued.
- Phone numbers / emails / links / social handles are filtered server-side
  and never delivered to the stranger.
- Report (with a short message snapshot for moderation) + block
  (blocked pair is never matched again while the server runs).
- Video is OFF by default and starts only when BOTH sides tap
  "Allow camera". Visible LIVE banner on both sides, either side can
  stop instantly, and there is NO recording in stranger mode.
- The existing owner/guest invite system is untouched; this module only
  shares the TURN/STUN env config, handed out solely at the moment both
  strangers have consented to video.
"""
import asyncio, json, os, re, secrets, threading, time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .db import SessionLocal
from .models import StrangerReport, now
from .ratelimit import rate_limit, client_ip_from
from .security import hash_ip, hash_token, new_token

router = APIRouter(tags=["stranger"])

INTERESTS = {"cricket", "music", "study", "tech", "movie", "travel",
             "food", "gaming", "books", "football", "art", "business"}
REPORT_REASONS = {"abuse", "spam", "sexual", "scam", "underage", "other"}
MAX_TEXT = 1000

# ---------------- contact-info filter ----------------
_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_URL_RE = re.compile(
    r"(https?://|www\.|\b[\w-]+\.(com|net|org|bd|io|me|xyz|info|site|online|live|app|co|tv|gg)\b)",
    re.I)
_HANDLE_RE = re.compile(
    r"(facebook|instagram|telegram|whatsapp|imo|messenger|tiktok|snapchat|"
    r"ফেসবুক|ইনস্টাগ্রাম|টেলিগ্রাম|হোয়াটসঅ্যাপ|ইমো)\s*(id|আইডি|:|-|=|/)", re.I)


def contains_contact_info(text: str) -> bool:
    """True if the message tries to share a phone/email/link/handle.
    Bangla digits and spaced/dashed numbers are normalised first."""
    t = (text or "").translate(_BN_DIGITS)
    if _EMAIL_RE.search(t) or _URL_RE.search(t) or _HANDLE_RE.search(t):
        return True
    digits = re.sub(r"[\s\-().]", "", t)
    if re.search(r"(\+?880|0)1[3-9]\d{8}", digits):      # BD mobile
        return True
    if re.search(r"\+\d{7,15}", digits):                  # international
        return True
    if re.search(r"\d{7,}", digits):                      # any long number run
        return True
    return False


def country_from(request: Request) -> str:
    """Country from CDN/proxy header when present (Cloudflare/Vercel style).
    Render does not set one by default, so this is often '' (unknown) and
    the user's own Bangladesh/worldwide choice drives matching."""
    for h in ("cf-ipcountry", "x-vercel-ip-country", "x-country-code"):
        v = (request.headers.get(h) or "").strip().upper()
        if re.fullmatch(r"[A-Z]{2}", v) and v not in ("XX", "T1"):
            return v
    return ""


def _ice_servers() -> list:
    servers = [{"urls": [u.strip() for u in os.environ.get(
        "STUN_URL", "stun:stun.l.google.com:19302,stun:stun1.l.google.com:19302"
    ).split(",") if u.strip()]}]
    turn_urls = os.environ.get("TURN_URL") or os.environ.get("TURN_URLS") or ""
    if turn_urls:
        servers.append({
            "urls": [u.strip() for u in turn_urls.split(",") if u.strip()],
            "username": os.environ.get("TURN_USERNAME") or os.environ.get("TURN_USER", ""),
            "credential": os.environ.get("TURN_CREDENTIAL") or os.environ.get("TURN_PASSWORD", "")})
    return servers


# ---------------- in-memory matchmaking state ----------------
@dataclass
class StrangerUser:
    conn_id: str
    ws: WebSocket
    loop: object
    country: str = ""
    scope: str = "world"          # "bd" = Bangladesh partner only
    interests: set = field(default_factory=set)
    ip_hash: str = ""
    anon_hash: str = ""           # hashed client anon id (block persistence)
    partner_id: str = ""
    state: str = "waiting"        # waiting | chatting | ended
    video_consent: bool = False
    joined_at: float = field(default_factory=time.time)


_users: dict[str, StrangerUser] = {}
_waiting: list[str] = []                       # conn_ids, longest first
_blocked: set[frozenset] = set()               # frozenset({anon_hash, anon_hash})
_pair_messages: dict[frozenset, deque] = {}    # last messages, for reports
_tickets: dict[str, tuple] = {}                # hashed ticket -> join info
_lock = threading.Lock()


def online_count() -> int:
    return len(_users)


def stranger_stats() -> dict:
    with _lock:
        return {"online": len(_users), "waiting": len(_waiting),
                "chatting": sum(1 for u in _users.values() if u.state == "chatting")}


async def _send(user: StrangerUser, msg: dict):
    try:
        if user.loop is asyncio.get_running_loop():
            await user.ws.send_json(msg)
        else:
            fut = asyncio.run_coroutine_threadsafe(user.ws.send_json(msg), user.loop)
            await asyncio.wrap_future(fut)
    except Exception:
        pass


def _compatible(a: StrangerUser, b: StrangerUser) -> bool:
    if a.conn_id == b.conn_id:
        return False
    # Unknown country (no CDN header, e.g. plain Render) counts as
    # possibly-BD, otherwise BD-only users could never match at all.
    # A KNOWN non-BD country is always excluded from BD-only matching.
    if a.scope == "bd" and b.country not in ("BD", ""):
        return False
    if b.scope == "bd" and a.country not in ("BD", ""):
        return False
    if frozenset((a.anon_hash, b.anon_hash)) in _blocked:
        return False
    return True


def _find_partner(me: StrangerUser):
    """Prefer a shared interest, then longest-waiting compatible stranger."""
    candidates = [_users[c] for c in _waiting
                  if c in _users and _compatible(me, _users[c])]
    if not candidates:
        return None
    shared = [c for c in candidates if me.interests & c.interests]
    return (shared or candidates)[0]


async def _try_match(me: StrangerUser):
    partner = None
    with _lock:
        if me.state != "waiting":
            return
        partner = _find_partner(me)
        if partner:
            for u in (me, partner):
                if u.conn_id in _waiting:
                    _waiting.remove(u.conn_id)
                u.state = "chatting"
                u.video_consent = False
            me.partner_id, partner.partner_id = partner.conn_id, me.conn_id
            _pair_messages[frozenset((me.conn_id, partner.conn_id))] = deque(maxlen=20)
    if partner:
        for u, other in ((me, partner), (partner, me)):
            await _send(u, {"type": "matched", "partner_country": other.country,
                            "shared_interests": sorted(me.interests & partner.interests),
                            "online": online_count()})
    else:
        await _send(me, {"type": "waiting", "online": online_count(),
                         "queue": len(_waiting)})


async def _end_pair(me: StrangerUser, notify_partner=True, reason="left"):
    """Detach me from my partner. Returns the partner (now 'ended')."""
    partner = None
    with _lock:
        partner = _users.get(me.partner_id) if me.partner_id else None
        if partner:
            partner.partner_id = ""
            partner.state = "ended"
            partner.video_consent = False
        me.partner_id = ""
        me.video_consent = False
    if partner and notify_partner:
        await _send(partner, {"type": "partner_left", "reason": reason,
                              "online": online_count()})
    return partner


# ---------------- HTTP: page, join ticket, stats ----------------
@router.get("/stranger", response_class=HTMLResponse)
def stranger_page():
    return HTMLResponse(
        (Path(__file__).parent / "static" / "stranger.html").read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate",
                 "Pragma": "no-cache", "Expires": "0"})


class StrangerJoinIn(BaseModel):
    age_confirmed: bool = False
    scope: str = Field(default="world", max_length=10)   # "bd" | "world"
    interests: list[str] = Field(default=[], max_length=6)
    anon_id: str = Field(default="", max_length=64)


@router.post("/api/stranger/join")
def stranger_join(body: StrangerJoinIn, request: Request):
    rate_limit(request, "stranger-join", 60)
    if not body.age_confirmed:
        raise HTTPException(403, "আগে নিশ্চিত করুন আপনার বয়স ১৮+ / Please confirm you are 18 or older")
    scope = "bd" if body.scope == "bd" else "world"
    interests = sorted({i.strip().lower() for i in body.interests
                        if i.strip().lower() in INTERESTS})[:6]
    country = country_from(request)
    anon = (body.anon_id or "").strip() or new_token()
    ticket = new_token()
    with _lock:  # bound ticket memory
        for k in [k for k, v in _tickets.items() if v[-1] < time.time()]:
            _tickets.pop(k, None)
        _tickets[hash_token(ticket)] = (scope, interests, country,
                                        hash_ip(client_ip_from(request)),
                                        hash_token("anon:" + anon),
                                        time.time() + 120)
    return {"ticket": ticket, "scope": scope, "interests": interests,
            "country": country, "online": online_count()}


@router.get("/api/stranger/stats")
def stranger_public_stats():
    return stranger_stats()


# ---------------- WebSocket: queue, chat, video consent ----------------
@router.websocket("/ws/stranger")
async def ws_stranger(websocket: WebSocket, ticket: str = ""):
    with _lock:
        rec = _tickets.pop(hash_token(ticket or ""), None)
    if not rec or rec[-1] < time.time():
        await websocket.close(code=4401)
        return
    scope, interests, country, ip_hash, anon_hash, _exp = rec
    await websocket.accept()
    me = StrangerUser(conn_id=secrets.token_hex(8), ws=websocket,
                      loop=asyncio.get_running_loop(), country=country,
                      scope=scope, interests=set(interests),
                      ip_hash=ip_hash, anon_hash=anon_hash)
    with _lock:
        _users[me.conn_id] = me
        _waiting.append(me.conn_id)
    await _send(me, {"type": "hello", "country": country, "scope": scope,
                     "online": online_count()})
    await _try_match(me)
    msg_times: list[float] = []
    try:
        while True:
            raw = await websocket.receive_text()
            ts = time.time()
            msg_times = [x for x in msg_times if ts - x < 10]
            msg_times.append(ts)
            if len(msg_times) > 60:            # flood guard: 60 msgs / 10s
                await websocket.close(code=4429)
                return
            if len(raw) > 100_000:             # no media payloads in stranger mode
                await websocket.close(code=4409)
                return
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            partner = _users.get(me.partner_id) if me.partner_id else None

            if mtype == "ping":
                await _send(me, {"type": "pong", "online": online_count()})
            elif mtype == "chat" and partner and me.state == "chatting":
                text = str(msg.get("text", "")).strip()[:MAX_TEXT]
                if not text:
                    continue
                if contains_contact_info(text):
                    await _send(me, {"type": "filtered",
                                     "message": "নিরাপত্তার জন্য নম্বর, email বা link পাঠানো যাবে না / "
                                                "Phone numbers, emails and links are not allowed"})
                    continue
                key = frozenset((me.conn_id, partner.conn_id))
                with _lock:
                    _pair_messages.setdefault(key, deque(maxlen=20)).append(
                        {"from": "me", "text": text, "at": now().isoformat()})
                await _send(partner, {"type": "chat", "text": text,
                                      "at": now().isoformat()})
            elif mtype == "typing" and partner and me.state == "chatting":
                await _send(partner, {"type": "typing", "on": bool(msg.get("on"))})
            elif mtype == "next":
                await _end_pair(me, reason="next")
                with _lock:
                    me.state = "waiting"
                    if me.conn_id not in _waiting:
                        _waiting.append(me.conn_id)
                await _try_match(me)
            elif mtype == "end":
                await _end_pair(me, reason="end")
                with _lock:
                    me.state = "ended"
                await _send(me, {"type": "ended", "online": online_count()})
            elif mtype == "report" and partner:
                reason = str(msg.get("reason", "other")).lower()
                if reason not in REPORT_REASONS:
                    reason = "other"
                key = frozenset((me.conn_id, partner.conn_id))
                with _lock:
                    snapshot = list(_pair_messages.get(key, []))[-10:]
                db = SessionLocal()
                try:
                    db.add(StrangerReport(reason=reason,
                                          reporter_ip_hash=me.ip_hash,
                                          partner_ip_hash=partner.ip_hash,
                                          messages_json=json.dumps(snapshot, ensure_ascii=False)))
                    db.commit()
                finally:
                    db.close()
                await _send(me, {"type": "reported",
                                 "message": "Report পাঠানো হয়েছে, ধন্যবাদ / Report sent, thank you"})
            elif mtype == "block" and partner:
                with _lock:
                    if len(_blocked) > 50000:
                        _blocked.clear()
                    _blocked.add(frozenset((me.anon_hash, partner.anon_hash)))
                await _end_pair(me, reason="blocked")
                with _lock:
                    me.state = "waiting"
                    if me.conn_id not in _waiting:
                        _waiting.append(me.conn_id)
                await _send(me, {"type": "blocked_ok",
                                 "message": "Block করা হয়েছে — এই মানুষটার সাথে আর match হবে না"})
                await _try_match(me)
            elif mtype == "video_request" and partner and me.state == "chatting":
                # Asking is not consent: camera stays off until BOTH allow.
                await _send(partner, {"type": "video_request"})
                await _send(me, {"type": "video_requested"})
            elif mtype == "video_allow" and partner and me.state == "chatting":
                me.video_consent = True
                if partner.video_consent:
                    # Both tapped Allow: video may start. The side that
                    # allowed first creates the WebRTC offer.
                    await _send(me, {"type": "video_start", "initiator": False,
                                     "iceServers": _ice_servers()})
                    await _send(partner, {"type": "video_start", "initiator": True,
                                          "iceServers": _ice_servers()})
                else:
                    await _send(me, {"type": "video_waiting",
                                     "message": "আপনি Allow করেছেন — অপরজন Allow করলেই video চালু হবে"})
                    await _send(partner, {"type": "video_request"})
            elif mtype == "video_stop" and partner:
                me.video_consent = partner.video_consent = False
                await _send(partner, {"type": "video_stopped", "by": "partner"})
                await _send(me, {"type": "video_stopped", "by": "me"})
            elif mtype in ("offer", "answer", "ice") and partner and \
                    me.video_consent and partner.video_consent:
                # Signaling relay only after BOTH consented to video.
                clean = {k: msg[k] for k in ("type", "sdp", "candidate") if k in msg}
                await _send(partner, clean)
    except WebSocketDisconnect:
        pass
    finally:
        with _lock:
            _users.pop(me.conn_id, None)
            if me.conn_id in _waiting:
                _waiting.remove(me.conn_id)
        await _end_pair(me, reason="left")
