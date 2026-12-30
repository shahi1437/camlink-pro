import time
from collections import defaultdict, deque
from fastapi import HTTPException, Request

_hits = defaultdict(deque)

def rate_limit(request: Request, bucket: str, limit: int = 20, window: int = 60):
    ip = request.client.host if request.client else "unknown"
    key = f"{bucket}:{ip}"
    now = time.time()
    q = _hits[key]
    while q and q[0] < now - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many requests, please wait a minute / একটু অপেক্ষা করুন")
    q.append(now)
