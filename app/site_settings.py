"""Admin-controlled site settings persisted in DB (announcement,
maintenance mode, allowed districts). Defaults are safe/off."""
import json
from .db import SessionLocal
from .models import SiteSetting, now

DEFAULTS = {
    "announcement_text": "",
    "announcement_enabled": False,
    "maintenance_mode": False,
    "maintenance_message": "সাময়িক রক্ষণাবেক্ষণ চলছে — একটু পরে আবার আসুন / Maintenance in progress",
    "allowed_districts": None,  # None = env/default (all); list = admin choice
}


def get_settings(db=None) -> dict:
    own = db is None
    db = db or SessionLocal()
    try:
        out = dict(DEFAULTS)
        for row in db.query(SiteSetting).all():
            if row.key in out:
                try:
                    out[row.key] = json.loads(row.value or "null")
                except Exception:
                    out[row.key] = row.value
        return out
    except Exception:
        return dict(DEFAULTS)
    finally:
        if own:
            db.close()


def save_settings(db, updates: dict) -> dict:
    for key, value in updates.items():
        if key not in DEFAULTS:
            continue
        row = db.get(SiteSetting, key)
        if row is None:
            row = SiteSetting(key=key)
            db.add(row)
        row.value = json.dumps(value, ensure_ascii=False)
        row.updated_at = now()
    db.commit()
    return get_settings(db)
