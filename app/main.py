"""CamLink Pro - consent-first camera/mic/location/file sharing via invite link.
No covert access: guest sees exactly what is requested, must tap Allow,
sees a LIVE indicator, and can stop instantly at any time.
"""
import asyncio, hmac, io, json, logging, os, re
from datetime import datetime, timezone, timedelta
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, UploadFile, File, Header
from fastapi.responses import HTMLResponse, FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .db import Base, engine, get_db, SessionLocal
from .models import Owner, LinkSession, SharedFile, SharedContact, LocationPing, AuditLog, now
from .security import (hash_password, verify_password, hash_token, new_token,
                       make_jwt, verify_jwt, JWT_DAYS, new_otp, hash_otp, verify_otp)
from .emailcheck import validate_email, FAKE_MSG
from .mailer import mail_configured, mail_provider, send_otp_email, otp_test_mode

log = logging.getLogger(__name__)
from .ratelimit import rate_limit

VERSION = "1.5.0"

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
# lightweight migration for existing DBs (create_all does not add columns)
try:
    from sqlalchemy import inspect as _inspect, text as _text
    _cols = [c["name"] for c in _inspect(engine).get_columns("owners")]
    _add = {"last_login_at": "TIMESTAMP WITH TIME ZONE", "email_verified": "BOOLEAN",
            "otp_hash": "VARCHAR(128)", "otp_expires_at": "TIMESTAMP WITH TIME ZONE",
            "otp_attempts": "INTEGER", "otp_last_sent_at": "TIMESTAMP WITH TIME ZONE"}
    with engine.begin() as _conn:
        for _col, _type in _add.items():
            if _col not in _cols:
                _conn.execute(_text(f"ALTER TABLE owners ADD COLUMN {_col} {_type}"))
        if "email_verified" not in _cols:  # accounts from before OTP stay active
            _conn.execute(_text("UPDATE owners SET email_verified = TRUE"))
except Exception:
    pass
app = FastAPI(title="CamLink Pro", version=VERSION)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

# live websocket peers: session_id -> {role: websocket}
peers: dict[int, dict[str, WebSocket]] = {}

def audit(db, event, owner_id=None, session_id=None, detail="", ip=""):
    db.add(AuditLog(event=event, owner_id=owner_id, session_id=session_id, detail=detail[:500], ip=ip))
    db.commit()

def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else ""

def current_owner(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> Owner:
    token = authorization.removeprefix("Bearer ").strip()
    oid = verify_jwt(token) if token else None
    owner = db.get(Owner, oid) if oid else None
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
    if s.status == "invited" and aware(s.expires_at) < now():  # expiry kills unused invite, not a live session
        s.status = "expired"; s.ended_at = now(); db.commit()
    return s

def guest_session(db, token: str) -> LinkSession:
    s = db.query(LinkSession).filter_by(guest_token_hash=hash_token(token)).first()
    if not s:
        raise HTTPException(404, "Invalid or expired invite link")
    if s.status == "invited" and aware(s.expires_at) < now():  # expiry kills unused invite, not a live session
        s.status = "expired"; s.ended_at = now(); db.commit()
    if s.status in ("revoked", "expired", "stopped"):
        raise HTTPException(410, f"Session is {s.status}")
    return s

def session_dict(s: LinkSession, owner: Owner | None = None):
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
        "guest_connected": "guest" in peers.get(s.id, {}),
        "owner_connected": "owner" in peers.get(s.id, {}),
    }

async def broadcast(sid: int, msg: dict, exclude_role: str | None = None):
    current = asyncio.get_running_loop()
    for role, (ws, loop) in list(peers.get(sid, {}).items()):
        if role == exclude_role:
            continue
        try:
            if loop is current:
                await ws.send_json(msg)
            else:  # peer socket lives on another event loop (e.g. tests)
                fut = asyncio.run_coroutine_threadsafe(ws.send_json(msg), loop)
                await asyncio.wrap_future(fut)
        except Exception:
            peers.get(sid, {}).pop(role, None)

# ---------- schemas ----------
class AuthIn(BaseModel):
    email: str; password: str = Field(min_length=8); display_name: str = ""
class OtpIn(BaseModel):
    email: str; otp: str = ""
class CreateSessionIn(BaseModel):
    title: str = "CamLink session"
    permissions: list[str] = ["camera", "microphone"]
    expiry_minutes: int = Field(default=10, ge=5, le=1440)
class ConsentIn(BaseModel):
    guest_name: str = ""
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

@app.get("/", response_class=HTMLResponse)
def home(): return page("owner.html")

@app.get("/admin", response_class=HTMLResponse)
def admin_page(): return page("admin.html")

@app.get("/join/{token}", response_class=HTMLResponse)
def join_page(token: str): return page("guest.html")

@app.get("/health")
def health(): return {"ok": True, "version": VERSION, "otp_enabled": otp_enabled()}

@app.get("/manifest.webmanifest")
def manifest():
    # PWA manifest: home-screen app keeps its own storage (login stays saved)
    return JSONResponse({
        "name": "CamLink Pro", "short_name": "CamLink",
        "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#0b1026", "theme_color": "#0b1026",
        "icons": [{"src": "/static/icon.svg", "sizes": "any",
                   "type": "image/svg+xml", "purpose": "any"}]},
        media_type="application/manifest+json")

@app.get("/api/ice-servers")
def ice_servers():
    servers = [{"urls": [u.strip() for u in os.environ.get(
        "STUN_URL", "stun:stun.l.google.com:19302,stun:stun1.l.google.com:19302").split(",") if u.strip()]}]
    if os.environ.get("TURN_URL"):
        servers.append({"urls": [u.strip() for u in os.environ["TURN_URL"].split(",") if u.strip()],
                        "username": os.environ.get("TURN_USERNAME", ""),
                        "credential": os.environ.get("TURN_CREDENTIAL", "")})
    return {"iceServers": servers}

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
    return {"token": make_jwt(owner.id), "email": owner.email, "otp_required": False,
            "display_name": owner.display_name or "", "expires_in_days": JWT_DAYS}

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
    if not otp_enabled():
        # Simple mode (default): register = account ready + logged in, no OTP/mail setup.
        if owner:
            raise HTTPException(409, "এই email দিয়ে আগেই account আছে — Register না, Login বাটনে চাপুন / Email already registered, please login")
        owner = Owner(email=email, password_hash=hash_password(body.password),
                      display_name=body.display_name[:120], email_verified=True,
                      last_login_at=now())
        db.add(owner); db.commit(); db.refresh(owner)
        audit(db, "owner_registered", owner_id=owner.id, ip=client_ip(request))
        return _auth_ok(owner)
    if not otp_test_mode() and not mail_configured():
        raise HTTPException(503, SMTP_PENDING_MSG)  # never fake-send
    if owner and owner.email_verified:
        raise HTTPException(409, "এই email দিয়ে আগেই account আছে — Register না, Login বাটনে চাপুন / Email already registered, please login")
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
    if not otp_enabled():
        raise HTTPException(409, "OTP বন্ধ আছে — সরাসরি Login করুন / OTP is off, please login directly")
    email = _real_email_or_422(body.email)
    owner = db.query(Owner).filter_by(email=email).first()
    if not owner:
        raise HTTPException(404, "এই email-এ account নেই — আগে Register করুন / No account for this email")
    if owner.email_verified:
        raise HTTPException(409, "Email আগেই verify হয়েছে — Login করুন / Already verified, please login")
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
    if not otp_enabled():
        raise HTTPException(409, "OTP বন্ধ আছে — সরাসরি Login করুন / OTP is off, please login directly")
    email = _real_email_or_422(body.email)
    owner = db.query(Owner).filter_by(email=email).first()
    if not owner:
        raise HTTPException(404, "এই email-এ account নেই — আগে Register করুন / No account for this email")
    if owner.email_verified:
        raise HTTPException(409, "Email আগেই verify হয়েছে — Login করুন / Already verified, please login")
    _check_cooldown(owner)
    return _send_otp(db, owner, request)

@app.post("/api/auth/login")
def login(body: AuthIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "auth", 60)
    email = _real_email_or_422(body.email)
    owner = db.query(Owner).filter_by(email=email).first()
    if not owner or not verify_password(body.password, owner.password_hash):
        audit(db, "login_failed", owner_id=owner.id if owner else None, ip=client_ip(request))
        raise HTTPException(401, "Email বা password ভুল। আগে register না করে থাকলে আগে Register করুন / Wrong email or password")
    if not otp_enabled() and not owner.email_verified:
        owner.email_verified = True  # OTP off: old unverified account just logs in
        owner.otp_hash = None; owner.otp_expires_at = None; owner.otp_attempts = 0
    if otp_enabled() and not owner.email_verified:
        return JSONResponse(status_code=403, content={
            "detail": "আগে email-এ পাঠানো OTP দিয়ে verify করুন / Verify your email with the OTP first",
            "otp_required": True, "email": owner.email})
    owner.last_login_at = now(); db.commit()
    audit(db, "owner_login", owner_id=owner.id, ip=client_ip(request))
    return _auth_ok(owner)

@app.get("/api/me")
def me(owner: Owner = Depends(current_owner)):
    """Session check: 200 = saved login still valid (30-day JWT)."""
    return {"id": owner.id, "email": owner.email,
            "display_name": owner.display_name or "",
            "last_login_at": owner.last_login_at.isoformat() if owner.last_login_at else None}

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
                    expires_at=now() + timedelta(minutes=body.expiry_minutes))
    db.add(s); db.commit(); db.refresh(s)
    audit(db, "session_created", owner.id, s.id, ",".join(perms), client_ip(request))
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.url.netloc).split(",")[0].strip()
    if host.endswith(".onrender.com"):
        proto = "https"  # camera/mic require a secure context
    base = f"{proto}://{host}"
    return {**session_dict(s, owner), "invite_url": f"{base}/join/{token}", "guest_token": token}

@app.get("/api/sessions")
def list_sessions(owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    rows = db.query(LinkSession).filter_by(owner_id=owner.id).order_by(LinkSession.id.desc()).limit(100).all()
    for s in rows:
        session_or_404(db, s.id)
    return [session_dict(s, owner) for s in rows]

@app.get("/api/sessions/{sid}")
def get_session(sid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    files = db.query(SharedFile).filter_by(session_id=sid).all()
    contacts = db.query(SharedContact).filter_by(session_id=sid).all()
    pings = db.query(LocationPing).filter_by(session_id=sid).order_by(LocationPing.id.desc()).limit(20).all()
    return {**session_dict(s, owner),
            "files": [{"id": f.id, "filename": f.filename, "size": f.size, "content_type": f.content_type} for f in files],
            "contacts": [{"name": c.name, "tel": c.tel, "email": c.email} for c in contacts],
            "locations": [{"lat": p.lat, "lon": p.lon, "accuracy": p.accuracy,
                           "at": p.created_at.isoformat() if p.created_at else None} for p in pings]}

@app.post("/api/sessions/{sid}/revoke")
async def revoke_session(sid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    s.status = "revoked"; s.ended_at = now(); db.commit()
    audit(db, "session_revoked", owner.id, sid)
    await broadcast(sid, {"type": "stopped", "by": "owner"})
    return session_dict(s, owner)

@app.post("/api/sessions/{sid}/stop")
async def owner_stop(sid: int, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    s.status = "stopped"; s.ended_at = now(); db.commit()
    audit(db, "session_stopped_owner", owner.id, sid)
    await broadcast(sid, {"type": "stopped", "by": "owner"})
    return session_dict(s, owner)

@app.get("/api/sessions/{sid}/qr.svg")
def session_qr(sid: int, url: str, owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    s = session_or_404(db, sid)
    if s.owner_id != owner.id: raise HTTPException(403, "Not your session")
    if "/join/" not in url: raise HTTPException(422, "QR url must be the invite url")
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=6)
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
    return FileResponse(path, filename=f.filename, media_type=f.content_type)

@app.get("/api/audit")
def audit_list(owner: Owner = Depends(current_owner), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).filter_by(owner_id=owner.id).order_by(AuditLog.id.desc()).limit(200).all()
    return [{"event": r.event, "session_id": r.session_id, "detail": r.detail,
             "at": r.created_at.isoformat() if r.created_at else None} for r in rows]


# ---------- admin panel (site owner only: owner login, ADMIN_KEY fallback) ----------
def require_admin(request: Request, authorization: str = Header(default=""),
                  x_admin_key: str = Header(default=""), db: Session = Depends(get_db)):
    rate_limit(request, "admin", 60)
    # Easy way: normal owner login. Only the site owner's email counts.
    token = authorization.removeprefix("Bearer ").strip()
    if token:
        oid = verify_jwt(token)
        owner = db.get(Owner, oid) if oid else None
        if owner:
            admin_email = os.environ.get("ADMIN_EMAIL", "shahidurrahmanshahi706@gmail.com").strip().lower()
            if owner.email.strip().lower() == admin_email:
                return True
            raise HTTPException(403, "এই account admin না / This account is not the site admin")
    # Fallback: ADMIN_KEY header (unchanged).
    key = os.environ.get("ADMIN_KEY", "")
    if x_admin_key:
        if not key:
            raise HTTPException(503, "Admin key not configured: set ADMIN_KEY env var")
        if hmac.compare_digest(x_admin_key, key):
            return True
        raise HTTPException(401, "Admin key ভুল / Wrong admin key")
    raise HTTPException(401, "আগে home page-এ নিজের email দিয়ে login করুন, তারপর এখানে আসুন / Login on the home page first")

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
        "guest_connected": "guest" in peers.get(s.id, {}),
        "owner_connected": "owner" in peers.get(s.id, {}),
    } for s in recent]
    audit_counts = dict(db.query(AuditLog.event, func.count(AuditLog.id)).group_by(AuditLog.event).all())
    recent_audit = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(50).all()
    return {
        "version": VERSION,
        "otp_enabled": otp_enabled(),
        "mail_provider": mail_provider(),
        "mail_configured": mail_configured(),
        "total_users": len(owners),
        "total_sessions": sum(by_status.values()),
        "active_sessions": by_status.get("active", 0),
        "sessions_by_status": by_status,
        "users": users,
        "recent_sessions": recent_sessions,
        "audit_summary": audit_counts,
        "recent_audit": [{"event": r.event, "session_id": r.session_id,
                          "owner_email": owner_map[r.owner_id].email if r.owner_id in owner_map else "",
                          "at": r.created_at.isoformat() if r.created_at else None} for r in recent_audit],
        "note": "Passwords are hashed and never shown / পাসওয়ার্ড hash করা থাকে, কখনো দেখানো হয় না",
    }

# ---------- guest (consent-first) ----------
@app.get("/api/guest/{token}")
def guest_info(token: str, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "join", 30)
    s = guest_session(db, token)
    owner = db.get(Owner, s.owner_id)
    return session_dict(s, owner)

@app.post("/api/guest/{token}/consent")
async def guest_consent(token: str, body: ConsentIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "join", 30)
    s = guest_session(db, token)
    requested = set(s.requested_permissions.split(","))
    granted = [p for p in body.granted_permissions if p in requested and p in ALLOWED_PERMISSIONS]
    if not granted:
        raise HTTPException(422, "Please allow at least one item, or close this page to decline")
    s.granted_permissions = ",".join(granted)
    s.guest_name = body.guest_name[:120]
    # basic device info only, whitelisted keys
    s.device_info = json.dumps({k: str(v)[:200] for k, v in body.device_info.items()
                                if k in ("platform", "language", "screen", "timezone", "browser")})
    s.status = "active"; s.started_at = s.started_at or now(); db.commit()
    audit(db, "guest_consented", s.owner_id, s.id, ",".join(granted), client_ip(request))
    await broadcast(s.id, {"type": "status", "session": session_dict(s)})
    await broadcast(s.id, {"type": "guest_joined", "guest_name": s.guest_name,
                           "granted_permissions": granted, "session_id": s.id})
    return session_dict(s)

@app.post("/api/guest/{token}/permissions")
async def guest_permissions(token: str, body: PermissionsIn, db: Session = Depends(get_db)):
    s = guest_session(db, token)
    requested = set(s.requested_permissions.split(","))
    granted = [p for p in body.granted_permissions if p in requested]
    s.granted_permissions = ",".join(granted); db.commit()
    audit(db, "guest_permissions_changed", s.owner_id, s.id, ",".join(granted))
    await broadcast(s.id, {"type": "permissions", "granted_permissions": granted})
    return session_dict(s)

@app.post("/api/guest/{token}/stop")
async def guest_stop(token: str, db: Session = Depends(get_db)):
    s = guest_session(db, token)
    s.status = "stopped"; s.ended_at = now(); db.commit()
    audit(db, "session_stopped_guest", s.owner_id, s.id)
    await broadcast(s.id, {"type": "stopped", "by": "guest"})
    return {"ok": True, "status": "stopped"}

@app.post("/api/guest/{token}/location")
async def guest_location(token: str, body: LocationIn, db: Session = Depends(get_db)):
    s = guest_session(db, token)
    if "location" not in s.granted_permissions.split(","):
        raise HTTPException(403, "Location was not allowed by guest")
    if not (-90 <= body.lat <= 90 and -180 <= body.lon <= 180):
        raise HTTPException(422, "Invalid coordinates")
    db.add(LocationPing(session_id=s.id, lat=body.lat, lon=body.lon, accuracy=body.accuracy)); db.commit()
    await broadcast(s.id, {"type": "location", "lat": body.lat, "lon": body.lon, "accuracy": body.accuracy})
    return {"ok": True}

@app.post("/api/guest/{token}/contacts")
async def guest_contacts(token: str, body: ContactsIn, db: Session = Depends(get_db)):
    s = guest_session(db, token)
    if "contacts" not in s.granted_permissions.split(","):
        raise HTTPException(403, "Contacts were not allowed by guest")
    saved = 0
    for c in body.contacts[:50]:  # only contacts the guest picked in the browser picker
        db.add(SharedContact(session_id=s.id, name=str(c.get("name", ""))[:200],
                             tel=str(c.get("tel", ""))[:100], email=str(c.get("email", ""))[:200]))
        saved += 1
    db.commit()
    audit(db, "contacts_shared", s.owner_id, s.id, f"{saved} contacts")
    await broadcast(s.id, {"type": "contacts", "count": saved})
    return {"ok": True, "saved": saved}

@app.post("/api/guest/{token}/files")
async def guest_upload(token: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    s = guest_session(db, token)
    if "files" not in s.granted_permissions.split(","):
        raise HTTPException(403, "File sharing was not allowed by guest")
    if not (file.content_type or "").startswith(ALLOWED_FILE_TYPES):
        raise HTTPException(415, "Only image/video/audio/pdf/text files the guest selects")
    data = await file.read()
    if len(data) > MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(413, f"File too large, max {MAX_FILE_MB} MB")
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename or "file").name)[:120]
    stored = f"{s.id}_{new_token()[:12]}_{safe}"
    (UPLOAD_DIR / stored).write_bytes(data)
    row = SharedFile(session_id=s.id, filename=safe, stored_name=stored,
                     content_type=file.content_type, size=len(data))
    db.add(row); db.commit(); db.refresh(row)
    audit(db, "file_shared", s.owner_id, s.id, safe)
    await broadcast(s.id, {"type": "file", "id": row.id, "filename": safe, "size": len(data)})
    return {"ok": True, "id": row.id, "filename": safe, "size": len(data)}

# ---------- websocket signaling ----------
@app.websocket("/ws/{sid}")
async def ws_signaling(websocket: WebSocket, sid: int, role: str, token: str):
    db = next(get_db())
    registered = False
    try:
        s = db.get(LinkSession, sid)
        if not s or role not in ("owner", "guest"):
            await websocket.close(code=4404); return
        if role == "owner":
            if verify_jwt(token) != s.owner_id:
                await websocket.close(code=4401); return
        else:
            if hash_token(token) != s.guest_token_hash or s.status != "active":
                await websocket.close(code=4401); return
        await websocket.accept()
        registered = True
        db.close()  # don't hold a DB transaction open for the socket's lifetime
        peers.setdefault(sid, {})[role] = (websocket, asyncio.get_running_loop())
        await websocket.send_json({"type": "status", "session": session_dict(s)})
        await broadcast(sid, {"type": "peer_joined", "role": role}, exclude_role=role)
        while True:
            msg = await websocket.receive_json()
            if msg.get("type") == "chat":
                text = str(msg.get("text", "")).strip()[:1000]
                if text:
                    await broadcast(sid, {"type": "chat", "from": role, "text": text,
                                          "at": now().isoformat()}, exclude_role=role)
            elif msg.get("type") == "recording" and role == "owner":
                # guest must always see when the owner records the consented session
                await broadcast(sid, {"type": "recording", "on": bool(msg.get("on"))},
                                exclude_role=role)
            elif msg.get("type") in ("offer", "answer", "ice", "permissions", "status", "ping"):
                if msg.get("type") == "ping":
                    await websocket.send_json({"type": "pong"}); continue
                await broadcast(sid, {**msg, "from": role}, exclude_role=role)
            elif msg.get("type") == "stop":
                db2 = SessionLocal()
                try:
                    s = db2.get(LinkSession, sid)
                    if s and s.status == "active":
                        s.status = "stopped"; s.ended_at = now(); db2.commit()
                        audit(db2, f"session_stopped_{role}_ws", s.owner_id, sid)
                finally:
                    db2.close()
                await broadcast(sid, {"type": "stopped", "by": role})
                break
    except WebSocketDisconnect:
        pass
    finally:
        # only remove/broadcast if this socket is still the registered peer
        # (a rejected or replaced socket must not evict the live one)
        cur = peers.get(sid, {}).get(role)
        if registered and cur and cur[0] is websocket:
            peers[sid].pop(role, None)
            await broadcast(sid, {"type": "peer_left", "role": role}, exclude_role=role)
        db.close()
