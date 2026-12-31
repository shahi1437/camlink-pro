"""Community layer (v4.0.0): things that stay after a chat ends.

chirkut (notes), adda map, mirror words, dialect words, midnight radio,
30-day envelopes and the nightly loadshedding. Every number shown is real;
an empty pool says so instead of inventing content.
"""
import base64
import hashlib
import hmac
import json
import random
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_

from .db import SessionLocal
from .models import (DialectWord, DistrictLink, Envelope, MirrorWord, Note,
                     RadioClip, StrangerBan, now)
from .play import DIALECT_SEED, REGIONS, dialect_question
from .ratelimit import client_ip_from, rate_limit
from .security import SECRET, hash_ip, hash_token, known_device
from .stranger import (DISTRICTS, contains_contact_info, contains_harassment,
                       online_count)

router = APIRouter(tags=["social"])
DHAKA = timezone(timedelta(hours=6))
MIRROR_WORDS = {"mojar": "😂 মজার", "shanto": "🌿 শান্ত", "rohosshomoy": "🌙 রহস্যময়",
                "monbhalo": "☀️ মন ভালো করা", "buddhiman": "🧠 বুদ্ধিমান",
                "shahoshi": "🔥 সাহসী", "bhodro": "🤝 ভদ্র", "srotar": "👂 ভালো শ্রোতা"}
ENVELOPE_DAYS = 30
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def dhaka_day(offset: int = 0) -> str:
    return (now().astimezone(DHAKA) + timedelta(days=offset)).date().isoformat()


def ban_active(db, anon_hash: str, ip_hash: str) -> bool:
    rows = db.query(StrangerBan).filter(or_(
        StrangerBan.anon_hash == anon_hash, StrangerBan.ip_hash == ip_hash)).all()
    return any((b.kind or "full") == "full"
               and (b.expires_at is None or aware(b.expires_at) > now()) for b in rows)


def visitor(db, request: Request, anon_id: str) -> str:
    """Hashed browser id; banned visitors cannot use community features."""
    anon_id = (anon_id or "").strip()
    if len(anon_id) < 4:
        raise HTTPException(422, "আবার চেষ্টা করুন")
    anon_hash = known_device(request) or hash_token("anon:" + anon_id)
    if ban_active(db, anon_hash, hash_ip(client_ip_from(request))):
        raise HTTPException(403, "আপনার account বন্ধ করা হয়েছে")
    return anon_hash


def clean_text(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()[:limit]
    if len(text) < 2:
        raise HTTPException(422, "কিছু একটা লিখুন")
    if contains_contact_info(text):
        raise HTTPException(422, "নম্বর, email বা link দেওয়া যাবে না")
    if contains_harassment(text):
        raise HTTPException(422, "এই লেখাটা পাঠানো যাবে না")
    return text


class AnonIn(BaseModel):
    anon_id: str = Field(default="", max_length=64)


# ---------------- pulse + loadshedding ----------------
def loadshedding(at: datetime | None = None) -> dict:
    """10 dark minutes once a night, somewhere in 21:00-23:30 Dhaka. The
    moment is derived from the server secret, so nobody can look it up."""
    local = (at or now()).astimezone(DHAKA)
    digest = hmac.new(SECRET.encode(), f"dark:{local.date()}".encode(), hashlib.sha256).digest()
    start = local.replace(hour=21, minute=0, second=0, microsecond=0) + \
        timedelta(minutes=int.from_bytes(digest[:4], "big") % 141)
    left = 600 - (local - start).total_seconds()
    return {"on": 0 < left <= 600, "left": int(left) if 0 < left <= 600 else 0}


@router.get("/api/pulse")
def pulse():
    from .tong import tong_stats
    tong = tong_stats()
    return {"online": online_count() + tong["people"], "tong": tong,
            "loadshedding": loadshedding()}


# ---------------- chirkut ----------------
class NoteIn(AnonIn):
    text: str = Field(default="", max_length=400)
    district: str = Field(default="", max_length=30)


class NoteReplyIn(AnonIn):
    note_id: int = Field(gt=0)
    text: str = Field(default="", max_length=400)


@router.post("/api/notes")
def note_create(body: NoteIn, request: Request):
    rate_limit(request, "note-new", 60, 3600)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        text = clean_text(body.text, 280)
        recent = db.query(Note).filter(Note.anon_hash == me,
                                       Note.created_at > now() - timedelta(days=1)).count()
        if recent >= 5:
            raise HTTPException(429, "আজ ৫টা চিরকুট রেখেছেন, কাল আবার")
        db.query(Note).filter(Note.created_at < now() - timedelta(days=90)).delete()
        db.add(Note(anon_hash=me, text=text,
                    district=body.district if body.district in DISTRICTS else ""))
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@router.post("/api/notes/draw")
def note_draw(body: AnonIn, request: Request):
    """Hand me one unanswered note, reserved for 10 minutes."""
    rate_limit(request, "note-draw", 60)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        free = or_(Note.taken_until.is_(None), Note.taken_until < now(), Note.taken_by == me)
        pool = db.query(Note).filter(Note.status == "open", Note.anon_hash != me, free)\
            .order_by(Note.id).limit(40).all()
        if not pool:
            return {"note": None}
        n = random.choice(pool)
        db.query(Note).filter(Note.taken_by == me, Note.status == "open", Note.id != n.id)\
            .update({"taken_by": "", "taken_until": None})
        n.taken_by, n.taken_until = me, now() + timedelta(minutes=10)
        db.commit()
        return {"note": {"id": n.id, "text": n.text, "district": n.district or ""}}
    finally:
        db.close()


@router.post("/api/notes/reply")
def note_reply(body: NoteReplyIn, request: Request):
    rate_limit(request, "note-reply", 60, 3600)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        text = clean_text(body.text, 280)
        n = db.get(Note, body.note_id)
        if not n or n.status != "open" or n.taken_by != me or aware(n.taken_until) < now():
            raise HTTPException(409, "এই চিরকুটের সময় শেষ, নতুন একটা খুলুন")
        n.reply, n.reply_hash, n.status, n.seen = text, me, "answered", False
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@router.post("/api/notes/mine")
def note_mine(body: AnonIn, request: Request):
    rate_limit(request, "note-mine", 60)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        rows = db.query(Note).filter(Note.anon_hash == me, Note.status.in_(("open", "answered")))\
            .order_by(Note.id.desc()).limit(20).all()
        out = [{"id": n.id, "text": n.text, "reply": n.reply or "",
                "new": n.status == "answered" and not n.seen} for n in rows]
        for n in rows:
            if n.status == "answered":
                n.seen = True
        db.commit()
        return {"notes": out}
    finally:
        db.close()


@router.post("/api/notes/unread")
def note_unread(body: AnonIn, request: Request):
    rate_limit(request, "note-unread", 60)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        return {"unread": db.query(Note).filter_by(anon_hash=me, status="answered",
                                                   seen=False).count()}
    finally:
        db.close()


class ReportContentIn(AnonIn):
    kind: str = Field(max_length=10)
    id: int = Field(gt=0)


@router.post("/api/content/report")
def content_report(body: ReportContentIn, request: Request):
    """One report hides it at once; an admin decides if it comes back."""
    rate_limit(request, "content-report", 20, 3600)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        if body.kind == "note":
            row = db.get(Note, body.id)
            allowed = row and me in (row.taken_by, row.anon_hash)
        elif body.kind == "radio":
            row = db.get(RadioClip, body.id)
            allowed = row and row.status == "approved"
        else:
            raise HTTPException(422, "ঠিক নাই")
        if not allowed:
            raise HTTPException(404, "পাওয়া যায়নি")
        row.status = "hidden"
        db.commit()
        return {"ok": True}
    finally:
        db.close()


# ---------------- adda map ----------------
def record_link(a: str, b: str):
    """One completed adda between two self-declared districts."""
    if a not in DISTRICTS or b not in DISTRICTS:
        return
    a, b = sorted((a, b))
    db = SessionLocal()
    try:
        key = (dhaka_day(), a, b)
        row = db.get(DistrictLink, key)
        if not row:
            row = DistrictLink(day=key[0], a=a, b=b, count=0)
            db.add(row)
        row.count += 1
        db.commit()
    finally:
        db.close()


@router.get("/api/map")
def adda_map(request: Request):
    rate_limit(request, "map", 60)
    db = SessionLocal()
    try:
        def links(since):
            return [[a, b, int(n)] for a, b, n in
                    db.query(DistrictLink.a, DistrictLink.b, func.sum(DistrictLink.count))
                    .filter(DistrictLink.day >= since)
                    .group_by(DistrictLink.a, DistrictLink.b).all()]
        week = links(dhaka_day(-6))
        score: dict[str, int] = {}
        for a, b, n in week:
            for d in {a, b}:
                score[d] = score.get(d, 0) + n
        return {"today": links(dhaka_day()), "week": week,
                "rank": sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))}
    finally:
        db.close()


# ---------------- mirror ----------------
def give_word(anon_hash: str, word: str) -> bool:
    if word not in MIRROR_WORDS or not anon_hash:
        return False
    db = SessionLocal()
    try:
        row = db.get(MirrorWord, (anon_hash, word))
        if not row:
            row = MirrorWord(anon_hash=anon_hash, word=word, count=0)
            db.add(row)
        row.count += 1
        db.commit()
        return True
    finally:
        db.close()


@router.post("/api/mirror")
def mirror(body: AnonIn, request: Request):
    rate_limit(request, "mirror", 60)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        rows = db.query(MirrorWord).filter_by(anon_hash=me)\
            .order_by(MirrorWord.count.desc()).all()
        return {"words": [{"label": MIRROR_WORDS[r.word], "count": r.count}
                          for r in rows if r.word in MIRROR_WORDS],
                "total": sum(r.count for r in rows)}
    finally:
        db.close()


# ---------------- dialect ----------------
def dialect_pool(db) -> list:
    return DIALECT_SEED + [(w.word, w.region, w.meaning) for w in
                           db.query(DialectWord).filter_by(status="approved").limit(500)]


def new_dialect_question() -> dict:
    db = SessionLocal()
    try:
        return dialect_question(dialect_pool(db))
    finally:
        db.close()


class WordIn(AnonIn):
    word: str = Field(default="", max_length=60)
    region: str = Field(default="", max_length=30)
    meaning: str = Field(default="", max_length=80)


@router.get("/api/dialect")
def dialect_quiz(request: Request):
    rate_limit(request, "dialect", 60)
    db = SessionLocal()
    try:
        pool = dialect_pool(db)
        picked = random.sample(pool, 5)
        return {"questions": [dialect_question(pool, p) for p in picked], "regions": REGIONS}
    finally:
        db.close()


@router.post("/api/dialect")
def dialect_submit(body: WordIn, request: Request):
    rate_limit(request, "dialect-new", 15, 3600)
    db = SessionLocal()
    try:
        visitor(db, request, body.anon_id)
        if body.region not in REGIONS:
            raise HTTPException(422, "এলাকা বেছে নিন")
        if db.query(DialectWord).filter_by(status="pending").count() >= 500:
            raise HTTPException(429, "অনেক শব্দ জমে আছে, পরে দিন")
        db.add(DialectWord(word=clean_text(body.word, 40), region=body.region,
                           meaning=clean_text(body.meaning, 60)))
        db.commit()
        return {"ok": True}
    finally:
        db.close()


# ---------------- midnight radio ----------------
_AUDIO_RE = re.compile(
    r"^data:audio/(?:webm|mp4|ogg|mpeg|wav|x-m4a|aac)(?:;codecs=[\w.,\"-]+)?;base64,")


class ClipIn(AnonIn):
    title: str = Field(default="", max_length=80)
    data: str = Field(max_length=700_000)


@router.post("/api/radio")
def radio_submit(body: ClipIn, request: Request):
    rate_limit(request, "radio-new", 10, 3600)
    db = SessionLocal()
    try:
        me = visitor(db, request, body.anon_id)
        title = clean_text(body.title, 60)
        head = _AUDIO_RE.match(body.data)
        try:
            ok = bool(head) and len(base64.b64decode(body.data[head.end():], validate=True)) > 500
        except ValueError:
            ok = False
        if not ok:
            raise HTTPException(422, "Recording ঠিক হয়নি, আবার করুন")
        if db.query(RadioClip).filter_by(anon_hash=me, status="pending").count() >= 2:
            raise HTTPException(429, "আপনার আগের recording admin শুনছেন, একটু অপেক্ষা করুন")
        if db.query(RadioClip).filter_by(status="pending").count() >= 100:
            raise HTTPException(429, "অনেক recording জমে আছে, কাল দিন")
        db.query(RadioClip).filter(RadioClip.created_at < now() - timedelta(days=30)).delete()
        db.add(RadioClip(anon_hash=me, title=title, data=body.data))
        db.commit()
        return {"ok": True}
    finally:
        db.close()


def _on_air(db):
    return db.query(RadioClip).filter(RadioClip.status == "approved", RadioClip.air_at <= now(),
                                      RadioClip.air_at > now() - timedelta(days=7))


@router.get("/api/radio")
def radio_list(request: Request):
    rate_limit(request, "radio", 60)
    db = SessionLocal()
    try:
        rows = _on_air(db).order_by(RadioClip.air_at.desc(), RadioClip.id).limit(50)
        return {"clips": [{"id": r.id, "title": r.title} for r in
                          rows.with_entities(RadioClip.id, RadioClip.title)]}
    finally:
        db.close()


@router.get("/api/radio/{clip_id}")
def radio_clip(clip_id: int, request: Request):
    rate_limit(request, "radio-clip", 60)
    db = SessionLocal()
    try:
        row = _on_air(db).filter(RadioClip.id == clip_id).first()
        if not row:
            raise HTTPException(404, "পাওয়া যায়নি")
        return {"title": row.title, "data": row.data}
    finally:
        db.close()


# ---------------- 30-day envelope ----------------
def seal_envelope(letters: list[str]) -> str:
    code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(10))
    db = SessionLocal()
    try:
        db.add(Envelope(code_hash=hash_token("env:" + code),
                        letters_json=json.dumps(letters, ensure_ascii=False),
                        open_at=now() + timedelta(days=ENVELOPE_DAYS)))
        db.commit()
        return code
    finally:
        db.close()


class CodeIn(BaseModel):
    code: str = Field(default="", max_length=20)


@router.post("/api/envelope")
def envelope_open(body: CodeIn, request: Request):
    rate_limit(request, "envelope", 30, 600)
    db = SessionLocal()
    try:
        row = db.get(Envelope, hash_token("env:" + body.code.strip().upper()))
        if not row:
            raise HTTPException(404, "এই code-এ কোনো খাম নেই")
        left = (aware(row.open_at) - now()).total_seconds()
        if left > 0:
            return {"open": False, "days_left": int(left // 86400) + 1}
        return {"open": True, "letters": json.loads(row.letters_json)}
    finally:
        db.close()


# ---------------- admin queue (called from main.py behind require_admin) ----------------
def admin_queue(db) -> dict:
    return {"words": [{"id": w.id, "word": w.word, "region": REGIONS.get(w.region, w.region),
                       "meaning": w.meaning} for w in
                      db.query(DialectWord).filter_by(status="pending").order_by(DialectWord.id).limit(50)],
            "clips": [{"id": c.id, "title": c.title, "data": c.data, "status": c.status} for c in
                      db.query(RadioClip).filter(RadioClip.status.in_(("pending", "hidden")))
                      .order_by(RadioClip.id).limit(10)],
            "notes": [{"id": n.id, "text": n.text, "reply": n.reply or ""} for n in
                      db.query(Note).filter_by(status="hidden").order_by(Note.id).limit(50)]}


def admin_decide(db, kind: str, row_id: int, approve: bool) -> bool:
    model = {"word": DialectWord, "clip": RadioClip, "note": Note}.get(kind)
    row = db.get(model, row_id) if model else None
    if not row:
        return False
    if not approve:
        db.delete(row)
    elif kind == "note":
        row.status = "answered" if row.reply else "open"
    else:
        row.status = "approved"
        if kind == "clip" and row.air_at is None:  # new clips air at the next Dhaka midnight
            row.air_at = (now().astimezone(DHAKA) + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    db.commit()
    return True
