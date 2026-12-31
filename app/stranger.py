"""Unified stranger chat (v3.3.0) — Two Strangers BD-like anonymous random chat.

Anonymous text chat, no account. Safety rules:
- 18+ confirmation required before a queue ticket is issued.
- Phone numbers / emails / links / social handles are filtered server-side
  and never delivered to the stranger.
- Report (with a short message snapshot for moderation) + block
  (blocked pair is never matched again while the server runs).
- ONLY real humans: no AI/bot chat, no fake partner. Nobody online
  means an honest waiting state. Human check + bot-pattern guard on queue/chat.
- Video is OFF by default and starts only when one side taps the camera
  icon AND the partner accepts (✓). Decline / no browser access leaves
  the text chat untouched. Small LIVE indicator, either side stops
  instantly, and there is NO recording in stranger chat.
- The existing owner/guest invite system is untouched; this module only
  shares the TURN/STUN env config, handed out solely at the moment both
  strangers have consented to video.
"""
import asyncio, json, logging, os, random, re, secrets, threading, time
from datetime import timedelta
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .db import SessionLocal
from . import fun, moderation, play
from .models import StrangerReport, StrangerBan, StrangerTrust, now
from .ratelimit import rate_limit, rate_limit_key, client_ip_from
from .security import (DEVICE_COOKIE, device_cookie, hash_ip, hash_token, known_device,
                       new_token)

router = APIRouter(tags=["stranger"])
log = logging.getLogger(__name__)

MOODS = {"adda", "mon_kharap", "study_break", "gan", "hashi", "rat_jaga"}
CAMPUSES = {"diu", "du", "buet", "nsu", "brac", "aiub", "iub", "ewu",
            "ju", "cu", "ru", "sust", "kuet", "ruet", "other"}

def badge_for(chats: int) -> str:
    if chats >= 50: return "👑 Adda Legend"
    if chats >= 25: return "⭐ Adda Star"
    if chats >= 10: return "🛡️ Trusted"
    if chats >= 3: return "📹 Camera unlocked"
    return "🌱 New"
INTERESTS = MOODS  # legacy alias
REPORT_REASONS = {"abuse", "spam", "sexual", "scam", "underage", "other"}
def contains_harassment(text: str) -> bool:
    return moderation.check(text) is not None
MAX_TEXT = 1000
REACTIONS = {"❤️", "😂", "🤣", "💀", "🫡", "🥲", "🔥", "👏"}  # meme pack
GAME_CHOICES = {"rock", "paper", "scissors"}
SONG_GENRES = {"lofi", "band", "folk", "rabindra", "pop"}
TRUTH_CARDS = [
    "শেষ কবে কেঁদেছিলেন, কেন?",
    "কোন অভ্যাসটা লুকিয়ে করেন?",
    "কার কথা সবচেয়ে বেশি মনে পড়ে?",
    "নিজের কোন ভুলটা এখনো হাসায়?",
    "টাকা পেলে প্রথমে কী কিনবেন?",
    "কোন গান শুনলে মন খারাপ হয়?",
    "সবচেয়ে বড় ভয় কোনটা?",
    "কার সাথে একদিন জায়গা বদলাতে চান?",
]
DARE_CARDS = [
    "নিজের প্রিয় গানের দুই লাইন লিখুন 🎵",
    "উল্টো করে নিজের নাম লিখুন",
    "শুধু emoji দিয়ে আজকের দিন বোঝান",
    "একটা মজার ছড়া বানান, দুই লাইন",
    "বাংলায় একটা tongue-twister লিখুন",
    "নিজেকে এক লাইনে বিজ্ঞাপন করুন 😄",
    "প্রিয় খাবারটাকে কবিতা বানিয়ে ফেলুন",
    "শেষ হাসির ঘটনাটা তিন শব্দে বলুন",
]
DISTRICTS = {
    "dhaka": "বিভাগ: ঢাকা · বুড়িগঙ্গা, রিকশা আর বিরিয়ানি",
    "faridpur": "বিভাগ: ঢাকা",
    "gazipur": "বিভাগ: ঢাকা · ভাওয়ালের গড়",
    "gopalganj": "বিভাগ: ঢাকা",
    "kishoreganj": "বিভাগ: ঢাকা",
    "madaripur": "বিভাগ: ঢাকা",
    "manikganj": "বিভাগ: ঢাকা",
    "munshiganj": "বিভাগ: ঢাকা",
    "narayanganj": "বিভাগ: ঢাকা · শীতলক্ষ্যা",
    "narsingdi": "বিভাগ: ঢাকা",
    "rajbari": "বিভাগ: ঢাকা",
    "shariatpur": "বিভাগ: ঢাকা",
    "tangail": "বিভাগ: ঢাকা",
    "bandarban": "বিভাগ: চট্টগ্রাম",
    "brahmanbaria": "বিভাগ: চট্টগ্রাম · তিতাস নদী, সুরসম্রাটের জেলা",
    "chandpur": "বিভাগ: চট্টগ্রাম",
    "chattogram": "বিভাগ: চট্টগ্রাম · পাহাড় আর বন্দর",
    "cumilla": "বিভাগ: চট্টগ্রাম · রসমালাই",
    "coxsbazar": "বিভাগ: চট্টগ্রাম · সবচেয়ে লম্বা সমুদ্রসৈকত",
    "feni": "বিভাগ: চট্টগ্রাম",
    "khagrachhari": "বিভাগ: চট্টগ্রাম",
    "lakshmipur": "বিভাগ: চট্টগ্রাম",
    "noakhali": "বিভাগ: চট্টগ্রাম",
    "rangamati": "বিভাগ: চট্টগ্রাম",
    "bagerhat": "বিভাগ: খুলনা",
    "chuadanga": "বিভাগ: খুলনা",
    "jashore": "বিভাগ: খুলনা",
    "jhenaidah": "বিভাগ: খুলনা",
    "khulna": "বিভাগ: খুলনা · সুন্দরবনের দরজা",
    "kushtia": "বিভাগ: খুলনা",
    "magura": "বিভাগ: খুলনা",
    "meherpur": "বিভাগ: খুলনা",
    "narail": "বিভাগ: খুলনা",
    "satkhira": "বিভাগ: খুলনা",
    "bogura": "বিভাগ: রাজশাহী",
    "joypurhat": "বিভাগ: রাজশাহী",
    "naogaon": "বিভাগ: রাজশাহী",
    "natore": "বিভাগ: রাজশাহী",
    "chapainawabganj": "বিভাগ: রাজশাহী",
    "pabna": "বিভাগ: রাজশাহী",
    "rajshahi": "বিভাগ: রাজশাহী · আম আর রেশম",
    "sirajganj": "বিভাগ: রাজশাহী",
    "barguna": "বিভাগ: বরিশাল",
    "barishal": "বিভাগ: বরিশাল · নদী আর লঞ্চ",
    "bhola": "বিভাগ: বরিশাল",
    "jhalokati": "বিভাগ: বরিশাল",
    "patuakhali": "বিভাগ: বরিশাল",
    "pirojpur": "বিভাগ: বরিশাল",
    "habiganj": "বিভাগ: সিলেট",
    "moulvibazar": "বিভাগ: সিলেট",
    "sunamganj": "বিভাগ: সিলেট",
    "sylhet": "বিভাগ: সিলেট · চা-বাগান আর হাওর",
    "dinajpur": "বিভাগ: রংপুর",
    "gaibandha": "বিভাগ: রংপুর",
    "kurigram": "বিভাগ: রংপুর",
    "lalmonirhat": "বিভাগ: রংপুর",
    "nilphamari": "বিভাগ: রংপুর",
    "panchagarh": "বিভাগ: রংপুর",
    "rangpur": "বিভাগ: রংপুর · উত্তরের ঠান্ডা হাওয়া",
    "thakurgaon": "বিভাগ: রংপুর",
    "jamalpur": "বিভাগ: ময়মনসিংহ",
    "mymensingh": "বিভাগ: ময়মনসিংহ · ব্রহ্মপুত্রের পাড়",
    "netrokona": "বিভাগ: ময়মনসিংহ",
    "sherpur": "বিভাগ: ময়মনসিংহ",
}
ADDA_SECONDS = 600
MOOD_WAIT = 15

DISTRICT_BOX = {  # slug: (lat_min, lat_max, lon_min, lon_max) coarse
    "dhaka": (23.57, 24.05, 90.17, 90.65),
    "faridpur": (23.29, 23.93, 89.52, 90.16),
    "gazipur": (23.68, 24.32, 90.10, 90.74),
    "gopalganj": (22.69, 23.33, 89.51, 90.15),
    "kishoreganj": (24.11, 24.75, 90.46, 91.10),
    "madaripur": (22.84, 23.48, 89.87, 90.51),
    "manikganj": (23.54, 24.18, 89.68, 90.32),
    "munshiganj": (23.22, 23.86, 90.21, 90.85),
    "narayanganj": (23.38, 23.86, 90.26, 90.74),
    "narsingdi": (23.60, 24.24, 90.40, 91.04),
    "rajbari": (23.44, 24.08, 89.32, 89.96),
    "shariatpur": (22.92, 23.56, 90.11, 90.75),
    "tangail": (23.93, 24.57, 89.60, 90.24),
    "bandarban": (21.88, 22.52, 91.90, 92.54),
    "brahmanbaria": (23.72, 24.20, 90.87, 91.35),
    "chandpur": (22.91, 23.55, 90.34, 90.98),
    "chattogram": (22.04, 22.68, 91.46, 92.10),
    "cumilla": (23.14, 23.78, 90.86, 91.50),
    "coxsbazar": (21.13, 21.77, 91.69, 92.33),
    "feni": (22.70, 23.34, 91.08, 91.72),
    "khagrachhari": (22.80, 23.44, 91.66, 92.30),
    "lakshmipur": (22.62, 23.26, 90.52, 91.16),
    "noakhali": (22.55, 23.19, 90.78, 91.42),
    "rangamati": (22.31, 22.95, 91.88, 92.52),
    "bagerhat": (22.33, 22.97, 89.47, 90.11),
    "chuadanga": (23.32, 23.96, 88.52, 89.16),
    "jashore": (22.85, 23.49, 88.89, 89.53),
    "jhenaidah": (23.22, 23.86, 88.85, 89.49),
    "khulna": (22.53, 23.17, 89.22, 89.86),
    "kushtia": (23.59, 24.23, 88.80, 89.44),
    "magura": (23.17, 23.81, 89.10, 89.74),
    "meherpur": (23.44, 24.08, 88.31, 88.95),
    "narail": (22.85, 23.49, 89.19, 89.83),
    "satkhira": (22.40, 23.04, 88.75, 89.39),
    "bogura": (24.53, 25.17, 89.05, 89.69),
    "joypurhat": (24.78, 25.42, 88.71, 89.35),
    "naogaon": (24.47, 25.11, 88.62, 89.26),
    "natore": (24.10, 24.74, 88.67, 89.31),
    "chapainawabganj": (24.28, 24.92, 87.96, 88.60),
    "pabna": (23.69, 24.33, 88.92, 89.56),
    "rajshahi": (24.05, 24.69, 88.28, 88.92),
    "sirajganj": (24.13, 24.77, 89.39, 90.03),
    "barguna": (21.84, 22.48, 89.81, 90.45),
    "barishal": (22.38, 23.02, 90.03, 90.67),
    "bhola": (22.37, 23.01, 90.33, 90.97),
    "jhalokati": (22.32, 22.96, 89.88, 90.52),
    "patuakhali": (22.04, 22.68, 90.01, 90.65),
    "pirojpur": (22.26, 22.90, 89.65, 90.29),
    "habiganj": (24.05, 24.69, 91.10, 91.74),
    "moulvibazar": (24.16, 24.80, 91.46, 92.10),
    "sunamganj": (24.75, 25.39, 91.08, 91.72),
    "sylhet": (24.58, 25.22, 91.55, 92.19),
    "dinajpur": (25.31, 25.95, 88.32, 88.96),
    "gaibandha": (25.01, 25.65, 89.22, 89.86),
    "kurigram": (25.49, 26.13, 89.32, 89.96),
    "lalmonirhat": (25.60, 26.24, 89.13, 89.77),
    "nilphamari": (25.61, 26.25, 88.54, 89.18),
    "panchagarh": (26.02, 26.66, 88.23, 88.87),
    "rangpur": (25.42, 26.06, 88.92, 89.56),
    "thakurgaon": (25.71, 26.35, 88.15, 88.79),
    "jamalpur": (24.62, 25.26, 89.62, 90.26),
    "mymensingh": (24.43, 25.07, 90.09, 90.73),
    "netrokona": (24.56, 25.20, 90.41, 91.05),
    "sherpur": (24.70, 25.34, 89.70, 90.34),
}


def allowed_districts() -> set:
    """Admin panel choice (DB) wins; else ALLOWED_DISTRICTS env;
    empty = all 64 allowed."""
    try:
        from .site_settings import get_settings
        chosen = get_settings().get("allowed_districts")
        if isinstance(chosen, list):
            return {x for x in chosen if x in DISTRICTS}
    except Exception:
        pass
    raw = os.environ.get("ALLOWED_DISTRICTS", "").strip().lower()
    if not raw:
        return set(DISTRICTS)
    return {x.strip() for x in raw.split(",") if x.strip() in DISTRICTS}
ICEBREAKERS = [
    "আজকের দিনটা কেমন গেল?",
    "চা নাকি কফি?",
    "শেষ কোন সিনেমাটা ভালো লেগেছে?",
    "বৃষ্টি নাকি রোদ?",
    "কোন গানটা এখন মাথায় ঘুরছে?",
    "ঢাকা নাকি গ্রাম — কোনটা টানে বেশি?",
    "বিরিয়ানি নাকি ভাত-মাছ?",
    "ছোটবেলার প্রিয় খেলা কোনটা ছিল?",
    "একটা সুপারপাওয়ার পেলে কোনটা নেবেন?",
    "শেষ কবে হেসে পেট ব্যথা হয়েছে?",
    "পাহাড় নাকি সমুদ্র?",
    "রাত জাগা নাকি ভোরে ওঠা?",
]

# ---------------- contact-info filter ----------------
_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_URL_RE = re.compile(
    r"(https?://|www\.|\b[\w-]+\.(com|net|org|bd|io|me|xyz|info|site|online|live|app|co|tv|gg)\b)",
    re.I)
_HANDLE_RE = re.compile(
    r"(facebook|instagram|telegram|whatsapp|imo|messenger|tiktok|snapchat|insta|fb|"
    r"ফেসবুক|ইনস্টাগ্রাম|টেলিগ্রাম|হোয়াটসঅ্যাপ|ইমো)\s*(id|আইডি|:|-|=|/)", re.I)


def contains_contact_info(text: str) -> bool:
    """True if the message tries to share a phone/email/link/handle.
    Bangla digits and spaced/dashed numbers are normalised first."""
    t = moderation.normalize(text)
    if _EMAIL_RE.search(t) or _URL_RE.search(t) or _HANDLE_RE.search(t):
        return True
    if moderation.spells_number(t):                       # "zero one seven ..."
        return True
    digits = re.sub(r"[\s\-().,_*/|]", "", t)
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
    mood: str = ""
    interests: set = field(default_factory=set)  # legacy, mirrors mood
    last_shot: float = 0.0
    reveal_msgs: int = 0
    reveal_started: float = 0.0
    song_genre: str = ""
    adda_deadline: float = 0.0
    adda_pair: str = ""
    extend_vote: bool = False
    reconnect_vote: bool = False
    reconnect_hash: str = ""
    chem_msgs: int = 0
    chem_reactions: int = 0
    chem_fast_replies: int = 0
    last_msg_at: float = 0.0
    story_lines: list = field(default_factory=list)
    district: str = ""          # self-declared home district (matching)
    campus: str = ""
    gender: str = ""            # self-declared m|f, never shown to anyone
    seek: str = ""              # m|f = only match that gender
    want_district: str = ""     # only match someone from this district
    mirror_for: str = ""        # last partner's hash: one kind word allowed
    call_mode: str = "video"
    campus_only: bool = False
    streak_days: int = 0
    district_strict: bool = False
    district_verified: bool = False  # ignored: server decides
    lat: float | None = None        # strict queue only; checked then discarded
    lon: float | None = None
    accuracy: float | None = None
    speed: float | None = None
    lat2: float | None = None       # second reading ~3s later
    lon2: float | None = None
    accuracy2: float | None = None
    timezone: str = Field(default="", max_length=40)  # server-checked GPS inside district
    ip_mismatch: bool = False        # IP country != BD flag (sanity)
    district_score: int = 0
    video_banned: bool = False
    chats_completed: int = 0
    session_code: str = ""
    strict_verified_at: float = 0.0
    guess_district: str = ""    # district-guess game only
    silent_vote: bool = False
    silent_until: float = 0.0
    ip_hash: str = ""
    anon_hash: str = ""           # hashed client anon id (block persistence)
    partner_id: str = ""
    state: str = "waiting"        # waiting | chatting | ended
    video_consent: bool = False
    game_choice: str = ""
    waiting_since: float = field(default_factory=time.time)
    shared: dict = field(default_factory=dict)  # same object for both partners
    recent_texts: list = field(default_factory=list)  # (ts, text) bot-pattern guard
    bot_warnings: int = 0


_users: dict[str, StrangerUser] = {}
_waiting: list[str] = []                       # conn_ids, longest first
_blocked: set[frozenset] = set()               # frozenset({anon_hash, anon_hash})
_pair_messages: dict[frozenset, deque] = {}    # last messages, for reports
_tickets: dict[str, tuple] = {}                # hashed ticket -> join info
_reconnect: dict[str, float] = {}              # hashed 4-digit code -> expiry
_strikes: dict[str, tuple] = {}                # anon_hash -> (count, ban_until)
_human_checks: dict[str, tuple] = {}           # hashed id -> (answer_hash, expiry, ip_hash)
_join_hits: dict[str, list] = {}               # ip_hash -> join timestamps
_lock = threading.Lock()


def online_count() -> int:
    return len(_users)


def stranger_stats() -> dict:
    with _lock:
        users = list(_users.values())
        def breakdown(attr):
            out = {}
            for u in users:
                k = getattr(u, attr) or "—"
                out[k] = out.get(k, 0) + 1
            return dict(sorted(out.items(), key=lambda kv: -kv[1]))
        video_users = sum(1 for u in users if u.video_consent and u.partner_id
                          and _users.get(u.partner_id) is not None
                          and _users[u.partner_id].video_consent)
        return {"online": len(users), "waiting": len(_waiting),
                "chatting": sum(1 for u in users if u.state == "chatting"),
                "video_on": video_users // 2, "video_users": video_users,
                "district_breakdown": breakdown("district"),
                "mood_breakdown": breakdown("mood"),
                "scope_breakdown": breakdown("scope"),
                "strict_online": sum(1 for u in users if u.district_strict)}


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
    if frozenset((a.anon_hash, b.anon_hash)) in _blocked:
        return False
    if a.reconnect_hash or b.reconnect_hash:
        # two friends holding the same code meet whatever filters they picked
        return a.reconnect_hash == b.reconnect_hash
    # Who/where filters are strict both ways: an unset gender never slips in.
    for x, y in ((a, b), (b, a)):
        if x.seek and y.gender != x.seek:
            return False
        if x.want_district and y.district != x.want_district:
            return False
    # Unknown country (no CDN header, e.g. plain Render) counts as
    # possibly-BD, otherwise BD-only users could never match at all.
    # A KNOWN non-BD country is always excluded from BD-only matching.
    if a.scope == "bd" and b.country not in ("BD", ""):
        return False
    if b.scope == "bd" and a.country not in ("BD", ""):
        return False
    # Mood is a preference: after MOOD_WAIT seconds a real human in another
    # mood beats an empty waiting room. Campus/district-only stay strict.
    if a.mood and b.mood and a.mood != b.mood and not _dark() and \
            time.time() - min(a.waiting_since, b.waiting_since) < MOOD_WAIT:
        return False
    if a.district_strict or b.district_strict:
        if not a.district or a.district != b.district:
            return False
    if a.campus_only or b.campus_only:
        if not a.campus or a.campus != b.campus:
            return False
    return True


def _dark() -> bool:
    """Loadshedding: moods stop mattering, everybody online meets."""
    from .social import loadshedding
    return loadshedding()["on"]


def _enqueue(me: StrangerUser):
    """Put me at the back of the queue. Caller holds _lock."""
    me.state = "waiting"
    if me.conn_id not in _waiting:
        me.waiting_since = time.time()
        _waiting.append(me.conn_id)


def _find_partner(me: StrangerUser):
    """Prefer a shared interest, then longest-waiting compatible stranger."""
    candidates = [_users[c] for c in _waiting
                  if c in _users and _compatible(me, _users[c])]
    if not candidates:
        return None
    def rank(c):
        return ((2 if me.district and c.district == me.district else 0)
                + (2 if me.campus and c.campus == me.campus else 0)
                + (1 if me.mood and c.mood == me.mood else 0))
    return max(candidates, key=rank) if any(rank(c) for c in candidates) \
        else candidates[0]


async def _try_match(me: StrangerUser, quiet: bool = False):
    partner = None
    pair_id = secrets.token_hex(6)
    shared: dict = {"ride": play.new_ride()}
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
                u.game_choice = ""
                u.song_genre = ""
                u.extend_vote = False
                u.reconnect_vote = False
                u.chem_msgs = u.chem_reactions = u.chem_fast_replies = 0
                u.last_msg_at = 0.0
                u.story_lines = []
                u.shared = shared
                u.guess_district = ""
                u.silent_vote = False
                u.silent_until = 0.0
                u.adda_deadline = time.time() + ADDA_SECONDS
                u.adda_pair = pair_id
                u.session_code = pair_id[:6].upper()
                u.mirror_for = ""
            me.partner_id, partner.partner_id = partner.conn_id, me.conn_id
            _pair_messages[frozenset((me.conn_id, partner.conn_id))] = deque(maxlen=20)
    if partner:
        ice = random.choice(ICEBREAKERS)
        for u, other in ((me, partner), (partner, me)):
            await _send(u, {"type": "matched", "partner_country": other.country,
                            "mood": me.mood if me.mood and me.mood == partner.mood else (me.mood or partner.mood),
                            "icebreaker": ice,
                            "adda_seconds": ADDA_SECONDS,
                            "ride": play.ride_public(shared["ride"]),
                            "session_code": pair_id[:6].upper(),
                            "camera_unlocked": u.chats_completed >= 3
                            and not u.video_banned,
                            "partner_district": other.district,
                            "partner_district_verified": other.district_verified,
                            "partner_campus": other.campus,
                            "partner_badge": badge_for(other.chats_completed),
                            "online": online_count()})
        if me.reconnect_hash:
            with _lock:
                _reconnect.pop(me.reconnect_hash, None)  # one-time code
                # otherwise "Next" would wait forever for this same person
                me.reconnect_hash = partner.reconnect_hash = ""
        asyncio.create_task(_adda_watch(me, partner, pair_id))
    elif not quiet:
        await _send(me, {"type": "waiting", "online": online_count(),
                         "queue": len(_waiting)})


def _count_completed(me, partner) -> bool:
    """A real two-way adda: trust, streak, map line, one kind word each."""
    done = bool(partner and me.chem_msgs + partner.chem_msgs >= 2)
    if done:
        if me.chem_msgs and partner.chem_msgs:
            me.mirror_for, partner.mirror_for = partner.anon_hash, me.anon_hash
        try:
            from .social import record_link
            record_link(me.district, partner.district)
        except Exception:
            log.exception("map link failed")
        db = SessionLocal()
        try:
            for u in (me, partner):
                row = db.get(StrangerTrust, u.anon_hash)
                if not row:
                    row = StrangerTrust(anon_hash=u.anon_hash, chats_completed=0)
                    db.add(row)
                row.chats_completed = int(row.chats_completed or 0) + 1
                u.chats_completed = row.chats_completed
                from datetime import datetime as _dt, timezone as _tz, timedelta as _td
                today = (_dt.now(_tz.utc) + _td(hours=6)).date()
                last = row.last_good_day or ""
                if last != today.isoformat():
                    row.streak_days = (int(row.streak_days or 0) + 1
                                       if last == (today - _td(days=1)).isoformat()
                                       else 1)
                    row.last_good_day = today.isoformat()
                u.streak_days = int(row.streak_days or 0)
            db.commit()
        except Exception:  # a DB hiccup must never leave the partner hanging
            log.exception("trust update failed")
        finally:
            db.close()
    return done


async def _end_pair(me: StrangerUser, notify_partner=True, reason="left"):
    """Detach me from my partner. Returns the partner (now 'ended')."""
    if reason not in ("reported", "blocked", "strike", "bot"):  # abuse earns no trust
        _count_completed(me, _users.get(me.partner_id) if me.partner_id else None)
    partner = None
    with _lock:
        partner = _users.get(me.partner_id) if me.partner_id else None
        if partner:
            _pair_messages.pop(frozenset((me.conn_id, partner.conn_id)), None)
            partner.partner_id = ""
            partner.state = "ended"
            partner.video_consent = False
            partner.game_choice = ""
            partner.adda_pair = ""
            _reset_reveal(partner)
        me.partner_id = ""
        me.video_consent = False
        me.game_choice = ""
        me.adda_pair = ""
        _reset_reveal(me)
    if partner and notify_partner:
        await _send(partner, {"type": "partner_left", "reason": reason,
                              "online": online_count()})
    for u in (me, partner):
        if u and u.mirror_for:
            await _send(u, {"type": "mirror_ask"})
    return partner


def make_reconnect_code() -> str:
    """6-digit code, 24h, stored hashed."""
    with _lock:
        for k in [k for k, v in _reconnect.items() if v < time.time()]:
            _reconnect.pop(k, None)
        for _ in range(50):
            code = f"{secrets.randbelow(1_000_000):06d}"
            if hash_token("reconnect:" + code) not in _reconnect:
                _reconnect[hash_token("reconnect:" + code)] = time.time() + 24 * 3600
                return code
    return ""


def add_strike(anon_hash: str, weight: int = 1) -> int:
    """Harassment strike; the third is a 24h device ban. Threats and
    under-18 weigh 3: out at once."""
    with _lock:
        count = _strikes.get(anon_hash, (0, 0))[0] + weight
        _strikes[anon_hash] = (count, time.time() + 3600 if count >= 3 else 0)
    if count >= 3:
        db = SessionLocal()
        try:
            db.add(StrangerBan(ip_hash="", anon_hash=anon_hash, kind="full",
                               expires_at=now() + timedelta(hours=24)))
            db.commit()
        finally:
            db.close()
    return count


def file_report(me, target, reason: str, frame: str, snapshot: list, code: str, district: str):
    """Store evidence, never match the pair again, escalate the device ban."""
    reason = reason.lower() if reason.lower() in REPORT_REASONS else "other"
    # One frame ONLY because the victim tapped Report.
    if not (frame.startswith("data:image/jpeg;base64,") and len(frame) <= 400_000):
        frame = ""
    with _lock:
        if len(_blocked) > 50000:
            _blocked.clear()
        _blocked.add(frozenset((me.anon_hash, target.anon_hash)))
    db = SessionLocal()
    try:
        db.add(StrangerReport(
            reason=reason, reporter_ip_hash=me.ip_hash, partner_ip_hash=target.ip_hash,
            partner_anon_hash=target.anon_hash, frame_data=frame, status="pending",
            session_code=code, district=district,
            messages_json=json.dumps(snapshot, ensure_ascii=False)))
        db.commit()
        # Escalation: 1 report=24h video ban, 2=7d, 3=permanent.
        # Automatic bans follow the device, never the IP: BD mobile
        # carriers put thousands of people behind one IP (CGNAT).
        # An admin's reviewed ban still covers IP + device.
        total = db.query(StrangerReport).filter(
            StrangerReport.partner_anon_hash == target.anon_hash,
            StrangerReport.status != "dismissed").count()
        kind, until = ("full", None) if total >= 3 else \
            ("video", now() + (timedelta(days=7) if total == 2 else timedelta(hours=24)))
        db.add(StrangerBan(ip_hash="", anon_hash=target.anon_hash, kind=kind, expires_at=until))
        db.commit()
    finally:
        db.close()


async def start_call(first: StrangerUser, second: StrangerUser, mode: str):
    """Both sides agreed. `second` creates the WebRTC offer."""
    first.video_consent = second.video_consent = True
    _reset_reveal(first, second)
    first.reveal_started = second.reveal_started = time.time()
    for u, initiator in ((first, False), (second, True)):
        await _send(u, {"type": "video_start", "initiator": initiator, "mode": mode,
                        "iceServers": _ice_servers()})
    await _push_reveal(first, second)


def reveal_level(me: StrangerUser) -> float:
    """Light blur only for the first ~3 seconds after BOTH consented,
    then fully clear for everyone (v3.4.3: heavy blur meant partners
    could not see each other at all)."""
    if not me.reveal_started:
        return 0.0
    elapsed = max(0.0, time.time() - me.reveal_started)
    return round(min(1.0, elapsed / 3.0), 3)


async def _push_reveal(me: StrangerUser, partner: StrangerUser):
    level = min(reveal_level(me), reveal_level(partner))  # same both sides
    await _send(me, {"type": "reveal", "level": level})
    await _send(partner, {"type": "reveal", "level": level})


def _reset_reveal(*users: StrangerUser):
    for u in users:
        u.reveal_msgs = 0
        u.reveal_started = 0.0


def chemistry(me: StrangerUser, partner: StrangerUser) -> int:
    """Fun meter only: balanced chatting + quick replies + reactions."""
    total = me.chem_msgs + partner.chem_msgs
    if not total:
        return 0
    balance = 1 - abs(me.chem_msgs - partner.chem_msgs) / total
    score = (min(total, 20) / 20 * 45 + balance * 25
             + min(me.chem_fast_replies + partner.chem_fast_replies, 10) / 10 * 20
             + min(me.chem_reactions + partner.chem_reactions, 10) / 10 * 10)
    return int(round(min(100, score)))


async def _push_chemistry(me, partner):
    score = chemistry(me, partner)
    await _send(me, {"type": "chemistry", "score": score})
    await _send(partner, {"type": "chemistry", "score": score})


async def _adda_watch(a: StrangerUser, b: StrangerUser, pair_id: str):
    """ADDA_SECONDS adda: ends unless BOTH tap 'aro thako' to extend."""
    while True:
        await asyncio.sleep(1)
        if a.adda_pair != pair_id or b.adda_pair != pair_id:
            return
        if a.state != "chatting" or b.state != "chatting":
            return
        if time.time() < a.adda_deadline:
            await play.tick_ride(a, b, _send)
            continue
        # both secretly chose "get off together": they get a way back
        code = make_reconnect_code() if play.ride_together(a, b) else ""
        _count_completed(a, b)  # a full-length adda counts for trust + streak
        with _lock:
            _pair_messages.pop(frozenset((a.conn_id, b.conn_id)), None)
        for u in (a, b):
            u.partner_id = ""
            u.state = "ended"
            u.video_consent = False
            u.adda_pair = ""
            _reset_reveal(u)
        for u in (a, b):
            await _send(u, {"type": "partner_left", "reason": "timer", "code": code,
                            "online": online_count()})
            if u.mirror_for:
                await _send(u, {"type": "mirror_ask"})
        return


# ---------------- HTTP: page, join ticket, stats ----------------
@router.get("/", response_class=HTMLResponse)
@router.get("/stranger", response_class=HTMLResponse)
def stranger_page():
    return HTMLResponse(
        (Path(__file__).parent / "static" / "stranger.html").read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate",
                 "Pragma": "no-cache", "Expires": "0"})


class StrangerJoinIn(BaseModel):
    age_confirmed: bool = False
    scope: str = Field(default="world", max_length=10)   # "bd" | "world"
    mood: str = Field(default="", max_length=20)
    interests: list[str] = Field(default=[], max_length=6)  # legacy
    anon_id: str = Field(default="", max_length=64)
    reconnect_code: str = Field(default="", max_length=6)
    district: str = Field(default="", max_length=30)
    district_strict: bool = False
    district_verified: bool = False  # ignored: server decides
    lat: float | None = None        # strict queue only; checked then discarded
    lon: float | None = None
    accuracy: float | None = None
    speed: float | None = None
    lat2: float | None = None       # second reading ~3s later
    lon2: float | None = None
    accuracy2: float | None = None
    timezone: str = Field(default="", max_length=40)
    human_check_id: str = Field(default="", max_length=80)
    human_answer: str = Field(default="", max_length=10)
    campus: str = Field(default="", max_length=20)
    campus_only: bool = False
    gender: str = Field(default="", max_length=1)
    seek: str = Field(default="", max_length=1)
    want_district: str = Field(default="", max_length=30)
    hp: str = Field(default="", max_length=100)
    signals: dict = Field(default_factory=dict)


_BN = "০১২৩৪৫৬৭৮৯"
def _bn_num(n): return "".join(_BN[int(c)] for c in str(n))

@router.get("/api/stranger/human-check")
def human_check(request: Request):
    """Captcha-like simple human check before entering the queue."""
    rate_limit(request, "human-check", 120)
    a, b = random.randint(2, 9), random.randint(2, 9)
    cid = new_token()
    with _lock:
        for k in [k for k, v in _human_checks.items() if v[1] < time.time()]:
            _human_checks.pop(k, None)
        _human_checks[hash_token(cid)] = (
            hash_token(f"human:{a + b}"), time.time() + 300,
            hash_ip(client_ip_from(request)))
    return {"challenge_id": cid,
            "question": f"{_bn_num(a)} + {_bn_num(b)} = ?",
            "expires_in_seconds": 300}

@router.post("/api/stranger/join")
def stranger_join(body: StrangerJoinIn, request: Request, response: Response):
    rate_limit(request, "stranger-join", 240)
    from .site_settings import get_settings
    _cfg = get_settings()
    if _cfg.get("maintenance_mode"):
        raise HTTPException(503, _cfg.get("maintenance_message") or "Maintenance")
    if not body.age_confirmed:
        raise HTTPException(403, "আগে নিশ্চিত করুন আপনার বয়স ১৮+ / Please confirm you are 18 or older")
    # invisible anti-bot: honeypot + headless UA + join rate. No UI puzzle.
    if body.hp:
        raise HTTPException(403, "আবার চেষ্টা করুন")
    ua = (request.headers.get("user-agent") or "").lower()
    if any(x in ua for x in ("headless", "phantomjs", "selenium", "puppeteer")):
        raise HTTPException(403, "আবার চেষ্টা করুন")
    _ip_h0 = hash_ip(client_ip_from(request))
    with _lock:
        hits = [t for t in _join_hits.get(_ip_h0, []) if time.time() - t < 600]
        hits.append(time.time()); _join_hits[_ip_h0] = hits
        if len(_join_hits) > 5000:  # bound memory
            for k in [k for k, v in _join_hits.items() if time.time() - v[-1] > 600]:
                _join_hits.pop(k, None)
    if len(hits) > 300:  # per IP; one carrier IP is shared by many real people
        raise HTTPException(429, "একটু পরে আসুন")
    scope = "bd" if body.scope == "bd" else "world"
    mood = body.mood.strip().lower()
    if mood not in MOODS:
        legacy = [i.strip().lower() for i in body.interests
                  if i.strip().lower() in MOODS]
        mood = legacy[0] if legacy else ""
    interests = [mood] if mood else []
    country = country_from(request)
    anon = (body.anon_id or "").strip() or new_token()
    # A signed cookie remembers the device: wiping localStorage does not
    # shake off a ban or strikes.
    anon_hash = known_device(request) or hash_token("anon:" + anon)
    if request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https":
        response.set_cookie(DEVICE_COOKIE, device_cookie(anon_hash), max_age=365 * 86400,
                            httponly=True, secure=True, samesite="strict", path="/api")
    _db = SessionLocal()
    try:
        _ip_h = hash_ip(client_ip_from(request))
        _anon_h = anon_hash
        _now = now()
        bans = (_db.query(StrangerBan)
                .filter((StrangerBan.ip_hash == _ip_h)
                        | (StrangerBan.anon_hash == _anon_h)).all())
        def _active(b):
            if b.expires_at is None:
                return True
            exp = b.expires_at
            if exp.tzinfo is None:  # SQLite returns naive UTC
                from datetime import timezone as _tz
                exp = exp.replace(tzinfo=_tz.utc)
            return exp > _now
        active = [b for b in bans if _active(b)]
        banned = any((b.kind or "full") == "full" for b in active)
        video_banned = any((b.kind or "full") == "video" for b in active)
        trust = _db.get(StrangerTrust, _anon_h)
        chats_completed = int(trust.chats_completed or 0) if trust else 0
        streak_days = int(trust.streak_days or 0) if trust else 0
    finally:
        _db.close()
    if banned:
        raise HTTPException(403, "আপনার account বন্ধ করা হয়েছে")
    with _lock:
        _cnt, _until = _strikes.get(_anon_h, (0, 0))
    if _until > time.time():
        raise HTTPException(403, "সাময়িকভাবে বন্ধ — পরে চেষ্টা করুন")
    campus = body.campus.strip().lower()
    if campus and campus not in CAMPUSES:
        raise HTTPException(422, "Campus ঠিক নাই")
    if body.campus_only and not campus:
        raise HTTPException(422, "আগে campus বেছে নিন")
    district = body.district.strip().lower()
    if district and district not in allowed_districts():
        raise HTTPException(403, "এই জেলায় এখনো চালু হয়নি")
    if body.gender not in ("", "m", "f") or body.seek not in ("", "m", "f"):
        raise HTTPException(422, "ঠিক করে বেছে নিন")
    if body.seek and not body.gender:
        raise HTTPException(422, "আগে বলুন আপনি ছেলে না মেয়ে, তাহলে filter কাজ করবে")
    want = body.want_district.strip().lower()
    if want and want not in DISTRICTS:
        raise HTTPException(422, "জেলা ঠিক নাই")
    verified = False
    district_score = 0
    if body.district_strict:
        # Layered checks (~90% block, honest 10% gap: fake GPS on web
        # cannot be fully stopped). Coordinates checked then DISCARDED.
        if not district:
            raise HTTPException(422, "আগে নিজের জেলা বেছে নিন")
        if body.lat is None or body.lon is None or \
                body.lat2 is None or body.lon2 is None:
            raise HTTPException(403, "শুধু আমার জেলা-র জন্য GPS লাগবে")
        for la, lo in ((body.lat, body.lon), (body.lat2, body.lon2)):
            if not (20.5 <= la <= 26.7 and 88.0 <= lo <= 92.7):
                raise HTTPException(403, "GPS বাংলাদেশের বাইরে দেখাচ্ছে")
        la0, la1, lo0, lo1 = DISTRICT_BOX[district]
        if not (la0 <= body.lat <= la1 and lo0 <= body.lon <= lo1):
            raise HTTPException(403, "GPS আপনার জেলার ভিতরে নয়")
        district_score += 40  # inside district
        acc = body.accuracy if body.accuracy is not None else 9999
        acc2 = body.accuracy2 if body.accuracy2 is not None else 9999
        if acc < 500 and acc2 < 500:
            district_score += 15
            if acc < 100:
                district_score += 5
        # two readings ~3s apart: movement must be physically consistent
        import math
        dlat = math.radians(body.lat2 - body.lat)
        dlon = math.radians(body.lon2 - body.lon)
        hav = (math.sin(dlat / 2) ** 2 + math.cos(math.radians(body.lat))
               * math.cos(math.radians(body.lat2)) * math.sin(dlon / 2) ** 2)
        moved_m = 6371000 * 2 * math.asin(min(1, math.sqrt(hav)))
        if moved_m <= max(acc + acc2, 300) and moved_m / 3 <= 55:
            district_score += 20
        if body.speed is not None and not (0 <= body.speed <= 55):
            district_score -= 20
        if body.timezone == "Asia/Dhaka":
            district_score += 10
        if country == "BD":
            district_score += 10
        elif not country:
            district_score += 5  # no header on plain Render: neutral
        # VPN/datacenter hints if a proxy exposes them (best effort)
        hdr = " ".join(str(request.headers.get(h, "")).lower()
                       for h in ("via", "x-vpn", "x-datacenter", "x-proxy"))
        if any(k in hdr for k in ("vpn", "datacenter", "hosting", "proxy")):
            district_score -= 25
        if district_score < 70:
            raise HTTPException(403, "যাচাই score কম — strict queue-তে ঢোকা যাবে না")
        verified = True
    with _lock:
        if sum(u.anon_hash == anon_hash for u in _users.values()) >= 4:
            raise HTTPException(429, "একসাথে এতগুলো chat খোলা যাবে না, পুরনো tab বন্ধ করুন")
    code = (body.reconnect_code or "").strip()
    reconnect_hash = ""
    if code:
        if not re.fullmatch(r"\d{6}", code):
            raise HTTPException(422, "Code ৬ সংখ্যার হবে")
        # nobody may guess their way into someone else's reunion
        rate_limit_key("reconnect-try", _anon_h, 8, 600)
        rate_limit(request, "reconnect-try", 40, 600)
        reconnect_hash = hash_token("reconnect:" + code)
        with _lock:
            exp = _reconnect.get(reconnect_hash, 0)
        if exp < time.time():
            raise HTTPException(404, "Code-টা আর নেই / মেয়াদ শেষ")
    ticket = new_token()
    with _lock:  # bound ticket memory
        for k in [k for k, v in _tickets.items() if v[-1] < time.time()]:
            _tickets.pop(k, None)
        _tickets[hash_token(ticket)] = (scope, interests, country,
                                        hash_ip(client_ip_from(request)),
                                        anon_hash,
                                        reconnect_hash,
                                        (district, bool(body.district_strict),
                                         verified,
                                         bool(country and country != "BD"),
                                         district_score, video_banned,
                                         chats_completed, campus,
                                         bool(body.campus_only), streak_days,
                                         body.gender, body.seek, want),
                                        time.time() + 120)
    return {"ticket": ticket, "scope": scope, "mood": mood, "district": district,
            "district_score": district_score,
            "camera_unlocked": chats_completed >= 3 and not video_banned,
            "chats_completed": chats_completed, "streak_days": streak_days,
            "badge": badge_for(chats_completed), "campus": campus,
            "interests": interests,
            "country": country, "online": online_count()}


@router.get("/api/stranger/districts")
def stranger_districts():
    return {"districts": sorted(allowed_districts()),
            "all_districts": sorted(DISTRICTS)}


@router.get("/api/stranger/stats")
def stranger_public_stats():
    return stranger_stats()


def use_ticket(ticket: str) -> dict | None:
    """Single-use ticket for the group tables (same join checks as 1-to-1)."""
    with _lock:
        rec = _tickets.pop(hash_token(ticket or ""), None)
    if not rec or rec[-1] < time.time():
        return None
    return {"ip_hash": rec[3], "anon_hash": rec[4], "district": rec[6][0], "video_banned": rec[6][5]}


# ---------------- WebSocket: queue, chat, video consent ----------------
@router.websocket("/ws/stranger")
async def ws_stranger(websocket: WebSocket, ticket: str = ""):
    with _lock:
        rec = _tickets.pop(hash_token(ticket or ""), None)
    if not rec or rec[-1] < time.time():
        await websocket.close(code=4401)
        return
    scope, interests, country, ip_hash, anon_hash, reconnect_hash, dist, _exp = rec
    await websocket.accept()
    me = StrangerUser(conn_id=secrets.token_hex(8), ws=websocket,
                      loop=asyncio.get_running_loop(), country=country,
                      scope=scope, mood=interests[0] if interests else "",
                      interests=set(interests),
                      ip_hash=ip_hash, anon_hash=anon_hash,
                      reconnect_hash=reconnect_hash,
                      district=dist[0], district_strict=dist[1],
                      district_verified=dist[2], ip_mismatch=dist[3],
                      district_score=dist[4], video_banned=dist[5],
                      chats_completed=dist[6], campus=dist[7],
                      campus_only=dist[8], streak_days=dist[9],
                      gender=dist[10], seek=dist[11], want_district=dist[12],
                      strict_verified_at=time.time() if dist[1] else 0.0)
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
            if len(raw) > 900_000:             # voice-note cap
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
                pong = {"type": "pong", "online": online_count()}
                if partner and me.video_consent and partner.video_consent:
                    pong["reveal"] = reveal_level(me)
                if me.district_strict:
                    age = ts - me.strict_verified_at
                    if age > 12 * 60:
                        await _send(me, {"type": "district_revoked"})
                        await websocket.close(code=4403)
                        return
                    if age > 10 * 60:
                        pong["reverify"] = True
                await _send(me, pong)
                if me.state == "waiting" and ts - me.waiting_since >= MOOD_WAIT:
                    await _try_match(me, quiet=True)
            elif mtype == "chat" and partner and me.state == "chatting" and \
                    time.time() < me.silent_until:
                await _send(me, {"type": "silent_blocked"})
            elif mtype == "chat" and partner and me.state == "chatting":
                text = str(msg.get("text", "")).strip()[:MAX_TEXT]
                if not text:
                    continue
                # bot-pattern guard: identical spam / inhuman speed
                me.recent_texts = [(t, x) for t, x in me.recent_texts
                                   if ts - t < 60]
                me.recent_texts.append((ts, text.lower()))
                same = sum(1 for _t, x in me.recent_texts if x == text.lower())
                fast = sum(1 for t, _x in me.recent_texts if ts - t < 5)
                if same >= 5 or fast > 8:
                    me.bot_warnings += 1
                    await _send(me, {"type": "bot_blocked",
                                     "message": "🤖 Bot-এর মতো আচরণ ধরা পড়েছে — আস্তে লিখুন"})
                    if me.bot_warnings >= 2:
                        await _end_pair(me, reason="bot")
                        with _lock:
                            me.state = "ended"
                        await websocket.close(code=4429)
                        return
                    continue
                verdict = moderation.check(text)
                if verdict:
                    cnt = add_strike(me.anon_hash, verdict.strikes)
                    await _send(me, {"type": "strike", "count": cnt, "kind": verdict.kind,
                                     "message": verdict.message +
                                     (f" · সতর্কতা {cnt}/3" if cnt < 3 else " · ২৪ ঘণ্টা বন্ধ")})
                    if verdict.kind == "threat":  # evidence for the admin, on the victim's behalf
                        key = frozenset((me.conn_id, partner.conn_id))
                        snapshot = [{"from": "reported" if m["by"] == me.conn_id else "reporter",
                                     "text": m["text"], "at": m["at"]}
                                    for m in list(_pair_messages.get(key, []))[-9:]]
                        snapshot.append({"from": "reported", "text": text, "at": now().isoformat()})
                        file_report(partner, me, "abuse", "", snapshot, me.session_code, me.district)
                    if cnt >= 3:
                        await _end_pair(me, reason="strike")
                        with _lock:
                            me.state = "ended"
                        await websocket.close(code=4403)
                        return
                    continue
                if contains_contact_info(text):
                    await _send(me, {"type": "filtered",
                                     "message": "নিরাপত্তার জন্য নম্বর, email বা link পাঠানো যাবে না / "
                                                "Phone numbers, emails and links are not allowed"})
                    continue
                key = frozenset((me.conn_id, partner.conn_id))
                with _lock:
                    _pair_messages.setdefault(key, deque(maxlen=20)).append(
                        {"by": me.conn_id, "text": text, "at": now().isoformat()})
                await _send(partner, {"type": "chat", "text": text,
                                      "at": now().isoformat()})
                me.chem_msgs += 1
                if partner.last_msg_at and ts - partner.last_msg_at < 30:
                    me.chem_fast_replies += 1
                me.last_msg_at = ts
                await _push_chemistry(me, partner)
                await play.on_chat(me, partner, text, _send)
                if me.video_consent and partner.video_consent and me.reveal_started:
                    me.reveal_msgs += 1
                    partner.reveal_msgs = me.reveal_msgs
                    await _push_reveal(me, partner)
            elif mtype == "shot" and partner and me.state == "chatting":
                if ts - me.last_shot > 10:  # a screenshot key was pressed: tell the other side
                    me.last_shot = ts
                    await _send(partner, {"type": "shot"})
            elif mtype == "typing" and partner and me.state == "chatting":
                await _send(partner, {"type": "typing", "on": bool(msg.get("on"))})
            elif mtype == "next":
                await _end_pair(me, reason="next")
                with _lock:
                    _enqueue(me)
                await _try_match(me)
            elif mtype == "end":
                await _end_pair(me, reason="end")
                with _lock:
                    if me.conn_id in _waiting:  # stopped while searching
                        _waiting.remove(me.conn_id)
                    me.state = "ended"
                await _send(me, {"type": "ended", "online": online_count()})
            elif mtype == "report" and partner:
                key = frozenset((me.conn_id, partner.conn_id))
                snapshot = [{"from": "reporter" if m["by"] == me.conn_id else "reported",
                             "text": m["text"], "at": m["at"]}
                            for m in list(_pair_messages.get(key, []))[-10:]]
                file_report(me, partner, str(msg.get("reason", "other")),
                            str(msg.get("frame", "")), snapshot, me.session_code, partner.district)
                await _send(me, {"type": "reported",
                                 "message": "🆘 Admin-কে পাঠানো হয়েছে"})
                await _end_pair(me, reason="reported")
                with _lock:
                    me.state = "ended"
            elif mtype == "block" and partner:
                with _lock:
                    if len(_blocked) > 50000:
                        _blocked.clear()
                    _blocked.add(frozenset((me.anon_hash, partner.anon_hash)))
                await _end_pair(me, reason="blocked")
                with _lock:
                    _enqueue(me)
                await _send(me, {"type": "blocked_ok",
                                 "message": "Block করা হয়েছে — এই মানুষটার সাথে আর match হবে না"})
                await _try_match(me)
            elif mtype == "district_reverify" and me.district_strict:
                try:
                    la, lo = float(msg.get("lat")), float(msg.get("lon"))
                    acc = float(msg.get("accuracy") or 9999)
                except (TypeError, ValueError):
                    la = lo = 0.0
                    acc = 9999
                la0, la1, lo0, lo1 = DISTRICT_BOX.get(
                    me.district, (0, 0, 0, 0))
                if la0 <= la <= la1 and lo0 <= lo <= lo1 and acc < 500:
                    me.strict_verified_at = ts  # coords discarded
                    await _send(me, {"type": "district_reverified"})
                else:
                    await _send(me, {"type": "district_revoked"})
                    await websocket.close(code=4403)
                    return
            elif mtype == "tod" and partner and me.state == "chatting":
                kind = "dare" if msg.get("kind") == "dare" else "truth"
                card = random.choice(DARE_CARDS if kind == "dare" else TRUTH_CARDS)
                await _send(me, {"type": "tod_card", "kind": kind, "text": card})
                await _send(partner, {"type": "tod_card", "kind": kind, "text": card})
            elif mtype == "story_line" and partner and me.state == "chatting":
                if time.time() < me.silent_until:
                    await _send(me, {"type": "silent_blocked"})
                    continue
                line = str(msg.get("text", "")).strip()[:140]
                if not line or len(me.story_lines) >= 20:
                    continue
                if contains_contact_info(line) or contains_harassment(line):
                    await _send(me, {"type": "filtered",
                                     "message": "এই লেখাটা পাঠানো যাবে না"})
                    continue
                # one line each: same side cannot write twice in a row
                if me.story_lines and me.story_lines[-1]["by"] == me.conn_id:
                    await _send(me, {"type": "story_wait"})
                    continue
                me.story_lines.append({"by": me.conn_id, "text": line})
                partner.story_lines = me.story_lines
                with _lock:  # story text is reportable evidence too
                    _pair_messages.setdefault(
                        frozenset((me.conn_id, partner.conn_id)), deque(maxlen=20)
                    ).append({"by": me.conn_id, "text": "📖 " + line,
                              "at": now().isoformat()})
                view = [{"me": x["by"] == me.conn_id, "text": x["text"]}
                        for x in me.story_lines]
                view_p = [{"me": x["by"] == partner.conn_id, "text": x["text"]}
                          for x in me.story_lines]
                await _send(me, {"type": "story_update", "lines": view})
                await _send(partner, {"type": "story_update", "lines": view_p})
            elif mtype == "district_set" and partner and me.state == "chatting":
                d = str(msg.get("district", "")).lower()
                if d not in DISTRICTS:
                    continue
                me.guess_district = d
                await _send(me, {"type": "district_set_ok"})
                await _send(partner, {"type": "district_clue",
                                      "clue": DISTRICTS[d]})
            elif mtype == "district_guess" and partner and me.state == "chatting":
                d = str(msg.get("district", "")).lower()
                if d not in DISTRICTS:
                    continue
                if not partner.guess_district:
                    await _send(me, {"type": "district_no_clue"})
                    continue
                correct = d == partner.guess_district
                await _send(me, {"type": "district_result", "correct": correct})
                await _send(partner, {"type": "district_guessed",
                                      "correct": correct})
            elif mtype == "silent_request" and partner and me.state == "chatting":
                me.silent_vote = True
                if partner.silent_vote:
                    until = time.time() + 120
                    me.silent_until = partner.silent_until = until
                    me.silent_vote = partner.silent_vote = False
                    await _send(me, {"type": "silent_on", "seconds": 120})
                    await _send(partner, {"type": "silent_on", "seconds": 120})
                else:
                    await _send(me, {"type": "silent_waiting"})
                    await _send(partner, {"type": "silent_ask"})
            elif mtype == "voice_note" and partner and me.state == "chatting" and \
                    time.time() < me.silent_until:
                await _send(me, {"type": "silent_blocked"})
            elif mtype == "voice_note" and partner and me.state == "chatting":
                data = str(msg.get("data", ""))
                if (len(data) <= 800_000 and data.startswith(
                        ("data:audio/webm", "data:audio/mp4", "data:audio/ogg",
                         "data:audio/mpeg", "data:audio/wav", "data:audio/x-m4a"))):
                    try:
                        dur = max(0, min(30, float(msg.get("duration") or 0)))
                    except (TypeError, ValueError):
                        dur = 0
                    await _send(partner, {"type": "voice_note", "data": data,
                                          "duration": dur})
            elif mtype == "adda_extend" and partner and me.state == "chatting":
                me.extend_vote = True
                if partner.extend_vote:
                    deadline = max(time.time(), me.adda_deadline) + ADDA_SECONDS
                    me.adda_deadline = partner.adda_deadline = deadline
                    me.extend_vote = partner.extend_vote = False
                    left = int(deadline - time.time())
                    await _send(me, {"type": "adda_extended", "seconds_left": left})
                    await _send(partner, {"type": "adda_extended", "seconds_left": left})
                else:
                    await _send(me, {"type": "adda_extend_waiting"})
                    await _send(partner, {"type": "adda_extend_ask"})
            elif mtype == "song_genre" and partner and me.state == "chatting":
                genre = str(msg.get("genre", "")).lower()
                if genre not in SONG_GENRES:
                    continue
                me.song_genre = genre
                if partner.song_genre == genre:
                    await _send(me, {"type": "song_match", "genre": genre})
                    await _send(partner, {"type": "song_match", "genre": genre})
                else:
                    await _send(me, {"type": "song_waiting", "genre": genre})
                    if partner.song_genre:
                        await _send(partner, {"type": "song_other", "genre": genre})
            elif mtype == "doodle" and partner and me.state == "chatting":
                pts = msg.get("points")
                if isinstance(pts, list) and 0 < len(pts) <= 200:
                    clean = []
                    for pt in pts:
                        if (isinstance(pt, (list, tuple)) and len(pt) == 2
                                and all(isinstance(v, (int, float)) and 0 <= v <= 1
                                        for v in pt)):
                            clean.append([round(float(pt[0]), 4),
                                          round(float(pt[1]), 4)])
                    if clean:
                        await _send(partner, {"type": "doodle", "points": clean,
                                              "new_stroke": bool(msg.get("new_stroke"))})
            elif mtype == "doodle_clear" and partner and me.state == "chatting":
                await _send(partner, {"type": "doodle_clear"})
            elif mtype == "gift" and partner and me.state == "chatting":
                if msg.get("gift") == "cha":
                    await _send(partner, {"type": "gift", "gift": "cha"})
            elif mtype == "reconnect_request" and partner and me.state == "chatting":
                me.reconnect_vote = True
                if partner.reconnect_vote:
                    code = make_reconnect_code()
                    me.reconnect_vote = partner.reconnect_vote = False
                    if code:
                        await _send(me, {"type": "reconnect_code", "code": code})
                        await _send(partner, {"type": "reconnect_code", "code": code})
                else:
                    await _send(me, {"type": "reconnect_waiting"})
                    await _send(partner, {"type": "reconnect_ask"})
            elif mtype == "reaction" and partner and me.state == "chatting":
                emoji = str(msg.get("emoji", ""))
                if emoji in REACTIONS:
                    me.chem_reactions += 1
                    await _send(partner, {"type": "reaction", "emoji": emoji})
                    await _push_chemistry(me, partner)
            elif mtype == "icebreaker" and partner and me.state == "chatting":
                q = random.choice(ICEBREAKERS)
                await _send(me, {"type": "icebreaker", "question": q})
                await _send(partner, {"type": "icebreaker", "question": q})
            elif mtype == "game_choice" and partner and me.state == "chatting":
                choice = str(msg.get("choice", "")).lower()
                if choice not in GAME_CHOICES:
                    continue
                me.game_choice = choice
                if partner.game_choice:
                    beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
                    for u, other in ((me, partner), (partner, me)):
                        result = ("draw" if u.game_choice == other.game_choice
                                  else "win" if beats[u.game_choice] == other.game_choice
                                  else "lose")
                        await _send(u, {"type": "game_result", "me": u.game_choice,
                                        "partner": other.game_choice, "result": result})
                    me.game_choice = partner.game_choice = ""
                else:
                    await _send(me, {"type": "game_waiting"})
            elif mtype == "mirror_give":
                target, me.mirror_for = me.mirror_for, ""
                from .social import give_word
                if give_word(target, str(msg.get("word", ""))):
                    await _send(me, {"type": "mirror_given"})
            elif partner and me.state == "chatting" and await play.handle(
                    me, partner, msg, _send,
                    lambda t: contains_contact_info(t) or contains_harassment(t)):
                pass
            elif mtype == "vibe_start" and partner and me.state == "chatting":
                vibe = me.shared.get("vibe")
                if not vibe or len(vibe["answers"]) == 2:
                    vibe = me.shared["vibe"] = fun.vibe_new()
                    for u in (me, partner):
                        await _send(u, {"type": "vibe_questions",
                                        "questions": vibe["questions"]})
            elif mtype == "vibe_answers" and partner and me.state == "chatting":
                vibe, answers = me.shared.get("vibe"), fun.vibe_clean(msg.get("answers"))
                if not vibe or answers is None or me.conn_id in vibe["answers"]:
                    continue
                vibe["answers"][me.conn_id] = answers
                if partner.conn_id in vibe["answers"]:
                    await _send(me, fun.vibe_result(vibe, me.conn_id, partner.conn_id))
                    await _send(partner, fun.vibe_result(vibe, partner.conn_id, me.conn_id))
                else:
                    await _send(me, {"type": "vibe_waiting"})
            elif mtype in ("ttt_start", "ttt_move") and partner and me.state == "chatting":
                game = me.shared.get("ttt")
                if mtype == "ttt_start":
                    if not game or game["over"]:  # rematch: the other side starts
                        first = game["o"] if game else me.conn_id
                        second = game["x"] if game else partner.conn_id
                        game = me.shared["ttt"] = fun.ttt_new(first, second)
                elif not game or not fun.ttt_move(game, me.conn_id, msg.get("cell")):
                    continue
                await _send(me, fun.ttt_view(game, me.conn_id))
                await _send(partner, fun.ttt_view(game, partner.conn_id))
            elif mtype == "video_decline" and partner and me.state == "chatting":
                # Declined: requester consent resets, text chat continues.
                partner.video_consent = False
                await _send(partner, {"type": "video_declined"})
            elif mtype == "video_cancel" and partner and not (
                    me.video_consent and partner.video_consent):
                me.video_consent = False
                await _send(partner, {"type": "video_cancelled"})
            elif mtype == "video_request" and partner and me.state == "chatting":
                # Asking is not consent: camera stays off until BOTH allow.
                await _send(partner, {"type": "video_request"})
                await _send(me, {"type": "video_requested"})
            elif mtype == "video_allow" and partner and me.state == "chatting":
                if me.video_banned or partner.video_banned:
                    await _send(me, {"type": "video_banned"})
                    continue
                if me.video_consent and partner.video_consent:
                    continue  # already on a call
                me.video_consent = True
                if partner.video_consent:
                    # The caller picked audio or video; first caller makes the offer.
                    await start_call(me, partner, partner.call_mode)
                else:
                    me.call_mode = "audio" if msg.get("mode") == "audio" else "video"
                    await _send(me, {"type": "video_waiting", "mode": me.call_mode})
                    await _send(partner, {"type": "video_request", "mode": me.call_mode})
            elif mtype in ("cam_request", "cam_accept", "cam_decline", "call_state") and \
                    partner and me.video_consent and partner.video_consent:
                if mtype == "cam_request":
                    me.shared["cam_from"] = me.conn_id
                    await _send(partner, {"type": "cam_request"})
                elif mtype == "cam_accept":
                    # audio -> video only after the other side really asked
                    if me.shared.pop("cam_from", "") == partner.conn_id:
                        for u in (me, partner):
                            await _send(u, {"type": "cam_start"})
                elif mtype == "cam_decline":
                    me.shared.pop("cam_from", None)
                    await _send(partner, {"type": "cam_declined"})
                else:
                    await _send(partner, {"type": "call_state", "mic": bool(msg.get("mic")),
                                          "cam": bool(msg.get("cam"))})
            elif mtype == "video_reblur" and partner and \
                    me.video_consent and partner.video_consent:
                _reset_reveal(me, partner)
                me.reveal_started = partner.reveal_started = time.time()
                await _push_reveal(me, partner)
            elif mtype == "video_stop" and partner:
                me.video_consent = partner.video_consent = False
                _reset_reveal(me, partner)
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
