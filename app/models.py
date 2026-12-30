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

class LinkSession(Base):
    __tablename__ = "link_sessions"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True, nullable=False)
    title = Column(String(200), default="CamLink session")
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

class SharedFile(Base):
    __tablename__ = "shared_files"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("link_sessions.id"), index=True)
    filename = Column(String(255))
    stored_name = Column(String(255))
    content_type = Column(String(120))
    size = Column(Integer)
    created_at = Column(DateTime(timezone=True), default=now)

class SharedContact(Base):
    __tablename__ = "shared_contacts"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("link_sessions.id"), index=True)
    name = Column(String(200), default="")
    tel = Column(String(100), default="")
    email = Column(String(200), default="")
    created_at = Column(DateTime(timezone=True), default=now)

class LocationPing(Base):
    __tablename__ = "location_pings"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("link_sessions.id"), index=True)
    lat = Column(Float); lon = Column(Float); accuracy = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=True, index=True)
    session_id = Column(Integer, nullable=True, index=True)
    event = Column(String(80))
    detail = Column(Text, default="")
    ip = Column(String(80), default="")
    created_at = Column(DateTime(timezone=True), default=now)
