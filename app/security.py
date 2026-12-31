import base64, hashlib, hmac, json, os, secrets, time

_env_secret = os.environ.get("CAMLINK_SECRET", "").strip()
if len(_env_secret) >= 16:
    SECRET = _env_secret
elif os.environ.get("RENDER") or os.environ.get("DATABASE_URL", "").startswith(("postgres://", "postgresql://")):
    raise RuntimeError("CAMLINK_SECRET env var (16+ chars) is required in production")
else:  # local dev only: random per-process secret, logins die on restart
    SECRET = secrets.token_urlsafe(32)

def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 600_000)
    return f"pbkdf2$600000${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"

def verify_password(pw: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, dk_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False

def hash_ip(ip: str) -> str:
    """Salted (keyed) IP hash: a leaked DB cannot reverse IPs by brute force."""
    return hmac.new(SECRET.encode(), f"ip:{ip}".encode(), hashlib.sha256).hexdigest()

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def new_token() -> str:
    return secrets.token_urlsafe(32)

def new_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"

def hash_otp(email: str, otp: str) -> str:
    # keyed HMAC: a leaked DB alone cannot brute-force the 6-digit code
    return hmac.new(SECRET.encode(), f"otp:{email.strip().lower()}:{otp}".encode(),
                    hashlib.sha256).hexdigest()

def verify_otp(email: str, otp: str, stored_hash: str) -> bool:
    return bool(stored_hash) and hmac.compare_digest(hash_otp(email, otp), stored_hash)

def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

JWT_DAYS = 30  # login once, stay logged in ~1 month

def make_jwt(owner_id: int, days: int = JWT_DAYS, auth_version: int = 0) -> str:
    header = _b64u(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    now_ts = int(time.time())
    payload = _b64u(json.dumps({"sub": owner_id, "ver": int(auth_version or 0),
                                "iat": now_ts, "exp": now_ts + days * 86400}).encode())
    sig = _b64u(hmac.new(SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"

def verify_jwt(token: str):
    try:
        header, payload, sig = token.split(".")
        expected = _b64u(hmac.new(SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if data["exp"] < time.time():
            return None
        return int(data["sub"])
    except Exception:
        return None


def verify_jwt_full(token: str):
    """Return (owner_id, auth_version) or None. Old tokens without ver = 0."""
    try:
        header, payload, sig = token.split(".")
        expected = _b64u(hmac.new(SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if data["exp"] < time.time():
            return None
        return int(data["sub"]), int(data.get("ver", 0))
    except Exception:
        return None


# ---------- signed device cookie (keeps bans on the same browser) ----------
DEVICE_COOKIE = "am_device"

def device_cookie(anon_hash: str) -> str:
    return anon_hash + "." + hmac.new(SECRET.encode(), f"device:{anon_hash}".encode(), hashlib.sha256).hexdigest()

def known_device(request) -> str:
    """anon_hash from our own cookie, or "" when absent or tampered with."""
    raw = request.cookies.get(DEVICE_COOKIE, "")
    anon_hash = raw.split(".")[0]
    return anon_hash if raw and hmac.compare_digest(raw.encode(), device_cookie(anon_hash).encode()) else ""
