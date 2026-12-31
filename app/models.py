from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, Float, Boolean
from .db import Base

def now():
    return datetime.now(timezone.utc)

class Owner(Base):
    __tablename__ = "owners"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(512), nullable=False)
    display_name = Column(String(120), default="")
    created_at = Column(DateTime(timezone=True), default=now)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    # email OTP verification: account inactive until verified
    email_verified = Column(Boolean, default=False)
    otp_hash = Column(String(128), nullable=True)  # HMAC hash, never plain OTP
    otp_expires_at = Column(DateTime(timezone=True), nullable=True)
    otp_attempts = Column(Integer, default=0)
    otp_last_sent_at = Column(DateTime(timezone=True), nullable=True)
    # password reset: only the token hash is stored, single-use, short-lived
    reset_token_hash = Column(String(128), nullable=True)
    reset_expires_at = Column(DateTime(timezone=True), nullable=True)
    reset_last_sent_at = Column(DateTime(timezone=True), nullable=True)
    # bumped on password reset so every old login token stops working
    auth_version = Column(Integer, default=0)

class LinkSession(Base):
    __tablename__ = "link_sessions"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True, nullable=False)
    title = Column(String(200), default="আড্ডামেলা")
    guest_token_hash = Column(String(128), unique=True, index=True, nullable=False)
    status = Column(String(30), default="invited")  # invited|active|stopped|revoked|expired
    requested_permissions = Column(Text, default="camera,microphone")  # csv
    granted_permissions = Column(Text, default="")  # csv, set only after guest consent
    guest_name = Column(String(120), default="")
    device_info = Column(Text, default="{}")
    created_at = Column(DateTime(timezone=True), default=now)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    max_guests = Column(Integer, default=3)  # one invite link, up to 3 guests at once
    preset_guest_name = Column(String(120), default="")
    link_password_hash = Column(String(512), nullable=True)
    waiting_room = Column(Boolean, default=False)

class GuestParticipant(Base):
    """One consented guest on a session. Up to LinkSession.max_guests (<=3)
    can be active at once on the same invite link; each has own consent,
    own WebRTC peer connection to the owner, own stop."""
    __tablename__ = "guest_participants"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("link_sessions.id"), index=True, nullable=False)
    name = Column(String(120), default="")
    token_hash = Column(String(128), index=True, nullable=False)  # participant secret, hashed
    status = Column(String(30), default="active")  # active|stopped|left
    granted_permissions = Column(Text, default="")
    device_info = Column(Text, default="{}")
    ip_hash = Column(String(128), default="")  # hashed, for block enforcement
    joined_at = Column(DateTime(timezone=True), default=now)
    ended_at = Column(DateTime(timezone=True), nullable=True)

class SharedFile(Base):
    __tablename__ = "shared_files"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("link_sessions.id"), index=True)
    participant_id = Column(Integer, nullable=True, index=True)
    guest_name = Column(String(120), default="")
    filename = Column(String(255))
    stored_name = Column(String(255))
    content_type = Column(String(120))
    size = Column(Integer)
    created_at = Column(DateTime(timezone=True), default=now)

class SharedContact(Base):
    __tablename__ = "shared_contacts"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("link_sessions.id"), index=True)
    participant_id = Column(Integer, nullable=True, index=True)
    guest_name = Column(String(120), default="")
    name = Column(String(200), default="")
    tel = Column(String(100), default="")
    email = Column(String(200), default="")
    created_at = Column(DateTime(timezone=True), default=now)

class LocationPing(Base):
    __tablename__ = "location_pings"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("link_sessions.id"), index=True)
    participant_id = Column(Integer, nullable=True, index=True)
    guest_name = Column(String(120), default="")
    lat = Column(Float); lon = Column(Float); accuracy = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)

class StrangerReport(Base):
    """Stranger-mode moderation report. IPs hashed only; message snapshot
    is the last <=10 messages of the reported chat (moderation only)."""
    __tablename__ = "stranger_reports"
    id = Column(Integer, primary_key=True)
    reason = Column(String(30), default="other")
    reporter_ip_hash = Column(String(128), default="")
    partner_ip_hash = Column(String(128), default="")
    messages_json = Column(Text, default="[]")
    frame_data = Column(Text, default="")  # one frame, ONLY on report tap
    partner_anon_hash = Column(String(128), default="")
    status = Column(String(20), default="pending")  # pending|confirmed|dismissed
    session_code = Column(String(12), default="")
    district = Column(String(30), default="")
    created_at = Column(DateTime(timezone=True), default=now)


class StrangerBan(Base):
    """Confirmed-report ban: hashed IP + hashed device id only."""
    __tablename__ = "stranger_bans"
    id = Column(Integer, primary_key=True)
    ip_hash = Column(String(128), default="", index=True)
    anon_hash = Column(String(128), default="", index=True)
    kind = Column(String(10), default="full")  # video|full
    expires_at = Column(DateTime(timezone=True), nullable=True)  # None=permanent
    created_at = Column(DateTime(timezone=True), default=now)


class StrangerTrust(Base):
    """Per-device trust: completed chats before camera unlocks."""
    __tablename__ = "stranger_trust"
    anon_hash = Column(String(128), primary_key=True)
    chats_completed = Column(Integer, default=0)
    streak_days = Column(Integer, default=0)      # consecutive good-chat days
    last_good_day = Column(String(10), default="")  # YYYY-MM-DD (Dhaka)

class UserFeedback(Base):
    """Anonymous user feedback (v3.4.4). No personal data by design:
    no name/email/anon-id/IP/district/session is stored — only the
    rating, category, free text, where it was sent from, and time."""
    __tablename__ = "user_feedback"
    id = Column(Integer, primary_key=True)
    rating = Column(Integer, nullable=False)  # 1..5 stars
    category = Column(String(30), default="other", index=True)
    message = Column(Text, default="")
    source = Column(String(20), default="landing")  # landing|after_chat
    created_at = Column(DateTime(timezone=True), default=now, index=True)


class SiteSetting(Base):
    """Admin-controlled settings (announcement/maintenance/districts)."""
    __tablename__ = "site_settings"
    key = Column(String(80), primary_key=True)
    value = Column(Text, default="null")  # JSON
    updated_at = Column(DateTime(timezone=True), default=now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=True, index=True)
    session_id = Column(Integer, nullable=True, index=True)
    event = Column(String(80))
    detail = Column(Text, default="")
    ip = Column(String(80), default="")
    created_at = Column(DateTime(timezone=True), default=now)

class DailyVote(Base):
    """One vote per browser per Dhaka day; rows older than 30 days are purged."""
    __tablename__ = "daily_votes"
    day = Column(String(10), primary_key=True)
    anon_hash = Column(String(128), primary_key=True)
    choice = Column(Integer, nullable=False)


# ---------- v4.0.0 community layer (hashed browser id only, no names) ----------
class Note(Base):
    """Chirkut: one stranger leaves it, exactly one other stranger answers."""
    __tablename__ = "notes"
    id = Column(Integer, primary_key=True)
    anon_hash = Column(String(128), index=True, nullable=False)
    district = Column(String(30), default="")
    text = Column(String(300), nullable=False)
    status = Column(String(12), default="open", index=True)  # open|answered|hidden|removed
    taken_by = Column(String(128), default="")
    taken_until = Column(DateTime(timezone=True), nullable=True)
    reply = Column(String(300), default="")
    reply_hash = Column(String(128), default="", index=True)
    seen = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=now)


class DistrictLink(Base):
    """How many real addas joined two districts on a Dhaka day (a <= b)."""
    __tablename__ = "district_links"
    day = Column(String(10), primary_key=True)
    a = Column(String(30), primary_key=True)
    b = Column(String(30), primary_key=True)
    count = Column(Integer, default=0)


class MirrorWord(Base):
    __tablename__ = "mirror_words"
    anon_hash = Column(String(128), primary_key=True)
    word = Column(String(20), primary_key=True)
    count = Column(Integer, default=0)


class DialectWord(Base):
    """User-submitted regional word; shown only after admin approval."""
    __tablename__ = "dialect_words"
    id = Column(Integer, primary_key=True)
    word = Column(String(40), nullable=False)
    region = Column(String(30), nullable=False)
    meaning = Column(String(60), nullable=False)
    status = Column(String(12), default="pending", index=True)
    created_at = Column(DateTime(timezone=True), default=now)


class RadioClip(Base):
    """Anonymous <=20s voice; airs the midnight after admin approval."""
    __tablename__ = "radio_clips"
    id = Column(Integer, primary_key=True)
    anon_hash = Column(String(128), index=True, nullable=False)
    title = Column(String(60), default="")
    data = Column(Text, nullable=False)
    status = Column(String(12), default="pending", index=True)  # pending|approved|hidden
    air_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class Envelope(Base):
    __tablename__ = "envelopes"
    code_hash = Column(String(128), primary_key=True)
    letters_json = Column(Text, nullable=False)
    open_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), default=now)
