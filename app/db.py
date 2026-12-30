import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./camlink.db")
# Heroku-style postgres:// fix
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

IS_SQLITE = DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if IS_SQLITE else {}
def db_type() -> str:
    """'sqlite' or 'postgresql' — safe to show in /health (no URL/secrets)."""
    return "sqlite" if IS_SQLITE else "postgresql"
# Postgres-ready: set DATABASE_URL to a free Postgres (e.g. Neon) and
# accounts survive restarts/redeploys. pool_pre_ping + recycle keep the
# free-tier connection alive across idle sleeps.
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True,
                       pool_recycle=300, pool_size=5, max_overflow=5) if not IS_SQLITE else \
    create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
