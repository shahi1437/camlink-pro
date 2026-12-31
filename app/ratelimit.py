import os
import time
from collections import defaultdict, deque
from fastapi import HTTPException, Request

_hits = defaultdict(deque)

def client_ip_from(request: Request) -> str:
    # Render sits behind Cloudflare, which always overwrites this header.
    cf = request.headers.get("cf-connecting-ip", "").strip()
    if cf and os.environ.get("RENDER"):
        return cf
    # Render appends the real client IP as the LAST X-Forwarded-For entry.
    # Earlier entries are client-supplied and spoofable, never trust them.
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"

def _check(key: str, limit: int, window: int):
    now = time.time()
    q = _hits[key]
    while q and q[0] < now - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many requests, please wait / একটু অপেক্ষা করুন")
    q.append(now)
    if len(_hits) > 10000:  # bound memory
        for k in [k for k, v in _hits.items() if not v or v[-1] < now - 3600]:
            _hits.pop(k, None)

def rate_limit(request: Request, bucket: str, limit: int = 20, window: int = 60):
    _check(f"{bucket}:{client_ip_from(request)}", limit, window)

def rate_limit_key(bucket: str, key: str, limit: int, window: int):
    """Per-account / per-session limit (survives IP rotation)."""
    _check(f"{bucket}:{key}", limit, window)
