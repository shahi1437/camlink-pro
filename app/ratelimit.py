import time
from collections import defaultdict, deque
from fastapi import HTTPException, Request

_hits = defaultdict(deque)

def rate_limit(request: Request, bucket: str, limit: int = 20, window: int = 60):
    fwd=request.headers.get("x-forwarded-for",""); ip=fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")
    key = f"{bucket}:{ip}"
    now = time.time()
    q = _hits[key]
    while q and q[0] < now - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many requests, please wait a minute / একটু অপেক্ষা করুন")
    q.append(now)
