"""আড্ডামেলা (AddaMela) - consent-first camera/mic/location/file sharing via invite link.
No covert access: guest sees exactly what is requested, must tap Allow,
sees a LIVE indicator, and can stop instantly at any time.
"""
import asyncio, hmac, io, json, logging, os, re, secrets as _secrets, threading, time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, UploadFile, File, Header
from fastapi.responses import HTMLResponse, FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .db import Base, engine, get_db, SessionLocal, db_type
from .models import (Owner, LinkSession, SharedFile, SharedContact, LocationPing,
                     AuditLog, GuestParticipant, StrangerReport, StrangerBan, UserFeedback, now)
from .security import (hash_password, verify_password, hash_token, hash_ip, new_token,
                       make_jwt, verify_jwt, verify_jwt_full, JWT_DAYS,
                       new_otp, hash_otp, verify_otp)
from .emailcheck import validate_email, FAKE_MSG
from .mailer import (mail_configured, mail_provider, send_otp_email,
                     send_password_reset_email, otp_test_mode)

log = logging.getLogger(__name__)
from .ratelimit import rate_limit, rate_limit_key, client_ip_from

VERSION = "4.1.0"
MAX_GUESTS = 3  # one invite link, up to 3 consented guests at once

def otp_enabled() -> bool:
    """Email OTP is OFF by default (simple register/login). Set OTP_ENABLED=1 to turn it on later."""
    return os.environ.get("OTP_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", BASE_DIR / "uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_FILE_MB = int(os.environ.get("MAX_FILE_MB", "25"))
ALLOWED_PERMISSIONS = {"camera", "microphone", "location", "screen", "files", "contacts", "device"}
ALLOWED_FILE_TYPES = ("image/", "video/", "audio/", "application/pdf", "text/plain")

Base.metadata.create_all(bind=engine)
# lightweight migration for existing DBs (create_all does not add columns).
# Safe on SQLite + Postgres; each missing column is added once, existing
# rows keep working (pre-OTP accounts stay verified, old sessions get
# max_guests=3, auth_version=0 so existing 30-day logins stay valid).
try:
    from sqlalchemy import inspect as _inspect, text as _text
    _TS = "TIMESTAMP WITH TIME ZONE"
    _MIGRATIONS = {
        "owners": {"last_login_at": _TS, "email_verified": "BOOLEAN",
                   "otp_hash": "VARCHAR(128)", "otp_expires_at": _TS,
                   "otp_attempts": "INTEGER", "otp_last_sent_at": _TS,
                   "reset_token_hash": "VARCHAR(128)", "reset_expires_at": _TS,
                   "reset_last_sent_at": _TS, "auth_version": "INTEGER DEFAULT 0"},
        "link_sessions": {"max_guests": "INTEGER DEFAULT 3", "preset_guest_name": "VARCHAR(120)", "link_password_hash": "VARCHAR(512)", "waiting_room": "BOOLEAN DEFAULT FALSE"},
        "guest_participants": {"ip_hash": "VARCHAR(128)"},
        "shared_files": {"participant_id": "INTEGER", "guest_name": "VARCHAR(120)"},
        "shared_contacts": {"participant_id": "INTEGER", "guest_name": "VARCHAR(120)"},
        "location_pings": {"participant_id": "INTEGER", "guest_name": "VARCHAR(120)"},
        "stranger_reports": {"frame_data": "TEXT", "partner_anon_hash": "VARCHAR(128)",
                             "status": "VARCHAR(20) DEFAULT 'pending'",
                             "session_code": "VARCHAR(12)", "district": "VARCHAR(30)"},
        "stranger_bans": {"kind": "VARCHAR(10) DEFAULT 'full'",
                          "expires_at": "TIMESTAMP WITH TIME ZONE"},
        "stranger_trust": {"streak_days": "INTEGER DEFAULT 0",
                           "last_good_day": "VARCHAR(10) DEFAULT ''"},
    }
    _insp = _inspect(engine)
    with engine.begin() as _conn:
        for _table, _add in _MIGRATIONS.items():
            if not _insp.has_table(_table):
                continue
            _cols = [c["name"] for c in _insp.get_columns(_table)]
            for _col, _type in _add.items():
                if _col not in _cols:
                    _conn.execute(_text(f"ALTER TABLE {_table} ADD COLUMN {_col} {_type}"))
            if _table == "owners" and "email_verified" not in _cols:
                _conn.execute(_text("UPDATE owners SET email_verified = TRUE"))
            if _table == "owners" and "auth_version" not in _cols:
                _conn.execute(_text("UPDATE owners SET auth_version = 0"))
            if _table == "link_sessions" and "max_guests" not in _cols:
                _conn.execute(_text("UPDATE link_sessions SET max_guests = 3"))
except Exception:
    log.exception("column migration failed (continuing; create_all already ran)")
app = FastAPI(title="আড্ডামেলা (AddaMela)", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)

@app.middleware("http")
async def security_headers(request, call_next):
    # CSRF: cookie-authenticated writes must be same-site. Browsers send
    # Origin/Sec-Fetch-Site on POST; cross-site values are rejected.
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and \
            request.url.path.startswith("/api/"):
        sfs = request.headers.get("sec-fetch-site", "").lower()
        origin = request.headers.get("origin", "")
        host = request.headers.get("x-forwarded-host", request.url.netloc).split(",")[-1].strip().lower()
        origin_host = origin.split("://", 1)[-1].split("/")[0].lower() if origin else ""
        if sfs == "cross-site" or (origin_host and origin_host != host):
            return JSONResponse({"detail": "CSRF check failed"}, status_code=403)
    nonce = _secrets.token_urlsafe(16)
    request.state.csp_nonce = nonce
    resp = await call_next(request)
    if "text/html" in resp.headers.get("content-type", ""):
        body = b"".join([chunk async for chunk in resp.body_iterator])
        text = body.decode("utf-8", "ignore")
        text = text.replace("<script>", f'<script nonce="{nonce}">')
        # inline event handlers (onclick=) cannot use nonces; CSP below keeps
        # script-src-attr for handlers only, script elements need the nonce.
        resp = HTMLResponse(text, status_code=resp.status_code,
                            headers={k: v for k, v in resp.headers.items()
                                     if k.lower() not in ("content-length", "content-type")})
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=(self), payment=(), usb=(), display-capture=()")
    resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    resp.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = (
        f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; script-src-attr 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; media-src 'self' blob: data:; connect-src 'self' wss: ws:; "
        "font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'; upgrade-insecure-requests")
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https":
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
from .stranger import router as _stranger_router, stranger_stats, DISTRICTS as _DISTRICTS, MOODS as _MOODS
from .site_settings import get_settings, save_settings
from fastapi.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=500)  # fast loading
from .guard import Guard
app.add_middleware(Guard)
from .fun import router as _fun_router
from . import social as _social
from .tong import router as _tong_router
app.include_router(_fun_router)
app.include_router(_social.router)
app.include_router(_tong_router)  # before /ws/{sid}
app.include_router(_stranger_router)  # v3.2.0 unified stranger chat = home (/), /stranger alias

# live websocket peers: session_id -> {peer_key: (websocket, loop)}
# peer_key is "owner" or "guest:<participant_id>" (multi-guest, max 3).
# Legacy single-guest sockets without a participant use "guest:0".
peers: dict[int, dict[str, tuple]] = {}
_consent_lock = threading.Lock()  # serializes max-guest check+insert (single process)

def guest_key(pid) -> str:
    return f"guest:{int(pid or 0)}"

def audit(db, event, owner_id=None, session_id=None, detail="", ip=""):
    db.add(AuditLog(event=event, owner_id=owner_id, session_id=session_id, detail=detail[:500], ip=hash_ip(ip) if ip else ""))
    db.commit()

def client_ip(request: Request) -> str:
    return client_ip_from(request)

def owner_from_token(token: str, db: Session):
    """JWT -> Owner, honoring auth_version (password reset kills old logins)."""
    parsed = verify_jwt_full(token) if token else None
    if not parsed:
        return None
    oid, ver = parsed
    owner = db.get(Owner, oid)
    if not owner or int(owner.auth_version or 0) != ver:
        return None
    return owner

def _bearer_or_cookie(authorization: str, request: Request | None) -> str:
    token = authorization.removeprefix("Bearer ").strip()
    if not token and request is not None:
        token = request.cookies.get("camlink_jwt", "")
    return token

def current_owner(request: Request, authorization: str = Header(default=""), db: Session = Depends(get_db)) -> Owner:
    token = _bearer_or_cookie(authorization, request)
    owner = owner_from_token(token, db)
    if not owner:
        raise HTTPException(401, "Login required / লগইন করুন")
    if otp_enabled() and not owner.email_verified:
        raise HTTPException(403, "আগে email OTP দিয়ে verify করুন / Verify your email with the OTP first")
    return owner

def aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

def session_or_404(db, sid):
    s = db.get(LinkSession, sid)
    if not s:
        raise HTTPException(404, "Session not found")
    if s.status in ("invited", "active") and aware(s.expires_at) < now():
        s.status = "expired"; s.ended_at = now()
        db.query(GuestParticipant).filter_by(session_id=s.id, status="active").update({"status": "stopped", "ended_at": now()})
        db.query(GuestParticipant).filter_by(session_id=s.id, status="waiting").update({"status": "stopped", "ended_at": now()})
        db.commit()
    return s

def guest_session(db, token: str) -> LinkSession:
    s = db.query(LinkSession).filter_by(guest_token_hash=hash_token(token)).first()
    if not s:
        raise HTTPException(404, "Invalid or expired invite link")
    if s.status in ("invited", "active") and aware(s.expires_at) < now():
        s.status = "expired"; s.ended_at = now()
        db.query(GuestParticipant).filter_by(session_id=s.id, status="active").update({"status": "stopped", "ended_at": now()})
        db.query(GuestParticipant).filter_by(session_id=s.id, status="waiting").update({"status": "stopped", "ended_at": now()})
        db.commit()
    if s.status in ("revoked", "expired", "stopped"):
        raise HTTPException(410, f"Session is {s.status}")
    return s

def participant_dict(part: GuestParticipant, sid: int):
    return {"id": part.id, "name": part.name or "", "status": part.status,
            "granted_permissions": [x for x in (part.granted_permissions or "").split(",") if x],
            "connected": guest_key(part.id) in peers.get(sid, {}),
            "joined_at": part.joined_at.isoformat() if part.joined_at else None,
            "ended_at": part.ended_at.isoformat() if part.ended_at else None}

def session_dict(s: LinkSession, owner: Owner | None = None, db: Session | None = None):
    parts = []
    if db is not None:
        parts = (db.query(GuestParticipant).filter_by(session_id=s.id)
                 .order_by(GuestParticipant.id).all())
    active = [x for x in parts if x.status == "active"]
    peer_keys = peers.get(s.id, {})
    return {
        "id": s.id, "title": s.title, "status": s.status,
        "owner_name": owner.display_name or owner.email if owner else "",
        "guest_name": s.guest_name,
        "requested_permissions": [p for p in s.requested_permissions.split(",") if p],
        "granted_permissions": [p for p in s.granted_permissions.split(",") if p],
        "device_info": json.loads(s.device_info or "{}"),
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "expires_at": s.expires_at.isoformat() if s.expires_at else None,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        "max_guests": int(s.max_guests or MAX_GUESTS),
        "guest_count": len(active),
        "guests": [participant_dict(x, s.id) for x in parts],
        "guest_connected": any(k.startswith("guest:") for k in peer_keys),
        "owner_connected": "owner" in peer_keys,
        "preset_guest_name": getattr(s, "preset_guest_name", "") or "",
        "waiting_room": bool(getattr(s, "waiting_room", False)),
        "password_required": bool(getattr(s, "link_password_hash", None)),
    }

def guest_session_dict(s: LinkSession, owner: Owner | None = None):
    """What a guest may see: own session basics only. Never other guests,
    device info, or granted permissions of anyone."""
    return {"id": s.id, "title": s.title, "status": s.status,
            "owner_name": owner.display_name or owner.email if owner else "",
            "requested_permissions": [p for p in s.requested_permissions.split(",") if p],
            "expires_at": s.expires_at.isoformat() if s.expires_at else None,
            "max_guests": int(s.max_guests or MAX_GUESTS),
            "preset_guest_name": getattr(s, "preset_guest_name", "") or "",
            "waiting_room": bool(getattr(s, "waiting_room", False)),
            "password_required": bool(getattr(s, "link_password_hash", None))}

async def _send_peer(sid: int, key: str, msg: dict):
    entry = peers.get(sid, {}).get(key)
    if not entry:
        return
    ws, loop = entry
    current = asyncio.get_running_loop()
    try:
        if loop is current:
            await ws.send_json(msg)
        else:  # peer socket lives on another event loop (e.g. tests)
            fut = asyncio.run_coroutine_threadsafe(ws.send_json(msg), loop)
            await asyncio.wrap_future(fut)
    except Exception:
        peers.get(sid, {}).pop(key, None)

async def broadcast(sid: int, msg: dict, exclude_role: str | None = None,
                    exclude_key: str | None = None, only_key: str | None = None,
                    only_guests: bool = False):
    """Route a message: everyone / one peer / guests only, minus exclusions."""
    for key in list(peers.get(sid, {})):
        if only_key and key != only_key:
            continue
        if only_guests and not key.startswith("guest:"):
            continue
        if exclude_key and key == exclude_key:
            continue
        if exclude_role == "owner" and key == "owner":
            continue
        if exclude_role == "guest" and key.startswith("guest:"):
            continue
        await _send_peer(sid, key, msg)

# ---------- schemas ----------
class AuthIn(BaseModel):
    email: str = Field(max_length=255); password: str = Field(min_length=8, max_length=128); display_name: str = Field(default="", max_length=120)
class OtpIn(BaseModel):
    email: str; otp: str = ""
class CreateSessionIn(BaseModel):
    title: str = Field(default="আড্ডামেলা", max_length=200)
    permissions: list[str] = ["camera", "microphone"]
    expiry_minutes: int = Field(default=10, ge=5, le=1440)
    max_guests: int = Field(default=MAX_GUESTS, ge=1, le=MAX_GUESTS)
    preset_guest_name: str = Field(default="", max_length=120)
    link_password: str = Field(default="", max_length=128)
    waiting_room: bool = False
class ForgotIn(BaseModel):
    email: str
class ResetIn(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(min_length=8, max_length=128)
class ConsentIn(BaseModel):
    guest_name: str = Field(default="", max_length=120)
    link_password: str = Field(default="", max_length=128)
    granted_permissions: list[str]
    device_info: dict = {}
class PermissionsIn(BaseModel):
    granted_permissions: list[str]
class LocationIn(BaseModel):
    lat: float; lon: float; accuracy: float | None = None
class ContactsIn(BaseModel):
    contacts: list[dict]

# ---------- pages ----------
def page(name):
    # never let iPhone Safari serve a stale old page after an update
    return HTMLResponse((Path(__file__).parent / "static" / name).read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-cache, no-store, must-revalidate",
                                 "Pragma": "no-cache", "Expires": "0"})

@app.get("/owner", response_class=HTMLResponse)
def owner_page(): return page("owner.html")  # home (/) is the unified chat

@app.get("/admin", response_class=HTMLResponse)
def admin_page(): return page("admin.html")

def _base_url(request: Request) -> str:
    # Host-header injection must never poison invite/reset links:
    # only allowlisted hosts are used, everything else falls back.
    fixed = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if fixed:
        return fixed
    host = request.headers.get("x-forwarded-host", request.url.netloc).split(",")[-1].strip().lower()
    allowed = {"addamela.onrender.com", "camlink-pro.onrender.com", "localhost", "127.0.0.1", "testserver"}
    allowed |= {h.strip().lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()}
    hostname = host.split(":")[0]
    if hostname not in allowed:
        return "https://addamela.onrender.com"
    if hostname.endswith(".onrender.com"):
        return f"https://{host}"
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[-1].strip()
    return f"{proto if proto in ('http', 'https') else 'https'}://{host}"

@app.get("/join/{token}", response_class=HTMLResponse)
def join_page(token: str, request: Request, db: Session = Depends(get_db)):
    """Guest page with invite preview (Open Graph) so WhatsApp/Facebook
    show a nice card: who invited + session title + আড্ডামেলা image.
    The preview reveals only owner display name + title, same as the
    consent page itself; no permission is granted by opening the link."""
    import html as _html
    title, desc = "আড্ডামেলা invite", "আপনাকে আড্ডামেলা-তে invite করা হয়েছে। Allow না করলে কিছুই চালু হবে না।"
    row = db.query(LinkSession).filter_by(guest_token_hash=hash_token(token)).first()
    if row:
        owner = db.get(Owner, row.owner_id)
        who = (owner.display_name or "আড্ডামেলা") if owner else "আড্ডামেলা"
        title = f"{who} — আড্ডামেলা invite"
        desc = (f"“{row.title}” · Allow করলেই শুধু camera/mic চালু হবে, "
                f"যেকোনো সময় বন্ধ করা যাবে। / Nothing turns on until you tap Allow.")
    base = _base_url(request)
    text = (Path(__file__).parent / "static" / "guest.html").read_text(encoding="utf-8")
    text = (text.replace("__OG_TITLE__", _html.escape(title, quote=True))
                .replace("__OG_DESC__", _html.escape(desc, quote=True))
                .replace("__OG_IMAGE__", f"{base}/static/og.png")
                .replace("__OG_URL__", _html.escape(f"{base}/join/{token}", quote=True)))
    return HTMLResponse(text, headers={"Cache-Control": "no-cache, no-store, must-revalidate",
                                       "Pragma": "no-cache", "Expires": "0"})

@app.get("/reset-password", response_class=HTMLResponse)
def reset_page(): return page("reset.html")

@app.get("/sw.js")
def service_worker():
    """PWA service worker at root scope (install + notifications)."""
    return Response((Path(__file__).parent / "static" / "sw.js").read_text(encoding="utf-8"),
                    media_type="application/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

def turn_configured() -> bool:
    return bool(os.environ.get("TURN_URL") or os.environ.get("TURN_URLS"))


# ---------- SEO: robots + sitemap (v3.4.3) ----------
@app.get("/robots.txt")
def robots_txt(request: Request):
    base = _base_url(request)
    body = ("User-agent: *\nAllow: /$\nAllow: /stranger\n"
            "Disallow: /admin\nDisallow: /owner\nDisallow: /join/\n"
            "Disallow: /reset-password\nDisallow: /api/\nDisallow: /health\n"
            f"\nSitemap: {base}/sitemap.xml\n")
    return Response(body, media_type="text/plain",
                    headers={"Cache-Control": "public, max-age=86400"})

@app.get("/sitemap.xml")
def sitemap_xml(request: Request):
    base = _base_url(request)
    urls = [("/", "1.0", "daily"), ("/stranger", "0.8", "daily")]
    items = "".join(
        f"<url><loc>{base}{u}</loc><changefreq>{c}</changefreq><priority>{pr}</priority>"
        f'<xhtml:link rel="alternate" hreflang="bn" href="{base}{u}"/>'
        f'<xhtml:link rel="alternate" hreflang="en" href="{base}{u}"/>'
        f'<xhtml:link rel="alternate" hreflang="x-default" href="{base}{u}"/></url>'
        for u, pr, c in urls)
    body = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:xhtml="http://www.w3.org/1999/xhtml">' + items + "</urlset>")
    return Response(body, media_type="application/xml",
                    headers={"Cache-Control": "public, max-age=86400"})

@app.get("/health")
def health():
    # db type only (sqlite/postgresql) — never the DATABASE_URL itself
    return {"ok": True, "version": VERSION}

@app.get("/api/config")
def public_config():
    """Safe public config for the UI (no secrets, no credentials)."""
    cfg = get_settings()
    return {"version": VERSION, "otp_enabled": otp_enabled(),
            "mail_configured": mail_configured(),
            "turn_configured": turn_configured(), "max_guests": MAX_GUESTS,
            "announcement": cfg["announcement_text"] if cfg["announcement_enabled"] else "",
            "maintenance_mode": bool(cfg["maintenance_mode"]),
            "maintenance_message": cfg["maintenance_message"]}

@app.get("/manifest.webmanifest")
def manifest():
    # PWA manifest: home-screen app keeps its own storage (login stays saved)
    return JSONResponse({
        "name": "আড্ডামেলা (AddaMela)", "short_name": "আড্ডামেলা",
        "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#0b1026", "theme_color": "#0b1026",
        "description": "অচেনা মানুষের সাথে আড্ডা, invite link এক tap-এ",
        "categories": ["utilities", "communication"],
        "icons": [{"src": "/static/icon.svg", "sizes": "any",
                   "type": "image/svg+xml", "purpose": "any"},
                  {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"}]},
        media_type="application/manifest+json")

@app.get("/api/ice-servers")
def ice_servers(request: Request, authorization: str = Header(default=""),
                db: Session = Depends(get_db)):
    # TURN credentials are paid-bandwidth secrets: owner login or a
    # consented guest participant only, never anonymous.
    token = _bearer_or_cookie(authorization, request)
    if not (token and owner_from_token(token, db)):
        gtok = request.headers.get("x-guest-token", "")
        s = db.query(LinkSession).filter_by(guest_token_hash=hash_token(gtok)).first() if gtok else None
        part = _participant(db, s, request) if s else None
        if not part or part.status != "active":
            raise HTTPException(401, "Login required / লগইন করুন")
    """STUN always; TURN when env is set (needed on strict mobile NATs).
    Free TURN: Metered Open Relay (metered.ca, free tier, no card) or
    self-host coturn. Set TURN_URL (comma list ok, turn:/turns:),
    TURN_USERNAME, TURN_CREDENTIAL in Render env — see README.
    Aliases TURN_URLS / TURN_USER / TURN_PASSWORD also accepted."""
    servers = [{"urls": [u.strip() for u in os.environ.get(
        "STUN_URL", "stun:stun.l.google.com:19302,stun:stun1.l.google.com:19302").split(",") if u.strip()]}]
    turn_urls = os.environ.get("TURN_URL") or os.environ.get("TURN_URLS") or ""
    if turn_urls:
        servers.append({"urls": [u.strip() for u in turn_urls.split(",") if u.strip()],
                        "username": os.environ.get("TURN_USERNAME") or os.environ.get("TURN_USER", ""),
                        "credential": os.environ.get("TURN_CREDENTIAL") or os.environ.get("TURN_PASSWORD", "")})
    return {"iceServers": servers, "turn_configured": turn_configured()}

# ---------- owner auth (real email; OTP optional, OFF by default) ----------
OTP_TTL_MIN, OTP_MAX_ATTEMPTS, OTP_COOLDOWN_SEC = 10, 5, 60
SMTP_PENDING_MSG = ("OTP mail setup এখনো হয়নি — site owner-কে mail setup করতে হবে "
                    "(RESEND_API_KEY / BREVO_API_KEY / SMTP), তারপর register করা যাবে "
                    "/ OTP email setup is pending")

def _real_email_or_422(raw: str) -> str:
    try:
        return validate_email(raw)
    except ValueError:
        raise HTTPException(422, FAKE_MSG)

def _auth_ok(owner):
    token = make_jwt(owner.id, auth_version=int(owner.auth_version or 0))
    resp = JSONResponse({"token": token, "email": owner.email, "otp_required": False,
            "display_name": owner.display_name or "", "expires_in_days": JWT_DAYS})
    # httpOnly cookie: page JS (and any XSS) cannot read the login token.
    resp.set_cookie("camlink_jwt", token, max_age=JWT_DAYS * 86400, httponly=True,
                    samesite="lax", secure=bool(os.environ.get("RENDER")), path="/")
    return resp

GENERIC_AUTH_MSG = "Account thakle login korun, na thakle register korun / If you have an account, login; otherwise register"
ADMIN_EMAIL = "shahidurrahmanshahi706@gmail.com"  # the ONLY admin, predefined

def _is_admin_email(email: str) -> bool:
    return (email or "").strip().lower() == ADMIN_EMAIL

def _send_otp(db, owner, request) -> dict:
    """Generate + mail a fresh OTP. Raises 503/502 with Bangla detail.
    OTP is only ever in the email (or test_otp in OTP_TEST_MODE)."""
    if not otp_test_mode() and not mail_configured():
        raise HTTPException(503, SMTP_PENDING_MSG)
    otp = new_otp()
    owner.otp_hash = hash_otp(owner.email, otp)
    owner.otp_expires_at = now() + timedelta(minutes=OTP_TTL_MIN)
    owner.otp_attempts = 0
    owner.otp_last_sent_at = now()
    db.commit()
    if not otp_test_mode():
        try:
            send_otp_email(owner.email, otp)
        except Exception as e:
            log.warning("otp mail failed: %s", type(e).__name__)  # type only, no secrets/OTP
            audit(db, "otp_mail_failed", owner_id=owner.id, ip=client_ip(request))
            raise HTTPException(502, "OTP mail পাঠানো যায়নি — একটু পরে আবার চেষ্টা করুন / Could not send OTP email")
    audit(db, "otp_sent", owner_id=owner.id, ip=client_ip(request))
    out = {"otp_required": True, "email": owner.email,
           "message": f"{owner.email}-এ ৬ সংখ্যার OTP পাঠানো হয়েছে, {OTP_TTL_MIN} মিনিটের মধ্যে দিন",
           "expires_in_minutes": OTP_TTL_MIN, "resend_cooldown_seconds": OTP_COOLDOWN_SEC}
    if otp_test_mode():
        out["test_otp"] = otp
    return out

def _check_cooldown(owner):
    if owner.otp_last_sent_at:
        wait = OTP_COOLDOWN_SEC - (now() - aware(owner.otp_last_sent_at)).total_seconds()
        if wait > 0:
            raise HTTPException(429, f"একটু অপেক্ষা করুন, {int(wait)+1} সেকেন্ড পরে আবার OTP পাঠানো যাবে / Please wait before resending OTP")

@app.post("/api/auth/register")
def register(body: AuthIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "auth", 60)
    email = _real_email_or_422(body.email)  # fake/disposable email always blocked
    owner = db.query(Owner).filter_by(email=email).first()
    if not otp_enabled() and not _is_admin_email(email):
        # Simple mode (default): register = account ready + logged in, no OTP.
        # email_verified stays False until inbox proof (OTP/reset link), so a
        # squatted email can be reclaimed by its real owner via reset link.
        if owner:
            return {"otp_required": False, "message": GENERIC_AUTH_MSG}
        owner = Owner(email=email, password_hash=hash_password(body.password),
                      display_name=body.display_name[:120], email_verified=False,
                      last_login_at=now())
        db.add(owner); db.commit(); db.refresh(owner)
        audit(db, "owner_registered", owner_id=owner.id, ip=client_ip(request))
        return _auth_ok(owner)
    if not otp_test_mode() and not mail_configured():
        raise HTTPException(503, SMTP_PENDING_MSG)  # never fake-send
    if owner and owner.email_verified:
        return {"otp_required": False, "message": GENERIC_AUTH_MSG}
    if owner:  # unverified: register again = update password + fresh OTP
        _check_cooldown(owner)
        owner.password_hash = hash_password(body.password)
        if body.display_name.strip():
            owner.display_name = body.display_name[:120]
        db.commit()
    else:
        owner = Owner(email=email, password_hash=hash_password(body.password),
                      display_name=body.display_name[:120], email_verified=False)
        db.add(owner); db.commit(); db.refresh(owner)
        audit(db, "owner_registered_unverified", owner_id=owner.id, ip=client_ip(request))
    return _send_otp(db, owner, request)

@app.post("/api/auth/verify-otp")
def verify_otp_endpoint(body: OtpIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "auth", 60)
    if not otp_enabled() and not _is_admin_email((body.email or "").strip().lower()):
        raise HTTPException(409, "OTP বন্ধ আছে — সরাসরি Login করুন / OTP is off, please login directly")
    email = _real_email_or_422(body.email)
    owner = db.query(Owner).filter_by(email=email).first()
    if not owner or owner.email_verified:
        raise HTTPException(400, "OTP check kore abar chesta korun / Check the OTP and try again")
    otp = (body.otp or "").strip()
    if not re.fullmatch(r"\d{6}", otp):
        raise HTTPException(422, "৬ সংখ্যার OTP দিন / Enter the 6-digit OTP")
    if not owner.otp_hash or not owner.otp_expires_at or aware(owner.otp_expires_at) < now():
        raise HTTPException(410, "OTP-র মেয়াদ শেষ — নতুন OTP পাঠান / OTP expired, resend a new one")
    if (owner.otp_attempts or 0) >= OTP_MAX_ATTEMPTS:
        raise HTTPException(429, "অনেকবার ভুল OTP হয়েছে — নতুন OTP পাঠান / Too many wrong attempts, resend OTP")
    if not verify_otp(email, otp, owner.otp_hash):
        owner.otp_attempts = (owner.otp_attempts or 0) + 1; db.commit()
        left = OTP_MAX_ATTEMPTS - owner.otp_attempts
        audit(db, "otp_wrong", owner_id=owner.id, ip=client_ip(request))
        raise HTTPException(401, f"OTP ভুল — আর {left} বার চেষ্টা করা যাবে / Wrong OTP, {left} attempts left")
    owner.email_verified = True
    owner.otp_hash = None; owner.otp_expires_at = None; owner.otp_attempts = 0
    owner.last_login_at = now(); db.commit()
    audit(db, "owner_email_verified", owner_id=owner.id, ip=client_ip(request))
    return _auth_ok(owner)

@app.post("/api/auth/resend-otp")
def resend_otp(body: OtpIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "auth", 60)
    if not otp_enabled() and not _is_admin_email((body.email or "").strip().lower()):
        raise HTTPException(409, "OTP বন্ধ আছে — সরাসরি Login করুন / OTP is off, please login directly")
    email = _real_email_or_422(body.email)
    owner = db.query(Owner).filter_by(email=email).first()
    if not owner or owner.email_verified:
        return {"otp_required": True, "email": email,
                "message": "Account thakle OTP pathano hoyeche / If an account exists, an OTP was sent",
                "expires_in_minutes": OTP_TTL_MIN, "resend_cooldown_seconds": OTP_COOLDOWN_SEC}
    _check_cooldown(owner)
    return _send_otp(db, owner, request)

_DUMMY_HASH = hash_password(new_token())

@app.post("/api/auth/login")
def login(body: AuthIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "auth", 60)
    email = _real_email_or_422(body.email)
    rate_limit_key("login-email", email, 10, 600)
    owner = db.query(Owner).filter_by(email=email).first()
    # same work for unknown emails, so timing does not reveal who has an account
    if not verify_password(body.password, owner.password_hash if owner else _DUMMY_HASH) or not owner:
        audit(db, "login_failed", owner_id=owner.id if owner else None, ip=client_ip(request))
        raise HTTPException(401, "Email বা password ভুল। আগে register না করে থাকলে আগে Register করুন / Wrong email or password")
    if (otp_enabled() or _is_admin_email(email)) and not owner.email_verified:
        return JSONResponse(status_code=403, content={
            "detail": "আগে email-এ পাঠানো OTP দিয়ে verify করুন / Verify your email with the OTP first",
            "otp_required": True, "email": owner.email})
    owner.last_login_at = now(); db.commit()
    audit(db, "owner_login", owner_id=owner.id, ip=client_ip(request))
    return _auth_ok(owner)

RESET_TTL_MIN, RESET_COOLDOWN_SEC = 30, 60
RESET_GENERIC_MSG = ("ওই email-এ account থাকলে password reset link পাঠানো হয়েছে — "
                     "inbox/spam দেখুন / If that email has an account, a reset link was sent")

@app.post("/api/auth/forgot-password")
def forgot_password(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    """Email a single-use reset link. Generic reply either way so nobody
    can probe which emails have accounts. Token stored hashed only."""
    rate_limit(request, "auth", 60)
    email = _real_email_or_422(body.email)  # fake/disposable blocked here too
    if not otp_test_mode() and not mail_configured():
        raise HTTPException(503, "Password reset mail setup এখনো হয়নি — site owner-কে mail setup করতে হবে "
                                 "(BREVO_API_KEY / RESEND_API_KEY / SMTP) / Reset email setup is pending")
    owner = db.query(Owner).filter_by(email=email).first()
    out = {"message": RESET_GENERIC_MSG}
    if not owner:
        return out
    if owner.reset_last_sent_at:
        wait = RESET_COOLDOWN_SEC - (now() - aware(owner.reset_last_sent_at)).total_seconds()
        if wait > 0:
            return out  # silently respect cooldown, same generic reply
    token = new_token()
    owner.reset_token_hash = hash_token(token)
    owner.reset_expires_at = now() + timedelta(minutes=RESET_TTL_MIN)
    owner.reset_last_sent_at = now()
    db.commit()
    reset_url = f"{_base_url(request)}/reset-password?token={token}"
    if otp_test_mode():
        out["test_reset_token"] = token  # tests only, never in production
    else:
        try:
            send_password_reset_email(owner.email, reset_url)
        except Exception as e:
            log.warning("reset mail failed: %s", type(e).__name__)  # type only, no secrets
            audit(db, "password_reset_mail_failed", owner_id=owner.id, ip=client_ip(request))
            raise HTTPException(502, "Reset mail পাঠানো যায়নি — একটু পরে আবার চেষ্টা করুন / Could not send reset email")
    audit(db, "password_reset_requested", owner_id=owner.id, ip=client_ip(request))
    return out

@app.post("/api/auth/reset-password")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "auth", 60)
    token = (body.token or "").strip()
    if not token:
        raise HTTPException(422, "Reset link ঠিক নাই — আবার forgot password করুন / Invalid reset link")
    owner = db.query(Owner).filter_by(reset_token_hash=hash_token(token)).first()
    if not owner or not owner.reset_expires_at or aware(owner.reset_expires_at) < now():
        raise HTTPException(410, "Reset link-এর মেয়াদ শেষ — আবার forgot password করুন / Reset link expired, request a new one")
    owner.password_hash = hash_password(body.password)
    owner.reset_token_hash = None; owner.reset_expires_at = None  # single use
    owner.email_verified = True  # clicking the emailed link proves the inbox
    owner.otp_hash = None; owner.otp_expires_at = None; owner.otp_attempts = 0
    owner.auth_version = int(owner.auth_version or 0) + 1  # old logins die now
    db.commit()
    audit(db, "password_reset_done", owner_id=owner.id, ip=client_ip(request))
    return {"message": "✅ Password বদলানো হয়েছে — এখন নতুন password দিয়ে Login করুন / Password changed, please login",
            "email": owner.email}

@app.get("/api/me")
def me(owner: Owner = Depends(current_owner)):
    """Session check: 200 = saved login still valid (30-day JWT)."""
    name = owner.display_name or ""
    initials = "".join(w[0] for w in (name or owner.email).replace("@", " ").split()[:2]).upper() or "C"
    return {"id": owner.id, "email": owner.email, "display_name": name,
            "initials": initials, "email_verified": bool(owner.email_verified),
            "last_login_at": owner.last_login_at.isoformat() if owner.last_login_at else None}

@app.post("/api/auth/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("camlink_jwt", path="/")
    return resp

# ---------- sessions (owner) ----------
@app.post("/api/sessions")
def create_session(body: CreateSessionIn, request: Request, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    rate_limit(request, "invite", 30)
    perms = [p for p in body.permissions if p in ALLOWED_PERMISSIONS]
    if not perms:
        raise HTTPException(422, "Choose at least one permission")
    token = new_token()
    s = LinkSession(owner_id=owner.id, title=body.title[:200],
                    guest_token_hash=hash_token(token),
                    requested_permissions=",".join(perms),
                    max_guests=max(1, min(MAX_GUESTS, body.max_guests)),
                    preset_guest_name=body.preset_guest_name[:120],
                    link_password_hash=hash_password(body.link_password) if body.link_password else None,
                    waiting_room=bool(body.waiting_room),
                    expires_at=now() + timedelta(minutes=body.expiry_minutes))
    db.add(s); db.commit(); db.refresh(s)
    audit(db, "session_created", owner.id, s.id, ",".join(perms), client_ip(request))
    base = _base_url(request)  # https behind proxy; camera/mic need secure context
    return {**session_dict(s, owner, db), "invite_url": f"{base}/join/{token}", "guest_token": token}

@app.get("/api/sessions")
def list_sessions(owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    rows = db.query(LinkSession).filter_by(owner_id=owner.id).order_by(LinkSession.id.desc()).limit(100).all()
    for s in rows:
        session_or_404(db, s.id)
    return [session_dict(s, owner, db) for s in rows]

@app.get("/api/sessions/{sid}")
def get_session(sid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    files = db.query(SharedFile).filter_by(session_id=sid).all()
    contacts = db.query(SharedContact).filter_by(session_id=sid).all()
    pings = db.query(LocationPing).filter_by(session_id=sid).order_by(LocationPing.id.desc()).limit(20).all()
    return {**session_dict(s, owner, db),
            "files": [{"id": f.id, "filename": f.filename, "size": f.size, "content_type": f.content_type,
                       "participant_id": f.participant_id, "guest_name": f.guest_name or ""} for f in files],
            "contacts": [{"name": c.name, "tel": c.tel, "email": c.email,
                          "participant_id": c.participant_id, "guest_name": c.guest_name or ""} for c in contacts],
            "locations": [{"lat": p.lat, "lon": p.lon, "accuracy": p.accuracy,
                           "participant_id": p.participant_id, "guest_name": p.guest_name or "",
                           "at": p.created_at.isoformat() if p.created_at else None} for p in pings]}

@app.post("/api/sessions/{sid}/revoke")
async def revoke_session(sid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    s.status = "revoked"; s.ended_at = now(); db.commit()
    audit(db, "session_revoked", owner.id, sid)
    await broadcast(sid, {"type": "stopped", "by": "owner"})
    return session_dict(s, owner, db)

@app.post("/api/sessions/{sid}/stop")
async def owner_stop(sid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    s.status = "stopped"; s.ended_at = now(); db.commit()
    audit(db, "session_stopped_owner", owner.id, sid)
    await broadcast(sid, {"type": "stopped", "by": "owner"})
    return session_dict(s, owner, db)

@app.post("/api/sessions/{sid}/guests/{gid}/approve")
async def approve_guest(sid:int,gid:int,owner:Owner=Depends(current_owner),db:Session=Depends(get_db)):
    s=session_or_404(db,sid)
    if s.owner_id!=owner.id: raise HTTPException(403,"Not your session")
    part=db.get(GuestParticipant,gid)
    if not part or part.session_id!=sid: raise HTTPException(404,"Guest not found")
    if part.status!="waiting": raise HTTPException(409,"Guest waiting room-e nai")
    with _consent_lock:
        if db.query(GuestParticipant).filter_by(session_id=sid,status="active").count()>=int(s.max_guests or MAX_GUESTS):
            raise HTTPException(409,"Guest full")
        part.status="active"; db.commit(); _sync_session_granted(db,s); db.commit()
    await broadcast(sid,{"type":"approved","guest_id":gid},only_key=guest_key(gid))
    await broadcast(sid,{"type":"guest_joined","guest_id":gid,"guest_name":part.name},only_key="owner")
    return {"ok":True}
@app.post("/api/sessions/{sid}/guests/{gid}/block")
async def block_guest(sid:int,gid:int,owner:Owner=Depends(current_owner),db:Session=Depends(get_db)):
    s=session_or_404(db,sid)
    if s.owner_id!=owner.id: raise HTTPException(403,"Not your session")
    part=db.get(GuestParticipant,gid)
    if not part or part.session_id!=sid: raise HTTPException(404,"Guest not found")
    if part.status not in ("active","waiting"): raise HTTPException(409,"Guest active na")
    part.status="blocked"; part.ended_at=now(); db.commit(); _sync_session_granted(db,s); db.commit()
    await broadcast(sid,{"type":"blocked","guest_id":gid},only_key=guest_key(gid))
    await broadcast(sid,{"type":"guest_left","guest_id":gid,"guest_name":part.name,"by":"owner"},only_key="owner")
    return {"ok":True}
@app.get("/api/sessions/{sid}/qr.svg")
def session_qr(sid: int, url: str, request: Request, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    from urllib.parse import urlparse
    parsed = urlparse(url)
    m = re.fullmatch(r"/join/([A-Za-z0-9_-]+)", parsed.path or "")
    if not m or parsed.query or parsed.fragment or parsed.username or \
            not hmac.compare_digest(hash_token(m.group(1)), s.guest_token_hash):
        raise HTTPException(422, "QR url must be this session's invite url")
    import segno
    buf = io.BytesIO()
    # Canonical URL only: supplied host is never encoded into the QR.
    segno.make(f"{_base_url(request)}/join/{m.group(1)}", error="m").save(buf, kind="svg", scale=6)
    return Response(buf.getvalue(), media_type="image/svg+xml")

@app.get("/api/sessions/{sid}/files/{fid}")
def download_file(sid: int, fid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    f = db.get(SharedFile, fid)
    if not f or f.session_id != sid: raise HTTPException(404, "File not found")
    path = UPLOAD_DIR / f.stored_name
    if not path.exists(): raise HTTPException(404, "File missing on server")
    audit(db, "file_downloaded", owner.id, sid, f.filename)
    return FileResponse(path, filename=f.filename, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{f.filename}"',
                                 "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "sandbox"})

@app.get("/api/stats")
def owner_stats(owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    """Dashboard stats + last-7-days chart data from session history."""
    rows = db.query(LinkSession).filter_by(owner_id=owner.id).all()
    by_status: dict[str, int] = {}
    perm_counts: dict[str, int] = {}
    total_minutes = 0.0
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        for perm in (r.granted_permissions or "").split(","):
            if perm:
                perm_counts[perm] = perm_counts.get(perm, 0) + 1
        if r.started_at and r.ended_at:
            total_minutes += max(0.0, (aware(r.ended_at) - aware(r.started_at)).total_seconds() / 60)
    today = now().date()
    last_7 = []
    for back in range(6, -1, -1):
        day = today - timedelta(days=back)
        count = sum(1 for r in rows if r.created_at and aware(r.created_at).date() == day)
        last_7.append({"date": day.isoformat(), "count": count})
    sids = [r.id for r in rows]
    total_guests = (db.query(GuestParticipant).filter(GuestParticipant.session_id.in_(sids)).count()
                    if sids else 0)
    total_files = (db.query(SharedFile).filter(SharedFile.session_id.in_(sids)).count()
                   if sids else 0)
    return {"total_sessions": len(rows), "active_sessions": by_status.get("active", 0),
            "total_guests": total_guests, "total_files": total_files,
            "total_minutes": round(total_minutes, 1),
            "by_status": by_status, "last_7_days": last_7,
            "permission_counts": perm_counts}

@app.get("/api/audit")
def audit_list(owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).filter_by(owner_id=owner.id).order_by(AuditLog.id.desc()).limit(200).all()
    return [{"event": r.event, "session_id": r.session_id, "detail": r.detail,
             "at": r.created_at.isoformat() if r.created_at else None} for r in rows]


# ---------- user feedback (v3.4.4, anonymous, no personal data) ----------
FEEDBACK_CATEGORIES = {"problem", "video", "chat", "safety", "suggestion", "other"}
FEEDBACK_SOURCES = {"landing", "after_chat"}
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
# BD mobile in English or Bangla digits, with/without +880 and separators
_PHONE_RE = re.compile(
    r"(?:\+?(?:880|৮৮০)[\s-]?|0|০)(?:1|১)[3-9৩-৯][\d০-৯\s-]{7,}[\d০-৯]")


def _clean_feedback_text(raw: str) -> str:
    """Strip control chars and redact any email/phone the user typed in,
    so feedback rows never carry personal contact data."""
    text = "".join(ch for ch in (raw or "") if ch in "\n\t" or ord(ch) >= 32)
    text = _EMAIL_RE.sub("[email সরানো হয়েছে]", text)
    text = _PHONE_RE.sub("[নম্বর সরানো হয়েছে]", text)
    return text.strip()[:1000]


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    category: str = Field(default="other", max_length=30)
    message: str = Field(default="", max_length=1000)
    source: str = Field(default="landing", max_length=20)
    hp: str = Field(default="", max_length=100)  # honeypot, humans leave empty


@app.post("/api/feedback")
def submit_feedback(body: FeedbackIn, request: Request,
                    db: Session = Depends(get_db)):
    # 10/hour per IP (in-memory only; the IP itself is never stored).
    # Generous for shared mobile NAT, still stops spam floods.
    rate_limit(request, "feedback", 10, 3600)
    if body.hp.strip():
        raise HTTPException(403, "Feedback পাঠানো যায়নি / Could not send feedback")
    category = (body.category or "other").strip().lower()
    if category not in FEEDBACK_CATEGORIES:
        raise HTTPException(422, "Category ঠিক নাই / Invalid category")
    source = (body.source or "landing").strip().lower()
    if source not in FEEDBACK_SOURCES:
        source = "landing"
    row = UserFeedback(rating=int(body.rating), category=category,
                       message=_clean_feedback_text(body.message),
                       source=source)
    db.add(row)
    db.commit()
    return {"ok": True, "message": "ধন্যবাদ! মতামত admin-এর কাছে গেছে।"}


def _feedback_row(r):
    return {"id": r.id, "rating": r.rating, "category": r.category or "other",
            "message": r.message or "", "source": r.source or "landing",
            "at": r.created_at.isoformat() if r.created_at else None}


# ---------- admin panel (ONLY the predefined admin, OTP-verified) ----------
def require_admin(request: Request, authorization: str = Header(default=""),
                  db: Session = Depends(get_db)):
    rate_limit(request, "admin", 120)
    token = authorization.replace("Bearer ", "").strip() or request.cookies.get("camlink_jwt", "")
    owner = owner_from_token(token, db) if token else None
    if not owner:
        raise HTTPException(401, "আগে নিজের Gmail দিয়ে login করুন / Login first")
    if not _is_admin_email(owner.email):
        raise HTTPException(403, "এই account admin না / This account is not the site admin")
    if not owner.email_verified:
        raise HTTPException(403, "Admin হইতে আগে email OTP verify করতে হইবো / OTP verification required for admin")
    # admin session expiry: login older than 12h must re-login (user JWT is 30d)
    try:
        import base64 as _b64
        payload = json.loads(_b64.urlsafe_b64decode(
            token.split(".")[1] + "=" * (-len(token.split(".")[1]) % 4)))
        if time.time() - int(payload.get("iat", 0)) > 12 * 3600:
            raise HTTPException(401, "Admin session মেয়াদ শেষ — আবার login করুন / Admin session expired")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(401, "আবার login করুন / Login again")
    return owner

# ---- admin OTP step-up for sensitive actions (ban/settings) ----
_stepup_codes: dict = {}   # owner_id -> (otp_hash, expiry, attempts)
_stepup_tokens: dict = {}  # token_hash -> (owner_id, expiry)
STEPUP_TTL = 15 * 60

def require_stepup(request: Request, admin):
    tok = request.headers.get("x-admin-step-up", "")
    rec = _stepup_tokens.get(hash_token(tok)) if tok else None
    if not rec or rec[0] != admin.id or rec[1] < time.time():
        raise HTTPException(403, "step_up_required: Admin OTP দিয়ে আবার যাচাই করুন")

class StepUpIn(BaseModel):
    otp: str = Field(default="", max_length=6)

@app.post("/api/admin/step-up/request")
def admin_stepup_request(request: Request, _admin=Depends(require_admin),
                         db: Session = Depends(get_db)):
    rate_limit(request, "admin-stepup", 10)
    if not otp_test_mode() and not mail_configured():
        raise HTTPException(503, SMTP_PENDING_MSG)
    otp = new_otp()
    _stepup_codes[_admin.id] = (hash_otp(_admin.email, otp), time.time() + 600, 0)
    if not otp_test_mode():
        try:
            send_otp_email(_admin.email, otp)
        except Exception as e:
            log.warning("stepup mail failed: %s", type(e).__name__)
            raise HTTPException(502, "OTP mail পাঠানো যায়নি")
    audit(db, "admin_stepup_requested", owner_id=_admin.id, ip=client_ip(request))
    out = {"ok": True, "message": "Admin email-এ OTP পাঠানো হয়েছে"}
    if otp_test_mode():
        out["test_otp"] = otp
    return out

@app.post("/api/admin/step-up/verify")
def admin_stepup_verify(body: StepUpIn, request: Request,
                        _admin=Depends(require_admin),
                        db: Session = Depends(get_db)):
    rate_limit(request, "admin-stepup", 20)
    rec = _stepup_codes.get(_admin.id)
    if not rec or rec[1] < time.time() or rec[2] >= 5:
        raise HTTPException(410, "OTP মেয়াদ শেষ — নতুন OTP নিন")
    if not verify_otp(_admin.email, (body.otp or "").strip(), rec[0]):
        _stepup_codes[_admin.id] = (rec[0], rec[1], rec[2] + 1)
        audit(db, "admin_stepup_failed", owner_id=_admin.id, ip=client_ip(request))
        raise HTTPException(401, "OTP ভুল")
    _stepup_codes.pop(_admin.id, None)
    tok = new_token()
    _stepup_tokens[hash_token(tok)] = (_admin.id, time.time() + STEPUP_TTL)
    audit(db, "admin_stepup_ok", owner_id=_admin.id, ip=client_ip(request))
    return {"ok": True, "step_up_token": tok, "expires_in_seconds": STEPUP_TTL}

def _purge_old_report_frames(db):
    """Report evidence images auto-delete after 30 days."""
    cutoff = now() - timedelta(days=30)
    n = (db.query(StrangerReport)
         .filter(StrangerReport.created_at < cutoff,
                 StrangerReport.frame_data != "")
         .update({"frame_data": ""}, synchronize_session=False))
    if n:
        db.commit()
    return n


_STARTED_AT = time.time()

def _admin_health(db):
    db_ok = True
    try:
        from sqlalchemy import text as _t
        db.execute(_t("SELECT 1"))
    except Exception:
        db_ok = False
    return {"db": db_type(), "db_ok": db_ok,
            "mail_provider": mail_provider(), "mail_configured": mail_configured(),
            "turn_configured": turn_configured(), "otp_enabled": otp_enabled(),
            "version": VERSION, "uptime_seconds": int(time.time() - _STARTED_AT),
            "admin_email": ADMIN_EMAIL}

def _charts_7day(db):
    days = [(now() - timedelta(days=i)).date() for i in range(6, -1, -1)]
    def per_day(model):
        counts = {d.isoformat(): 0 for d in days}
        rows = (db.query(model.created_at)
                .filter(model.created_at >= now() - timedelta(days=7)).all())
        for (ts,) in rows:
            if ts and ts.date().isoformat() in counts:
                counts[ts.date().isoformat()] += 1
        return [counts[d.isoformat()] for d in days]
    return {"labels": [d.isoformat() for d in days],
            "users": per_day(Owner), "sessions": per_day(LinkSession),
            "reports": per_day(StrangerReport), "audit": per_day(AuditLog)}

def _ban_row(b):
    return {"id": b.id, "kind": b.kind or "full",
            "expires_at": b.expires_at.isoformat() if b.expires_at else None,
            "permanent": b.expires_at is None,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "ip_hash_prefix": (b.ip_hash or "")[:8],
            "anon_hash_prefix": (b.anon_hash or "")[:8]}

@app.get("/api/admin/overview")
def admin_overview(_admin=Depends(require_admin), db: Session = Depends(get_db)):
    # NOTE: passwords are stored only as hashes and are NEVER returned here.
    from sqlalchemy import func
    owners = db.query(Owner).order_by(Owner.id.desc()).all()
    sess_counts = dict(db.query(LinkSession.owner_id, func.count(LinkSession.id)).group_by(LinkSession.owner_id).all())
    active_counts = dict(db.query(LinkSession.owner_id, func.count(LinkSession.id))
                         .filter(LinkSession.status == "active").group_by(LinkSession.owner_id).all())
    last_sess = dict(db.query(LinkSession.owner_id, func.max(LinkSession.created_at)).group_by(LinkSession.owner_id).all())
    users = [{
        "id": o.id, "name": o.display_name or "", "email": o.email,
        "registered_at": o.created_at.isoformat() if o.created_at else None,
        "last_login_at": o.last_login_at.isoformat() if o.last_login_at else None,
        "email_verified": bool(o.email_verified),
        "sessions": sess_counts.get(o.id, 0),
        "active_sessions": active_counts.get(o.id, 0),
        "last_session_at": last_sess[o.id].isoformat() if last_sess.get(o.id) else None,
    } for o in owners]
    by_status = dict(db.query(LinkSession.status, func.count(LinkSession.id)).group_by(LinkSession.status).all())
    owner_map = {o.id: o for o in owners}
    recent = db.query(LinkSession).order_by(LinkSession.id.desc()).limit(50).all()
    recent_sessions = [{
        "id": s.id, "title": s.title, "status": s.status, "guest_name": s.guest_name,
        "owner_name": (owner_map[s.owner_id].display_name or owner_map[s.owner_id].email) if s.owner_id in owner_map else "",
        "owner_email": owner_map[s.owner_id].email if s.owner_id in owner_map else "",
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        "guest_connected": any(k.startswith("guest:") for k in peers.get(s.id, {})),
        "owner_connected": "owner" in peers.get(s.id, {}),
        "max_guests": int(s.max_guests or MAX_GUESTS),
    } for s in recent]
    audit_counts = dict(db.query(AuditLog.event, func.count(AuditLog.id)).group_by(AuditLog.event).all())
    recent_audit = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(50).all()
    return {
        "version": VERSION,
        "otp_enabled": otp_enabled(),
        "db": db_type(),
        "turn_configured": turn_configured(),
        "max_guests": MAX_GUESTS,
        "total_guests": db.query(GuestParticipant).count(),
        "stranger": {**stranger_stats(),
                     "reports": db.query(StrangerReport).count()},
        "mail_provider": mail_provider(),
        "mail_configured": mail_configured(),
        "total_users": len(owners),
        "total_sessions": sum(by_status.values()),
        "active_sessions": by_status.get("active", 0),
        "sessions_by_status": by_status,
        "users": users,
        "recent_sessions": recent_sessions,
        "audit_summary": audit_counts,
        "recent_audit": [{"id": r.id, "event": r.event, "detail": r.detail or "", "session_id": r.session_id,
                          "owner_email": owner_map[r.owner_id].email if r.owner_id in owner_map else "",
                          "at": r.created_at.isoformat() if r.created_at else None} for r in recent_audit],
        "live": stranger_stats(),
        "health": _admin_health(db),
        "settings": get_settings(db),
        "charts_7day": _charts_7day(db),
        "feedback_total": db.query(UserFeedback).count(),
        "feedback_average": (round(float(db.query(func.avg(UserFeedback.rating)).scalar()), 2)
                             if db.query(UserFeedback).count() else None),
        "content_pending": sum(len(v) for v in _social.admin_queue(db).values()),
        "reports_pending": db.query(StrangerReport).filter_by(status="pending").count(),
        "reports_total": db.query(StrangerReport).count(),
        "bans_total": db.query(StrangerBan).count(),
        "bans": [_ban_row(b) for b in db.query(StrangerBan).order_by(StrangerBan.id.desc()).limit(50).all()],
        "all_districts": sorted(_DISTRICTS), "all_moods": sorted(_MOODS),
        "admin_email": ADMIN_EMAIL,
        "note": "Passwords are hashed and never shown / পাসওয়ার্ড hash করা থাকে, কখনো দেখানো হয় না",
    }

@app.get("/api/admin/stranger-reports")
def admin_stranger_reports(status: str = "", q: str = "", limit: int = 50,
                           _admin=Depends(require_admin),
                           db: Session = Depends(get_db)):
    _purge_old_report_frames(db)
    q = q[:100]
    query = db.query(StrangerReport)
    if status in ("pending", "confirmed", "dismissed"):
        query = query.filter_by(status=status)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter((StrangerReport.reason.ilike(like))
                             | (StrangerReport.district.ilike(like))
                             | (StrangerReport.session_code.ilike(like))
                             | (StrangerReport.messages_json.ilike(like)))
    rows = query.order_by(StrangerReport.id.desc()).limit(max(1, min(limit, 200))).all()
    return {"reports": [{
        "id": r.id, "reason": r.reason, "status": r.status or "pending",
        "messages": json.loads(r.messages_json or "[]"),
        "frame": r.frame_data or "",
        "session_code": r.session_code or "", "district": r.district or "",
        "at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]}


class BanIn(BaseModel):
    report_id: int = Field(gt=0)


@app.post("/api/admin/stranger-ban")
def admin_stranger_ban(body: BanIn, request: Request, _admin=Depends(require_admin),
                       db: Session = Depends(get_db)):
    require_stepup(request, _admin)
    r = db.get(StrangerReport, body.report_id)
    if not r:
        raise HTTPException(404, "Report পাওয়া যায়নি")
    r.status = "confirmed"
    db.add(StrangerBan(ip_hash=r.partner_ip_hash or "",
                       anon_hash=r.partner_anon_hash or "",
                       kind="full", expires_at=None))
    db.commit()
    audit(db, "admin_ban", owner_id=_admin.id, detail=f"report #{r.id}")
    return {"ok": True, "banned": True}


@app.post("/api/admin/stranger-dismiss")
def admin_stranger_dismiss(body: BanIn, request: Request, _admin=Depends(require_admin),
                           db: Session = Depends(get_db)):
    require_stepup(request, _admin)
    r = db.get(StrangerReport, body.report_id)
    if not r:
        raise HTTPException(404, "Report পাওয়া যায়নি")
    r.status = "dismissed"
    r.frame_data = ""  # evidence deleted on dismiss
    db.commit()
    audit(db, "admin_dismiss", owner_id=_admin.id, detail=f"report #{r.id}")
    return {"ok": True}


@app.post("/api/admin/stranger-unban")
def admin_stranger_unban(body: BanIn, request: Request, _admin=Depends(require_admin),
                         db: Session = Depends(get_db)):
    require_stepup(request, _admin)
    r = db.get(StrangerReport, body.report_id)
    if not r:
        raise HTTPException(404, "Report পাওয়া যায়নি")
    (db.query(StrangerBan)
     .filter((StrangerBan.ip_hash == r.partner_ip_hash)
             | (StrangerBan.anon_hash == r.partner_anon_hash)).delete())
    r.status = "dismissed"
    r.frame_data = ""
    db.commit()
    audit(db, "admin_unban", owner_id=_admin.id, detail=f"report #{r.id}")
    return {"ok": True, "unbanned": True}


@app.get("/api/admin/health")
def admin_health(_admin=Depends(require_admin), db: Session = Depends(get_db)):
    return {**_admin_health(db), "live": stranger_stats(),
            "settings": get_settings(db)}


@app.get("/api/admin/users")
def admin_users(q: str = "", verified: str = "", limit: int = 100,
                _admin=Depends(require_admin), db: Session = Depends(get_db)):
    from sqlalchemy import func
    query = db.query(Owner)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter((Owner.email.ilike(like))
                             | (Owner.display_name.ilike(like)))
    if verified in ("1", "true"):
        query = query.filter_by(email_verified=True)
    elif verified in ("0", "false"):
        query = query.filter_by(email_verified=False)
    owners = query.order_by(Owner.id.desc()).limit(max(1, min(limit, 500))).all()
    counts = dict(db.query(LinkSession.owner_id, func.count(LinkSession.id))
                  .group_by(LinkSession.owner_id).all())
    return {"users": [{"id": o.id, "name": o.display_name or "", "email": o.email,
                       "email_verified": bool(o.email_verified),
                       "is_admin": _is_admin_email(o.email),
                       "registered_at": o.created_at.isoformat() if o.created_at else None,
                       "last_login_at": o.last_login_at.isoformat() if o.last_login_at else None,
                       "sessions": counts.get(o.id, 0)} for o in owners],
            "total": len(owners)}


@app.get("/api/admin/audit")
def admin_audit(q: str = "", event: str = "", limit: int = 100,
                _admin=Depends(require_admin), db: Session = Depends(get_db)):
    query = db.query(AuditLog)
    if event.strip():
        query = query.filter_by(event=event.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter((AuditLog.event.ilike(like))
                             | (AuditLog.detail.ilike(like)))
    rows = query.order_by(AuditLog.id.desc()).limit(max(1, min(limit, 500))).all()
    owners = {o.id: o.email for o in db.query(Owner).all()}
    return {"audit": [{"id": r.id, "event": r.event, "detail": r.detail or "",
                       "session_id": r.session_id,
                       "owner_email": owners.get(r.owner_id, ""),
                       "at": r.created_at.isoformat() if r.created_at else None}
                      for r in rows],
            "events": sorted({r[0] for r in db.query(AuditLog.event).distinct().all() if r[0]})}


@app.get("/api/admin/bans")
def admin_bans(_admin=Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(StrangerBan).order_by(StrangerBan.id.desc()).limit(200).all()
    return {"bans": [_ban_row(b) for b in rows], "total": len(rows)}


@app.get("/api/admin/feedback")
def admin_feedback(q: str = "", category: str = "", rating: int = 0,
                   limit: int = 100, _admin=Depends(require_admin),
                   db: Session = Depends(get_db)):
    from sqlalchemy import func
    query = db.query(UserFeedback)
    if category.strip().lower() in FEEDBACK_CATEGORIES:
        query = query.filter_by(category=category.strip().lower())
    if 1 <= rating <= 5:
        query = query.filter_by(rating=rating)
    if q.strip():
        like = f"%{q.strip()[:100]}%"
        query = query.filter((UserFeedback.message.ilike(like))
                             | (UserFeedback.category.ilike(like)))
    rows = (query.order_by(UserFeedback.id.desc())
            .limit(max(1, min(limit, 500))).all())
    total = db.query(UserFeedback).count()
    avg = db.query(func.avg(UserFeedback.rating)).scalar()
    by_category = dict(db.query(UserFeedback.category,
                                func.count(UserFeedback.id))
                       .group_by(UserFeedback.category).all())
    by_rating = {str(k): v for k, v in
                 db.query(UserFeedback.rating, func.count(UserFeedback.id))
                 .group_by(UserFeedback.rating).all()}
    return {"feedback": [_feedback_row(r) for r in rows],
            "total": total, "shown": len(rows),
            "average_rating": round(float(avg), 2) if avg is not None else None,
            "by_category": by_category, "by_rating": by_rating}


class FeedbackDeleteIn(BaseModel):
    feedback_id: int = Field(gt=0)


@app.post("/api/admin/feedback-delete")
def admin_feedback_delete(body: FeedbackDeleteIn, request: Request,
                          _admin=Depends(require_admin),
                          db: Session = Depends(get_db)):
    require_stepup(request, _admin)  # destructive: same OTP step-up as ban
    row = db.get(UserFeedback, body.feedback_id)
    if not row:
        raise HTTPException(404, "Feedback পাওয়া যায়নি")
    db.delete(row)
    audit(db, "admin_feedback_delete", owner_id=_admin.id,
          detail=f"feedback #{body.feedback_id}")
    db.commit()
    return {"ok": True, "deleted": True}


@app.get("/api/admin/content")
def admin_content(_admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Everything users made that waits for a human: words, voices, notes."""
    return _social.admin_queue(db)


class ContentDecisionIn(BaseModel):
    kind: str = Field(max_length=10)
    id: int = Field(gt=0)
    approve: bool


@app.post("/api/admin/content")
def admin_content_decide(body: ContentDecisionIn, request: Request,
                         _admin=Depends(require_admin), db: Session = Depends(get_db)):
    require_stepup(request, _admin)
    if not _social.admin_decide(db, body.kind, body.id, body.approve):
        raise HTTPException(404, "পাওয়া যায়নি")
    audit(db, "admin_content", owner_id=_admin.id,
          detail=f"{body.kind} #{body.id} {'approve' if body.approve else 'reject'}")
    return {"ok": True}


class UnbanIn(BaseModel):
    ban_id: int = Field(gt=0)


@app.post("/api/admin/ban-remove")
def admin_ban_remove(body: UnbanIn, request: Request, _admin=Depends(require_admin),
                     db: Session = Depends(get_db)):
    require_stepup(request, _admin)
    b = db.get(StrangerBan, body.ban_id)
    if not b:
        raise HTTPException(404, "Ban পাওয়া যায়নি")
    db.delete(b); db.commit()
    audit(db, "admin_ban_remove", owner_id=_admin.id, detail=f"ban #{body.ban_id}")
    return {"ok": True}


class SettingsIn(BaseModel):
    announcement_text: str | None = Field(default=None, max_length=300)
    announcement_enabled: bool | None = None
    maintenance_mode: bool | None = None
    maintenance_message: str | None = Field(default=None, max_length=300)
    allowed_districts: list[str] | None = None  # null in JSON via clear flag below
    clear_allowed_districts: bool = False


@app.get("/api/admin/settings")
def admin_settings_get(_admin=Depends(require_admin), db: Session = Depends(get_db)):
    return {"settings": get_settings(db), "all_districts": sorted(_DISTRICTS)}


@app.post("/api/admin/settings")
def admin_settings_set(body: SettingsIn, request: Request, _admin=Depends(require_admin),
                       db: Session = Depends(get_db)):
    require_stepup(request, _admin)
    updates = {}
    if body.announcement_text is not None:
        updates["announcement_text"] = body.announcement_text.strip()
    if body.announcement_enabled is not None:
        updates["announcement_enabled"] = bool(body.announcement_enabled)
    if body.maintenance_mode is not None:
        updates["maintenance_mode"] = bool(body.maintenance_mode)
    if body.maintenance_message is not None:
        updates["maintenance_message"] = body.maintenance_message.strip()
    if body.clear_allowed_districts:
        updates["allowed_districts"] = None
    elif body.allowed_districts is not None:
        chosen = sorted({d.strip().lower() for d in body.allowed_districts
                         if d.strip().lower() in _DISTRICTS})
        updates["allowed_districts"] = chosen
    saved = save_settings(db, updates)
    audit(db, "admin_settings", owner_id=_admin.id,
          detail=",".join(sorted(updates)) or "none")
    return {"ok": True, "settings": saved}


# ---------- guest (consent-first, multi-guest up to 3) ----------
def _participant(db, s: LinkSession, request: Request | None,
                 pid_header: str = "", ptok_header: str = ""):
    """Resolve the calling guest participant from X-Participant-* headers.
    Returns None for legacy calls without headers (session-level fallback).
    A wrong participant secret is rejected, never silently downgraded."""
    pid = pid_header or (request.headers.get("x-participant-id", "") if request else "")
    ptok = ptok_header or (request.headers.get("x-participant-token", "") if request else "")
    if not pid and not ptok:
        return None
    try:
        part = db.get(GuestParticipant, int(pid))
    except (TypeError, ValueError):
        part = None
    if not part or part.session_id != s.id or not ptok or \
            not hmac.compare_digest(hash_token(ptok), part.token_hash):
        raise HTTPException(401, "Guest session ঠিক নাই — page reload করুন / Invalid guest participant")
    return part

def _require_active_participant(db, s, request):
    """Guest actions need a consented, owner-approved (active) participant.
    Invite-token alone (legacy fallback) can no longer stop/upload/locate."""
    part = _participant(db, s, request)
    if not part:
        raise HTTPException(401, "Guest session thik nai — page reload korun / Participant required")
    if part.status != "active":
        raise HTTPException(403, "Owner accept na korle hobe na / Not approved yet")
    return part

def _granted_of(s: LinkSession, part) -> list[str]:
    src = part.granted_permissions if part else s.granted_permissions
    return [x for x in (src or "").split(",") if x]

def _sync_session_granted(db, s: LinkSession):
    """Session-level granted = union of active guests (back-compat display)."""
    union: list[str] = []
    for part in db.query(GuestParticipant).filter_by(session_id=s.id, status="active").all():
        for perm in _granted_of(s, part):
            if perm not in union:
                union.append(perm)
    s.granted_permissions = ",".join(union)

@app.get("/api/guest/{token}")
def guest_info(token: str, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "join", 30)
    s = guest_session(db, token)
    owner = db.get(Owner, s.owner_id)
    d = session_dict(s, owner, db)
    # Pre-consent view: only what the consent screen needs. Never leak
    # other guests, device info, or granted permissions to link holders.
    return {k: d[k] for k in ("id", "title", "status", "owner_name",
            "requested_permissions", "expires_at", "max_guests",
            "guest_count", "preset_guest_name", "waiting_room",
            "password_required")}

@app.post("/api/guest/{token}/consent")
async def guest_consent(token: str, body: ConsentIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "join", 30)
    s = guest_session(db, token)
    if aware(s.expires_at) < now():
        raise HTTPException(410, "Invite link-er meyad shesh / Invite link expired")
    if getattr(s, "link_password_hash", None):
        rate_limit_key("link-pw", str(s.id), 8, 600)
        if not verify_password(body.link_password or "", s.link_password_hash):
            raise HTTPException(401, "Link password vul / Wrong link password")
    ip_hash = hash_ip(client_ip(request))
    blocked = db.query(GuestParticipant).filter_by(session_id=s.id, status="blocked").all()
    if any((b.ip_hash and hmac.compare_digest(b.ip_hash, ip_hash)) or
           (body.guest_name.strip() and b.name == body.guest_name.strip()[:120]) for b in blocked):
        raise HTTPException(403, "Apnake block kora hoyeche / You are blocked from this session")
    requested = set(s.requested_permissions.split(","))
    granted = [p for p in body.granted_permissions if p in requested and p in ALLOWED_PERMISSIONS]
    if not granted:
        raise HTTPException(422, "Please allow at least one item, or close this page to decline")
    with _consent_lock:  # max-guest check+insert atomic in-process
        active = db.query(GuestParticipant).filter(
            GuestParticipant.session_id == s.id,
            GuestParticipant.status.in_(("active", "waiting"))).count()
        if active >= int(s.max_guests or MAX_GUESTS):
            raise HTTPException(409, f"এই link-এ এখন {s.max_guests or MAX_GUESTS} জন guest আছেন — জায়গা খালি নাই, পরে আবার চেষ্টা করুন / This invite is full")
        device_info = {k: str(v)[:200] for k, v in body.device_info.items()
                       if k in ("platform", "language", "screen", "timezone", "browser")}
        ptok = new_token()
        waiting = bool(getattr(s, "waiting_room", False))
        part = GuestParticipant(session_id=s.id, name=(body.guest_name or getattr(s,"preset_guest_name","") or "")[:120],
                                token_hash=hash_token(ptok), status="waiting" if waiting else "active",
                                granted_permissions=",".join(granted), ip_hash=ip_hash,
                                device_info=json.dumps(device_info if "device" in granted else {}))
        db.add(part)
        s.guest_name = body.guest_name[:120] or s.guest_name
        s.device_info = json.dumps(device_info if "device" in granted else json.loads(s.device_info or "{}"))
        if not waiting:
            s.status = "active"; s.started_at = s.started_at or now()
        elif s.status == "invited":
            s.status = "active"; s.started_at = s.started_at or now()
        db.commit(); db.refresh(part)
        _sync_session_granted(db, s); db.commit()
    audit(db, "guest_consented", s.owner_id, s.id,
          f"guest#{part.id} {part.name}: {','.join(granted)}", client_ip(request))
    await broadcast(s.id, {"type": "status", "session": session_dict(s, None, db)}, only_key="owner")
    await broadcast(s.id, {"type": "guest_joined", "guest_id": part.id,
                           "guest_name": part.name, "granted_permissions": granted,
                           "session_id": s.id}, only_key="owner")
    return {**guest_session_dict(s, db.get(Owner, s.owner_id)),
            "granted_permissions": granted,
            "guest_count": db.query(GuestParticipant).filter_by(session_id=s.id, status="active").count(),
            "participant_id": part.id, "guest_id": part.id, "participant_token": ptok, "waiting": waiting}

@app.post("/api/guest/{token}/permissions")
async def guest_permissions(token: str, body: PermissionsIn, request: Request, db: Session = Depends(get_db)):
    s = guest_session(db, token)
    part = _require_active_participant(db, s, request)
    requested = set(s.requested_permissions.split(","))
    granted = [p for p in body.granted_permissions if p in requested and p in ALLOWED_PERMISSIONS]
    part.granted_permissions = ",".join(granted)
    db.commit(); _sync_session_granted(db, s); db.commit()
    audit(db, "guest_permissions_changed", s.owner_id, s.id,
          f"guest#{part.id if part else 0}: {','.join(granted)}")
    await broadcast(s.id, {"type": "permissions", "granted_permissions": granted,
                           "guest_id": part.id if part else 0,
                           "guest_name": part.name if part else s.guest_name}, only_key="owner")
    return {**guest_session_dict(s, db.get(Owner, s.owner_id)), "granted_permissions": granted}

@app.post("/api/guest/{token}/stop")
async def guest_stop(token: str, request: Request, db: Session = Depends(get_db)):
    """A guest stops only themselves. The session ends for everyone only
    when the last active guest stops (or a legacy no-participant stop)."""
    s = guest_session(db, token)
    part = _participant(db, s, request)
    if not part:
        raise HTTPException(401, "Guest session thik nai / Participant required")
    if part.status in ("active", "waiting"):
        part.status = "stopped"; part.ended_at = now(); db.commit()
        audit(db, "guest_stopped_self", s.owner_id, s.id, f"guest#{part.id} {part.name}")
        await broadcast(s.id, {"type": "guest_left", "guest_id": part.id,
                               "guest_name": part.name, "by": "guest"},
                        only_key="owner")
    remaining = db.query(GuestParticipant).filter_by(session_id=s.id, status="active").count()
    _sync_session_granted(db, s)
    if remaining == 0:
        s.status = "stopped"; s.ended_at = now(); db.commit()
        audit(db, "session_stopped_guest", s.owner_id, s.id)
        await broadcast(s.id, {"type": "stopped", "by": "guest",
                               "guest_id": part.id if part else 0})
        return {"ok": True, "status": "stopped", "session_status": "stopped"}
    db.commit()
    return {"ok": True, "status": "stopped", "session_status": s.status,
            "guests_remaining": remaining}

@app.post("/api/guest/{token}/location")
async def guest_location(token: str, body: LocationIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "guest-action", 120)
    s = guest_session(db, token)
    part = _require_active_participant(db, s, request)
    if "location" not in _granted_of(s, part):
        raise HTTPException(403, "Location was not allowed by guest")
    if not (-90 <= body.lat <= 90 and -180 <= body.lon <= 180):
        raise HTTPException(422, "Invalid coordinates")
    name = part.name if part else s.guest_name
    db.add(LocationPing(session_id=s.id, participant_id=part.id if part else None,
                        guest_name=name or "", lat=body.lat, lon=body.lon,
                        accuracy=body.accuracy)); db.commit()
    await broadcast(s.id, {"type": "location", "lat": body.lat, "lon": body.lon,
                           "accuracy": body.accuracy, "guest_id": part.id if part else 0,
                           "guest_name": name or ""}, only_key="owner")
    return {"ok": True}

@app.post("/api/guest/{token}/contacts")
async def guest_contacts(token: str, body: ContactsIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "guest-action", 30)
    s = guest_session(db, token)
    part = _require_active_participant(db, s, request)
    if "contacts" not in _granted_of(s, part):
        raise HTTPException(403, "Contacts were not allowed by guest")
    name = part.name if part else s.guest_name
    saved = 0
    for c in body.contacts[:50]:  # only contacts the guest picked in the browser picker
        db.add(SharedContact(session_id=s.id, participant_id=part.id if part else None,
                             guest_name=name or "",
                             name=str(c.get("name", ""))[:200],
                             tel=str(c.get("tel", ""))[:100], email=str(c.get("email", ""))[:200]))
        saved += 1
    db.commit()
    audit(db, "contacts_shared", s.owner_id, s.id, f"{saved} contacts by guest#{part.id if part else 0}")
    await broadcast(s.id, {"type": "contacts", "count": saved,
                           "guest_id": part.id if part else 0, "guest_name": name or ""}, only_key="owner")
    return {"ok": True, "saved": saved}

@app.post("/api/guest/{token}/files")
async def guest_upload(token: str, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    rate_limit(request, "guest-upload", 20)
    s = guest_session(db, token)
    part = _require_active_participant(db, s, request)
    if "files" not in _granted_of(s, part):
        raise HTTPException(403, "File sharing was not allowed by guest")
    ct = (file.content_type or "").lower()
    if ct == "image/svg+xml" or not ct.startswith(ALLOWED_FILE_TYPES):
        raise HTTPException(415, "Only image/video/audio/pdf/text files the guest selects")
    chunks, total = [], 0
    while True:  # stream with cap; never load unbounded upload into memory
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_FILE_MB * 1024 * 1024:
            raise HTTPException(413, f"File too large, max {MAX_FILE_MB} MB")
        chunks.append(chunk)
    data = b"".join(chunks)
    # Magic-byte sniff: declared type must match content (no disguised HTML/SVG/exe)
    head = data[:16]
    sniff_ok = (
        (ct.startswith("image/jpeg") and head[:3] == b"\xff\xd8\xff") or
        (ct.startswith("image/png") and head[:8] == b"\x89PNG\r\n\x1a\n") or
        (ct.startswith("image/gif") and head[:6] in (b"GIF87a", b"GIF89a")) or
        (ct.startswith("image/webp") and head[:4] == b"RIFF" and head[8:12] == b"WEBP") or
        (ct.startswith("video/mp4") and head[4:8] == b"ftyp") or
        (ct.startswith("video/webm") and head[:4] == b"\x1a\x45\xdf\xa3") or
        (ct.startswith("audio/") and (head[:3] == b"ID3" or head[:4] in (b"RIFF", b"OggS") or head[4:8] == b"ftyp" or head[:2] == b"\xff\xfb")) or
        (ct.startswith("application/pdf") and head[:5] == b"%PDF-") or
        (ct.startswith("text/plain") and b"<" not in data[:512].lower().replace(b" ", b"")[:64] and b"\x00" not in data[:4096]))
    if not sniff_ok:
        raise HTTPException(415, "File type mile na / File content does not match its type")
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename or "file").name)[:120]
    stored = f"{s.id}_{new_token()[:12]}_{safe}"
    (UPLOAD_DIR / stored).write_bytes(data)
    name = part.name if part else s.guest_name
    row = SharedFile(session_id=s.id, participant_id=part.id if part else None,
                     guest_name=name or "", filename=safe, stored_name=stored,
                     content_type=file.content_type, size=len(data))
    db.add(row); db.commit(); db.refresh(row)
    audit(db, "file_shared", s.owner_id, s.id, f"{safe} by guest#{part.id if part else 0}")
    await broadcast(s.id, {"type": "file", "id": row.id, "filename": safe, "size": len(data),
                           "guest_id": part.id if part else 0, "guest_name": name or ""}, only_key="owner")
    return {"ok": True, "id": row.id, "filename": safe, "size": len(data)}

# Short-lived single-use WS tickets: long-lived tokens never go in WS URLs
# (URLs end up in proxy/server logs).
_ws_tickets: dict[str, tuple] = {}
def _make_ws_ticket(sid, role, pid=0):
    ticket = new_token()
    _ws_tickets[hash_token(ticket)] = (sid, role, int(pid or 0), time.time() + 120)
    return ticket
def _consume_ws_ticket(ticket, sid):
    rec = _ws_tickets.pop(hash_token(ticket or ""), None)
    if not rec or rec[0] != sid or rec[3] < time.time():
        return None
    return rec[1], rec[2]

@app.post("/api/sessions/{sid}/ws-ticket")
def owner_ws_ticket(sid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    return {"ticket": _make_ws_ticket(sid, "owner")}

@app.post("/api/guest/{token}/ws-ticket")
def guest_ws_ticket(token: str, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "join", 30)
    s = guest_session(db, token)
    part = _participant(db, s, request)
    if not part or part.status not in ("active", "waiting"):
        raise HTTPException(401, "Guest session thik nai / Participant required")
    return {"ticket": _make_ws_ticket(s.id, "guest", part.id)}

# ---------- websocket signaling (owner <-> each guest, per-guest routing) ----------
@app.websocket("/ws/{sid}")
async def ws_signaling(websocket: WebSocket, sid: int, ticket: str = ""):
    _auth = _consume_ws_ticket(ticket, sid)
    role, pid = _auth if _auth else ("", 0)
    db = next(get_db())
    my_key = None
    guest_id, guest_name, guest_status = 0, "", "active"
    try:
        s = db.get(LinkSession, sid)
        if not s or role not in ("owner", "guest"):
            await websocket.close(code=4404); return
        if role == "owner" and s.status not in ("invited", "active"):
            await websocket.close(code=4401); return
        if role == "guest" and s.status != "active":
            await websocket.close(code=4401); return
        if role == "owner":
            my_key = "owner"
        else:
            part = db.get(GuestParticipant, int(pid))
            if not part or part.session_id != sid or part.status not in ("active", "waiting"):
                await websocket.close(code=4401); return
            guest_id, guest_name = part.id, part.name or ""
            guest_status = part.status
            my_key = guest_key(guest_id)
        await websocket.accept()
        session_snapshot = session_dict(s, None, db) if role == "owner" else guest_session_dict(s, db.get(Owner, s.owner_id))
        db.close()  # don't hold a DB transaction open for the socket's lifetime
        peers.setdefault(sid, {})[my_key] = (websocket, asyncio.get_running_loop())
        await websocket.send_json({"type": "status", "session": session_snapshot,
                                   "guest_id": guest_id})
        if role == "guest":
            await broadcast(sid, {"type": "peer_joined", "role": role,
                                  "guest_id": guest_id, "guest_name": guest_name},
                            only_key="owner")
        else:
            await broadcast(sid, {"type": "peer_joined", "role": role}, only_guests=True)
        _msg_times: list[float] = []
        while True:
            raw = await websocket.receive_text()
            _now_ts = time.time()
            _msg_times = [x for x in _msg_times if _now_ts - x < 10]
            _msg_times.append(_now_ts)
            if len(_msg_times) > 120:  # flood guard: 120 msgs / 10s per socket
                await websocket.close(code=4429); return
            if len(raw) > 2_500_000:  # cap chat_image/voice_note payloads
                await websocket.close(code=4409); return
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            # Waiting-room guests: no signaling/chat/media until owner approves.
            # Re-check status so approval/block takes effect on live socket.
            if role == "guest" and mtype not in ("ping", "stop"):
                db3 = SessionLocal()
                try:
                    p3 = db3.get(GuestParticipant, guest_id)
                    guest_status = p3.status if p3 else "blocked"
                finally:
                    db3.close()
                if guest_status != "active":
                    continue
            if mtype == "ping":
                await websocket.send_json({"type": "pong"}); continue
            if mtype == "chat":
                text = str(msg.get("text", "")).strip()[:1000]
                if text:
                    await broadcast(sid, {"type": "chat", "from": role, "text": text,
                                          "guest_id": guest_id, "guest_name": guest_name,
                                          "at": now().isoformat()}, exclude_key=my_key)
            elif mtype == "recording" and role == "owner":
                # every guest must always see when the owner records
                await broadcast(sid, {"type": "recording", "on": bool(msg.get("on")),
                                      "from": "owner"}, only_guests=True)
            elif mtype in ("offer", "answer", "ice", "reaction", "voice_note", "chat_image", "mute_request", "battery", "subtitle"):
                if mtype == "mute_request" and role != "owner":
                    continue
                if mtype in ("chat_image", "voice_note"):
                    data = str(msg.get("data", ""))
                    ok_prefix = ("data:image/jpeg", "data:image/png", "data:image/webp", "data:image/gif") \
                        if mtype == "chat_image" else ("data:audio/",)
                    if not data.startswith(ok_prefix) or len(data) > 2_000_000:
                        continue
                    msg = {"type": mtype, "data": data}
                elif mtype == "reaction":
                    msg = {"type": mtype, "emoji": str(msg.get("emoji", ""))[:8]}
                elif mtype == "battery":
                    msg = {"type": mtype, "level": msg.get("level"), "charging": bool(msg.get("charging"))}
                elif mtype == "subtitle":
                    msg = {"type": mtype, "text": str(msg.get("text", ""))[:500]}
                elif mtype == "mute_request":
                    msg = {"type": mtype, "guest_id": msg.get("guest_id")}
                else:  # offer/answer/ice: keep only SDP/candidate fields
                    msg = {k: msg[k] for k in ("type", "sdp", "candidate", "guest_id") if k in msg}
                if role == "guest":
                    # guest signaling goes to the owner, stamped with guest_id
                    await broadcast(sid, {**msg, "from": "guest", "guest_id": guest_id,
                                          "guest_name": guest_name}, only_key="owner")
                else:
                    # owner signaling routes to ONE guest (guest_id in msg);
                    # without guest_id it goes to all guests (legacy 1-guest)
                    target = msg.get("guest_id")
                    if target is None:
                        await broadcast(sid, {**msg, "from": "owner"}, only_guests=True)
                    else:
                        await broadcast(sid, {**msg, "from": "owner"},
                                        only_key=guest_key(target))
            elif mtype == "stop":
                db2 = SessionLocal()
                try:
                    s2 = db2.get(LinkSession, sid)
                    if role == "guest" and guest_id:
                        part = db2.get(GuestParticipant, guest_id)
                        if part and part.status == "active":
                            part.status = "stopped"; part.ended_at = now(); db2.commit()
                        remaining = db2.query(GuestParticipant).filter_by(
                            session_id=sid, status="active").count()
                        if s2 and remaining == 0 and s2.status == "active":
                            s2.status = "stopped"; s2.ended_at = now(); db2.commit()
                            audit(db2, "session_stopped_guest_ws", s2.owner_id, sid)
                            await broadcast(sid, {"type": "stopped", "by": "guest",
                                                  "guest_id": guest_id})
                        else:
                            await broadcast(sid, {"type": "guest_left", "guest_id": guest_id,
                                                  "guest_name": guest_name, "by": "guest"},
                                            only_key="owner")
                    elif s2 and s2.status == "active":
                        db2.query(GuestParticipant).filter_by(
                            session_id=sid, status="active").update(
                            {"status": "stopped", "ended_at": now()})
                        s2.status = "stopped"; s2.ended_at = now(); db2.commit()
                        audit(db2, f"session_stopped_{role}_ws", s2.owner_id, sid)
                        await broadcast(sid, {"type": "stopped", "by": role,
                                              "guest_id": guest_id})
                finally:
                    db2.close()
                break
    except WebSocketDisconnect:
        pass
    finally:
        # only remove/broadcast if this socket is still the registered peer
        # (a rejected or replaced socket must not evict the live one)
        if my_key:
            cur = peers.get(sid, {}).get(my_key)
            if cur and cur[0] is websocket:
                peers[sid].pop(my_key, None)
                if role == "guest":
                    await broadcast(sid, {"type": "peer_left", "role": role,
                                          "guest_id": guest_id, "guest_name": guest_name},
                                    only_key="owner")
                else:
                    await broadcast(sid, {"type": "peer_left", "role": role}, only_guests=True)
        db.close()
