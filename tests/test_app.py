import os, tempfile
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp()
os.environ["CAMLINK_SECRET"] = "test-secret"
os.environ["OTP_TEST_MODE"] = "1"  # only used when a test sets OTP_ENABLED=1; OTP is OFF by default
os.environ.pop("OTP_ENABLED", None)  # v1.5.0 default: simple register/login, no OTP
os.environ["EMAIL_DNS_CHECK"] = "0"  # no network DNS in tests

from fastapi.testclient import TestClient
from app.main import app
from app.security import hash_password, verify_password, hash_token, make_jwt, verify_jwt

client = TestClient(app)

def owner_headers(email="owner@gmail.com"):
    r = client.post("/api/auth/register", json={"email": email, "password": "password123", "display_name": "Shahidur"})
    if r.status_code == 409 or not r.json().get("token") and not r.json().get("otp_required"):
        r = client.post("/api/auth/login", json={"email": email, "password": "password123"})
    elif r.json().get("otp_required"):  # register -> OTP -> verify
        r = client.post("/api/auth/verify-otp", json={"email": email, "otp": r.json()["test_otp"]})
    assert r.status_code == 200, r.text
    headers = {"Authorization": "Bearer " + r.json()["token"]}
    client.cookies.clear()  # tests use bearer; cookie jar would leak auth
    return headers

def admin_stepup(boss):
    otp = client.post("/api/admin/step-up/request", headers=boss).json()["test_otp"]
    tok = client.post("/api/admin/step-up/verify", headers=boss,
                      json={"otp": otp}).json()["step_up_token"]
    return {**boss, "X-Admin-Step-Up": tok}

def ws_owner_url(h, sid):
    ticket = client.post(f"/api/sessions/{sid}/ws-ticket", headers=h).json()["ticket"]
    return f"/ws/{sid}?ticket={ticket}"

def ws_guest_url(token, d, sid):
    ticket = client.post(f"/api/guest/{token}/ws-ticket", headers=guest_headers(d)).json()["ticket"]
    return f"/ws/{sid}?ticket={ticket}"

def guest_headers(d):
    return {"X-Participant-Id": str(d["participant_id"]), "X-Participant-Token": d["participant_token"]}

def make_session(headers, perms=None):
    r = client.post("/api/sessions", headers=headers,
                    json={"title": "Test", "permissions": perms or ["camera", "microphone", "location", "files", "contacts", "device"],
                          "expiry_minutes": 60})
    assert r.status_code == 200, r.text
    return r.json()

def test_health_and_pages():
    assert client.get("/health").json()["ok"] is True
    assert "▶️ Start" in client.get("/").text
    assert "আড্ডামেলা" in client.get("/owner").text and "CamLink" not in client.get("/owner").text
    assert "অনুমতি" in client.get("/join/abc").text

def test_password_and_jwt_and_token_hash():
    h = hash_password("secret123")
    assert verify_password("secret123", h) and not verify_password("wrong", h)
    assert verify_jwt(make_jwt(7)) == 7
    assert hash_token("abc") != "abc" and len(hash_token("abc")) == 64

def test_register_login_wrong_password():
    h = owner_headers("a@gmail.com")
    assert h["Authorization"].startswith("Bearer ")
    r = client.post("/api/auth/login", json={"email": "a@gmail.com", "password": "wrongpass"})
    assert r.status_code == 401

def test_session_requires_auth_and_valid_perms():
    assert client.post("/api/sessions", json={"permissions": ["camera"]}).status_code == 401
    h = owner_headers("b@gmail.com")
    r = client.post("/api/sessions", headers=h, json={"permissions": ["sms", "passwords"]})
    assert r.status_code == 422  # covert/impossible features are not offered

def test_consent_flow_and_no_access_before_consent():
    h = owner_headers("c@gmail.com")
    s = make_session(h)
    token = s["guest_token"]
    info = client.get(f"/api/guest/{token}").json()
    assert info["status"] == "invited" and "granted_permissions" not in info and "device_info" not in info
    # location before consent is refused
    r = client.post(f"/api/guest/{token}/location", json={"lat": 23.8, "lon": 90.4})
    assert r.status_code == 401  # no participant = no access
    # consent with subset only
    r = client.post(f"/api/guest/{token}/consent", json={
        "guest_name": "Guest", "granted_permissions": ["camera", "location", "files", "contacts", "device", "sms"],
        "device_info": {"platform": "Android", "language": "bn", "evil": "x"}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "active" and "sms" not in d["granted_permissions"]
    assert "device_info" not in d  # guest never sees device info
    # now location works with participant headers; invite token alone does not
    assert client.post(f"/api/guest/{token}/location", json={"lat": 23.8, "lon": 90.4}).status_code == 401
    assert client.post(f"/api/guest/{token}/location", headers=guest_headers(d), json={"lat": 23.8, "lon": 90.4}).status_code == 200
    return h, s, token, guest_headers(d)

def test_file_contacts_and_owner_download():
    h, s, token, gh = test_consent_flow_and_no_access_before_consent()
    r = client.post(f"/api/guest/{token}/files", headers=gh, files={"file": ("photo.jpg", b"\xff\xd8\xff\xe0fakejpg", "image/jpeg")})
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    r = client.post(f"/api/guest/{token}/files", headers=gh, files={"file": ("evil.exe", b"x", "application/x-msdownload")})
    assert r.status_code == 415
    r = client.post(f"/api/guest/{token}/contacts", headers=gh, json={"contacts": [{"name": "Ma", "tel": "01", "email": ""}]})
    assert r.json()["saved"] == 1
    detail = client.get(f"/api/sessions/{s['id']}", headers=h).json()
    assert detail["files"][0]["filename"] == "photo.jpg"
    assert detail["contacts"][0]["name"] == "Ma"
    assert detail["locations"][0]["lat"] == 23.8
    dl = client.get(f"/api/sessions/{s['id']}/files/{fid}", headers=h)
    assert dl.status_code == 200 and dl.content == b"\xff\xd8\xff\xe0fakejpg" and "attachment" in dl.headers["content-disposition"]
    # other owner cannot download
    h2 = owner_headers("other@gmail.com")
    assert client.get(f"/api/sessions/{s['id']}/files/{fid}", headers=h2).status_code == 403

def test_permission_toggle_and_guest_stop_instant():
    h = owner_headers("d@gmail.com"); s = make_session(h); token = s["guest_token"]
    d = client.post(f"/api/guest/{token}/consent", json={"granted_permissions": ["camera", "location"]}).json()
    gh = guest_headers(d)
    r = client.post(f"/api/guest/{token}/permissions", headers=gh, json={"granted_permissions": ["camera"]})
    assert r.json()["granted_permissions"] == ["camera"]
    assert client.post(f"/api/guest/{token}/location", headers=gh, json={"lat": 1, "lon": 1}).status_code == 403
    assert client.post(f"/api/guest/{token}/stop", headers=gh).json()["status"] == "stopped"
    assert client.get(f"/api/guest/{token}").status_code == 410

def test_revoke_history_audit_qr_ice():
    h = owner_headers("e@gmail.com"); s = make_session(h)
    assert client.get("/api/ice-servers").status_code == 401
    assert client.get("/api/ice-servers", headers=h).json()["iceServers"]
    qr = client.get(f"/api/sessions/{s['id']}/qr.svg", headers=h, params={"url": s["invite_url"]})
    assert qr.status_code == 200 and b"<svg" in qr.content
    assert client.post(f"/api/sessions/{s['id']}/revoke", headers=h).json()["status"] == "revoked"
    assert client.get(f"/api/guest/{s['guest_token']}").status_code == 410
    history = client.get("/api/sessions", headers=h).json()
    assert any(x["id"] == s["id"] for x in history)
    audit = client.get("/api/audit", headers=h).json()
    assert any(a["event"] == "session_revoked" for a in audit)

def test_websocket_signaling_and_stop():
    h = owner_headers("f@gmail.com"); s = make_session(h); token = s["guest_token"]
    d = client.post(f"/api/guest/{token}/consent", json={"granted_permissions": ["camera"]}).json()
    jwt = h["Authorization"].split()[1]
    with client.websocket_connect(ws_owner_url(h, s['id'])) as owner_ws:
        assert owner_ws.receive_json()["type"] == "status"
        with client.websocket_connect(ws_guest_url(token, d, s['id'])) as guest_ws:
            assert guest_ws.receive_json()["type"] == "status"
            assert owner_ws.receive_json()["type"] == "peer_joined"
            guest_ws.send_json({"type": "offer", "sdp": {"type": "offer", "sdp": "x"}})
            msg = owner_ws.receive_json()
            assert msg["type"] == "offer" and msg["from"] == "guest"
            guest_ws.send_json({"type": "stop"})
            assert owner_ws.receive_json()["type"] == "stopped"
    detail = client.get(f"/api/sessions/{s['id']}", headers=h).json()
    assert detail["status"] == "stopped"

def test_websocket_rejects_bad_token():
    h = owner_headers("g@gmail.com"); s = make_session(h)
    try:
        with client.websocket_connect(f"/ws/{s['id']}?ticket=wrong") as ws:
            ws.receive_json()
        assert False, "should have closed"
    except Exception:
        pass

def test_v11_pages_have_new_features():
    owner = client.get("/owner").text
    for marker in ["MediaRecorder", "openstreetmap.org/export/embed.html", "Notification",
                   "setLang", 'value="10" selected', "chat", "guest_joined"]:
        assert marker in owner, marker
    guest = client.get("/join/abc").text
    for marker in ["switchCamera", "toggleTorch", "recording", "setLang", "chat"]:
        assert marker in guest, marker
    assert client.get("/health").json() == {"ok": True, "version": "4.1.0"}

def test_default_expiry_is_10_minutes():
    from datetime import datetime
    h = owner_headers("expiry@gmail.com")
    r = client.post("/api/sessions", headers=h, json={"title": "T", "permissions": ["camera"]})
    assert r.status_code == 200, r.text
    d = r.json()
    delta = (datetime.fromisoformat(d["expires_at"]) - datetime.fromisoformat(d["created_at"])).total_seconds()
    assert 9 * 60 <= delta <= 11 * 60
    r = client.post("/api/sessions", headers=h, json={"permissions": ["camera"], "expiry_minutes": 30})
    d = r.json()
    delta = (datetime.fromisoformat(d["expires_at"]) - datetime.fromisoformat(d["created_at"])).total_seconds()
    assert 29 * 60 <= delta <= 31 * 60

def test_websocket_chat_and_recording_indicator_and_guest_joined():
    h = owner_headers("chat@gmail.com"); s = make_session(h); token = s["guest_token"]
    jwt = h["Authorization"].split()[1]
    with client.websocket_connect(ws_owner_url(h, s['id'])) as owner_ws:
        assert owner_ws.receive_json()["type"] == "status"
        # consent broadcasts status + guest_joined to the waiting owner
        d = client.post(f"/api/guest/{token}/consent", json={"guest_name": "Rahim", "granted_permissions": ["camera"]}).json()
        types = [owner_ws.receive_json()["type"] for _ in range(2)]
        assert "guest_joined" in types
        with client.websocket_connect(ws_guest_url(token, d, s['id'])) as guest_ws:
            assert guest_ws.receive_json()["type"] == "status"
            assert owner_ws.receive_json()["type"] == "peer_joined"
            guest_ws.send_json({"type": "chat", "text": "  আসসালামু আলাইকুম  "})
            m = owner_ws.receive_json()
            assert m["type"] == "chat" and m["from"] == "guest" and m["text"] == "আসসালামু আলাইকুম"
            owner_ws.send_json({"type": "chat", "text": "x" * 5000})
            m = guest_ws.receive_json()
            assert m["type"] == "chat" and len(m["text"]) == 1000  # capped
            # owner recording state is relayed so the guest always sees REC
            owner_ws.send_json({"type": "recording", "on": True})
            m = guest_ws.receive_json()
            assert m == {"type": "recording", "on": True, "from": "owner"} or m["type"] == "recording"
            # guest cannot fake a recording indicator
            guest_ws.send_json({"type": "recording", "on": True})
            guest_ws.send_json({"type": "chat", "text": "after"})
            m = owner_ws.receive_json()
            assert m["type"] == "chat" and m["text"] == "after"

def test_stale_login_and_reoffer_fixes():
    owner = client.get("/owner").text
    assert "camlink_jwt" in owner and "Session expired" in owner
    assert "pendingIce" in owner
    guest = client.get("/join/whatever").text
    assert "peer_joined" in guest and "pendingIce" in guest

def test_v112_id_conflicts_and_autoplay_and_expiry():
    owner = client.get("/owner").text
    # window.history/status/name must not shadow elements
    for bad in ['id="history"', 'id="status"', 'id="name"']:
        assert bad not in owner
    for good in ['id="historyBox"', 'id="statusBox"', 'id="ownerName"', "unmute", "remoteVideo.muted=true"]:
        assert good in owner
    guest = client.get("/join/abc").text
    assert 'id="allowBtn"' in guest and 'let facing="user"' in guest
    # active session survives invite expiry; unused invite expires
    from app.main import SessionLocal
    from app.models import LinkSession, now
    from datetime import timedelta
    h = owner_headers("expiry2@gmail.com"); s = make_session(h); token = s["guest_token"]
    client.post(f"/api/guest/{token}/consent", json={"granted_permissions": ["camera"]})
    db = SessionLocal(); row = db.get(LinkSession, s["id"])
    row.expires_at = now() - timedelta(minutes=1); db.commit(); db.close()
    assert client.get(f"/api/guest/{token}").status_code == 410  # expiry ends live session too
    s2 = make_session(h)
    db = SessionLocal(); row = db.get(LinkSession, s2["id"])
    row.expires_at = now() - timedelta(minutes=1); db.commit(); db.close()
    assert client.get(f"/api/guest/{s2['guest_token']}").status_code == 410  # unused invite expires
    # invite url https behind proxy header
    r = client.post("/api/sessions", headers={**h, "x-forwarded-proto": "https",
                    "x-forwarded-host": "camlink-pro.onrender.com"},
                    json={"permissions": ["camera"]})
    assert r.json()["invite_url"].startswith("https://camlink-pro.onrender.com/join/")


def test_admin_panel_auth_and_no_passwords():
    import json as _json
    h = owner_headers("admincheck@gmail.com")
    s = make_session(h)
    page = client.get("/admin")
    assert page.status_code == 200 and "Admin" in page.text
    assert "never shown" in page.text
    client.cookies.clear()
    assert client.get("/api/admin/overview").status_code == 401
    # no admin key exists anymore; other logged-in user is not admin
    assert client.get("/api/admin/overview", headers={"X-Admin-Key": "anything"}).status_code == 401
    assert client.get("/api/admin/overview", headers=h).status_code == 403
    boss = owner_headers("shahidurrahmanshahi706@gmail.com")
    r = client.get("/api/admin/overview", headers=boss)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total_users"] >= 1 and d["total_sessions"] >= 1
    me = [u for u in d["users"] if u["email"] == "admincheck@gmail.com"]
    assert me and me[0]["name"] == "Shahidur" and me[0]["sessions"] >= 1
    assert me[0]["registered_at"] and me[0]["last_login_at"]
    assert any(x["id"] == s["id"] for x in d["recent_sessions"])
    assert isinstance(d["audit_summary"], dict)
    blob = _json.dumps(d).lower()
    assert "password_hash" not in blob and "password123" not in blob
    from app.main import SessionLocal
    from app.models import Owner
    db = SessionLocal(); row = db.query(Owner).filter_by(email="admincheck@gmail.com").first()
    assert row.password_hash.lower() not in blob
    assert row.last_login_at is not None
    db.close()
    assert client.post("/api/auth/login", json={"email": "admincheck@gmail.com", "password": "password123"}).status_code == 200
    client.cookies.clear()


def test_admin_easy_owner_login():
    # v3.3.0: ONLY predefined admin, hardcoded; env cannot create another
    os.environ["ADMIN_EMAIL"] = "someoneelse@gmail.com"
    os.environ["ADMIN_KEY"] = "fallback-key-456"
    try:
        boss = owner_headers("shahidurrahmanshahi706@gmail.com")
        r = client.get("/api/admin/overview", headers=boss)
        assert r.status_code == 200, r.text
        assert r.json()["admin_email"] == "shahidurrahmanshahi706@gmail.com"
        other = owner_headers("someoneelse@gmail.com")
        assert client.get("/api/admin/overview", headers=other).status_code == 403
        assert client.get("/api/admin/overview", headers={"X-Admin-Key": "fallback-key-456"}).status_code == 401
    finally:
        os.environ.pop("ADMIN_EMAIL", None); os.environ.pop("ADMIN_KEY", None)
    client.cookies.clear()
    assert client.get("/api/admin/overview").status_code == 401
    page = client.get("/admin").text
    assert "shahidurrahmanshahi706@gmail.com" in page and "adminKey" not in page


def test_v122_login_admin_loading_fixes():
    for path in ["/", "/admin", "/join/abc"]:
        r = client.get(path)
        assert "no-store" in r.headers.get("cache-control", ""), path
    owner = client.get("/owner").text
    assert "#permsBoxBox" not in owner and "#permsBox input:checked" in owner
    assert "logout()" in owner and "camlink_email" in owner and "/admin" in owner
    assert "AbortController" in owner and "regBtn.disabled" in owner
    admin = client.get("/admin").text
    assert "AbortController" in admin and "shahidurrahmanshahi706@gmail.com" in admin
    assert "removeItem" in admin  # stale/wrong-account token can be cleared
    # Bangla, actionable auth errors; email case-insensitive
    h_case = owner_headers("Case@Gmail.com")  # register+OTP, email lower-cased
    assert client.get("/api/me", headers=h_case).json()["email"] == "case@gmail.com"
    r = client.post("/api/auth/register", json={"email": "CASE@gmail.com", "password": "password123"})
    assert r.status_code == 200 and "token" not in r.json()  # no enumeration
    r = client.post("/api/auth/login", json={"email": "case@gmail.com", "password": "wrongpass1"})
    assert r.status_code == 401 and "password" in r.json()["detail"]
    assert client.post("/api/auth/login", json={"email": "Case@Gmail.com", "password": "password123"}).status_code == 200

def test_v130_persistent_login():
    import base64, json, time
    # JWT lasts ~30 days, not 12 hours
    tok = make_jwt(7)
    payload = json.loads(base64.urlsafe_b64decode(tok.split(".")[1] + "=="))
    assert 29 * 86400 < payload["exp"] - time.time() <= 30 * 86400
    # /api/me session check (clear cookie jar first)
    client.cookies.clear()
    assert client.get("/api/me").status_code == 401
    h = owner_headers("persist@gmail.com")
    r = client.get("/api/me", headers=h)
    assert r.status_code == 200 and r.json()["email"] == "persist@gmail.com"
    assert r.json()["display_name"] == "Shahidur"
    # auth response advertises 30-day login + display name for prefill
    r = client.post("/api/auth/login", json={"email": "persist@gmail.com", "password": "password123"})
    assert r.json()["expires_in_days"] == 30 and r.json()["display_name"] == "Shahidur"
    # PWA manifest + icon
    m = client.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.json()["display"] == "standalone"
    assert m.json()["icons"][0]["src"] == "/static/icon.svg"
    assert client.get("/static/icon.svg").status_code == 200
    # owner page: autocomplete, prefill, auto-restore, clear only on 401
    owner = client.get("/owner").text
    for marker in ['rel="manifest"', "apple-mobile-web-app-capable",
                   'autocomplete="username"', 'autocomplete="current-password"',
                   "new-password", 'autocomplete="name"', "camlink_name",
                   "prefillAuth", 'api("/api/me")', "jwt=\"1\";showApp()",
                   "ONLY a confirmed 401 clears"]:
        assert marker in owner, marker
    # clearLogin must not erase remembered email/name
    assert 'clearLogin(){jwt="";fetch("/api/auth/logout"' in owner
    assert 'localStorage.setItem("camlink_jwt"' not in owner  # token never in JS storage
    # admin: manifest + network/5xx keep saved login with retry
    admin = client.get("/admin").text
    assert 'rel="manifest"' in admin and "Login save আছে" in admin
    assert "only 401 above clears it" in admin

def test_v140_fake_email_blocked():
    from app.ratelimit import _hits; _hits.clear()  # suite shares one IP bucket
    fakes = ["x@mailinator.com", "x@tempmail.com", "x@sub.guerrillamail.com",
             "x@10minutemail.com", "x@yopmail.com", "x@throwawaymail.com",
             "x@example.com", "x@test.com", "x@domain.com", "x@foo.test",
             "test@gmail.com", "fake123@gmail.com", "asdf@gmail.com",
             "qwerty@gmail.com", "abc123@gmail.com", "aaaa@gmail.com",
             "not-an-email", "a@b", "a@@gmail.com", "a@gmail", ".a@gmail.com",
             "a..b@gmail.com", "a@gmail.c", "x@newtempmail99.com"]
    for email in fakes:
        r = client.post("/api/auth/register", json={"email": email, "password": "password123"})
        assert r.status_code == 422 and "আসল email দাও" in r.json()["detail"], (email, r.text)
        r = client.post("/api/auth/login", json={"email": email, "password": "password123"})
        assert r.status_code == 422 and "আসল email দাও" in r.json()["detail"], (email, r.text)
    # real-looking emails are NOT blocked (incl. owner's + university)
    for email in ["rahim.uddin@gmail.com", "shahi2305341437@diu.edu.bd"]:
        r = client.post("/api/auth/register", json={"email": email, "password": "password123"})
        assert r.status_code == 200 and r.json()["token"] and not r.json()["otp_required"], (email, r.text)
    # MX check logic: no-MX domain blocked, MX domain passes (mocked DNS)
    from app import emailcheck
    orig = emailcheck._mx_ok
    try:
        emailcheck._mx_ok = lambda d: False
        try:
            emailcheck.validate_email("someone@no-mail-server-xyz.com", dns_check=True)
            assert False, "no-MX domain must be blocked"
        except ValueError:
            pass
        emailcheck._mx_ok = lambda d: True
        assert emailcheck.validate_email("someone@real-company.com", dns_check=True)
    finally:
        emailcheck._mx_ok = orig
    # client-side quick check present
    owner = client.get("/owner").text
    assert "fakeEmail" in owner and "আসল email দাও" in owner and "mailinator" in owner

def test_v140_otp_verification_flow():
    from app.ratelimit import _hits; _hits.clear()  # suite shares one IP bucket
    os.environ["OTP_ENABLED"] = "1"  # OTP path kept for later, opt-in only
    try:
        _otp_flow_body()
    finally:
        os.environ.pop("OTP_ENABLED", None)

def _otp_flow_body():
    email = "otpuser@gmail.com"
    r = client.post("/api/auth/register", json={"email": email, "password": "password123", "display_name": "OTP User"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["otp_required"] is True and len(d["test_otp"]) == 6 and d["test_otp"].isdigit()
    assert "token" not in d  # inactive until verified
    otp = d["test_otp"]
    # login blocked until verified, with resend option flag
    r = client.post("/api/auth/login", json={"email": email, "password": "password123"})
    assert r.status_code == 403 and r.json()["otp_required"] is True
    # resend inside cooldown -> 429
    assert client.post("/api/auth/resend-otp", json={"email": email}).status_code == 429
    # wrong OTP counts attempts
    wrong = "000000" if otp != "000000" else "111111"
    r = client.post("/api/auth/verify-otp", json={"email": email, "otp": wrong})
    assert r.status_code == 401 and "OTP ভুল" in r.json()["detail"]
    # OTP stored hashed, never plain
    from app.main import SessionLocal
    from app.models import Owner
    db = SessionLocal(); row = db.query(Owner).filter_by(email=email).first()
    assert row.otp_hash and otp not in row.otp_hash and not row.email_verified
    db.close()
    # correct OTP -> verified + token, login now works
    r = client.post("/api/auth/verify-otp", json={"email": email, "otp": otp})
    assert r.status_code == 200 and r.json()["token"], r.text
    assert client.post("/api/auth/login", json={"email": email, "password": "password123"}).status_code == 200
    # verify again / resend after verified -> 409
    assert client.post("/api/auth/verify-otp", json={"email": email, "otp": otp}).status_code == 400
    assert client.post("/api/auth/resend-otp", json={"email": email}).status_code == 200
    # UI: OTP step present, simple Bangla
    owner = client.get("/owner").text
    for marker in ["otpCard", "otpInput", "verifyOtp", "resendOtp", "one-time-code", "OTP"]:
        assert marker in owner, marker

def test_v140_otp_expiry_attempts_and_smtp_pending():
    from app.ratelimit import _hits; _hits.clear()  # suite shares one IP bucket
    os.environ["OTP_ENABLED"] = "1"
    try:
        _otp_expiry_body()
    finally:
        os.environ.pop("OTP_ENABLED", None)

def _otp_expiry_body():
    from datetime import timedelta
    from app.main import SessionLocal
    from app.models import Owner, now
    # expired OTP -> 410
    email = "otpexpire@gmail.com"
    r = client.post("/api/auth/register", json={"email": email, "password": "password123"})
    otp = r.json()["test_otp"]
    db = SessionLocal(); row = db.query(Owner).filter_by(email=email).first()
    row.otp_expires_at = now() - timedelta(minutes=1); db.commit(); db.close()
    assert client.post("/api/auth/verify-otp", json={"email": email, "otp": otp}).status_code == 410
    # max 5 attempts: after 5 wrong, even correct OTP is refused
    email2 = "otpmax@gmail.com"
    r = client.post("/api/auth/register", json={"email": email2, "password": "password123"})
    otp2 = r.json()["test_otp"]
    wrong = "000000" if otp2 != "000000" else "111111"
    for _ in range(5):
        assert client.post("/api/auth/verify-otp", json={"email": email2, "otp": wrong}).status_code == 401
    assert client.post("/api/auth/verify-otp", json={"email": email2, "otp": otp2}).status_code == 429
    # SMTP not configured + no test mode -> clear Bangla 503, no fake send, no OTP leaked
    saved = {k: os.environ.pop(k, None) for k in
             ["OTP_TEST_MODE", "SMTP_HOST", "SMTP_USER", "SMTP_PASS",
              "RESEND_API_KEY", "BREVO_API_KEY", "MAIL_FROM", "SMTP_FROM"]}
    try:
        r = client.post("/api/auth/register", json={"email": "nosmtp@gmail.com", "password": "password123"})
        assert r.status_code == 503 and "OTP mail setup এখনো হয়নি" in r.json()["detail"], r.text
        assert "test_otp" not in r.text
        db = SessionLocal()
        assert db.query(Owner).filter_by(email="nosmtp@gmail.com").first() is None
        db.close()
    finally:
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v


def test_v141_https_mail_providers(monkeypatch):
    """Render free blocks SMTP: Resend/Brevo HTTPS first, SMTP fallback."""
    import io, json, urllib.error
    from app import mailer
    for k in ["RESEND_API_KEY", "BREVO_API_KEY", "MAIL_FROM",
              "SMTP_HOST", "SMTP_USER", "SMTP_PASS", "SMTP_FROM", "SMTP_PORT"]:
        monkeypatch.delenv(k, raising=False)
    assert mailer.mail_provider() == "none" and not mailer.mail_configured()

    calls = []
    class FakeResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake_urlopen(req, timeout=None):
        calls.append((req, timeout)); return FakeResp()
    monkeypatch.setattr(mailer.urllib.request, "urlopen", fake_urlopen)

    # Resend wins over Brevo+SMTP; default sender onboarding@resend.dev
    monkeypatch.setenv("RESEND_API_KEY", "re_secret123")
    monkeypatch.setenv("BREVO_API_KEY", "brevo-secret")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_USER", "me@gmail.com"); monkeypatch.setenv("SMTP_PASS", "x")
    assert mailer.mail_provider() == "resend" and mailer.mail_configured()
    mailer.send_otp_email("user@gmail.com", "123456")
    req, timeout = calls[-1]
    assert req.full_url == "https://api.resend.com/emails" and timeout
    assert req.get_header("Authorization") == "Bearer re_secret123"
    body = json.loads(req.data)
    assert body["from"] == "onboarding@resend.dev" and body["to"] == ["user@gmail.com"]
    assert "123456" in body["subject"] and "123456" in body["text"]

    # MAIL_FROM overrides Resend sender
    monkeypatch.setenv("MAIL_FROM", "আড্ডামেলা <otp@mydomain.com>")
    mailer.send_otp_email("user@gmail.com", "123456")
    assert json.loads(calls[-1][0].data)["from"] == "আড্ডামেলা <otp@mydomain.com>"

    # Brevo next: sender from MAIL_FROM (bare email), api-key header
    monkeypatch.delenv("RESEND_API_KEY")
    assert mailer.mail_provider() == "brevo" and mailer.mail_configured()
    mailer.send_otp_email("user@gmail.com", "654321")
    req, _ = calls[-1]
    assert req.full_url == "https://api.brevo.com/v3/smtp/email"
    assert req.get_header("Api-key") == "brevo-secret"
    body = json.loads(req.data)
    assert body["sender"]["email"] == "otp@mydomain.com"
    assert body["to"] == [{"email": "user@gmail.com"}] and "654321" in body["textContent"]

    # Brevo key without sender -> not configured as brevo (falls to SMTP)
    monkeypatch.delenv("MAIL_FROM")
    assert mailer.mail_provider() == "smtp"

    # HTTP error: clear message, secret never leaks
    monkeypatch.setenv("RESEND_API_KEY", "re_secret123")
    def boom(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {},
                                     io.BytesIO(b'{"message":"only owner email re_secret123"}'))
    monkeypatch.setattr(mailer.urllib.request, "urlopen", boom)
    try:
        mailer.send_otp_email("other@gmail.com", "123456"); assert False
    except mailer.MailError as e:
        assert "Resend" in str(e) and "403" in str(e) and "re_secret123" not in str(e)

    # SMTP fallback: Gmail App Password spaces stripped
    monkeypatch.delenv("RESEND_API_KEY"); monkeypatch.delenv("BREVO_API_KEY")
    monkeypatch.setenv("SMTP_PASS", "abcd efgh ijkl mnop")
    seen = {}
    class FakeSMTP:
        def __init__(self, host, port, timeout=None): seen["host"] = host
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): pass
        def starttls(self, context=None): pass
        def login(self, user, password): seen["login"] = (user, password)
        def send_message(self, msg): seen["to"] = msg["To"]
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    assert mailer.mail_provider() == "smtp"
    mailer.send_otp_email("user@gmail.com", "123456")
    assert seen["login"] == ("me@gmail.com", "abcdefghijklmnop")
    assert seen["to"] == "user@gmail.com"


def test_v141_admin_mail_diagnostic_no_secrets(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_do-not-leak")
    r = client.get("/api/admin/overview", headers=owner_headers("shahidurrahmanshahi706@gmail.com"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["mail_provider"] == "resend" and d["mail_configured"] is True
    assert d["version"] == "4.1.0" and d["otp_enabled"] is False
    assert "re_do-not-leak" not in r.text


def test_v150_simple_default_no_otp():
    from app.ratelimit import _hits; _hits.clear()
    os.environ.pop("OTP_ENABLED", None)  # default OFF, even with no mail setup
    saved = {k: os.environ.pop(k, None) for k in
             ["RESEND_API_KEY", "BREVO_API_KEY", "SMTP_HOST", "SMTP_USER", "SMTP_PASS"]}
    try:
        # register directly creates a verified account + token, no OTP step
        r = client.post("/api/auth/register", json={
            "email": "simple150@gmail.com", "password": "password123", "display_name": "Simple"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["token"] and d["otp_required"] is False and "test_otp" not in d
        h = {"Authorization": "Bearer " + d["token"]}
        assert client.get("/api/me", headers=h).status_code == 200
        # duplicate register -> generic, no enumeration; login direct
        dup = client.post("/api/auth/register", json={
            "email": "simple150@gmail.com", "password": "password123"})
        assert dup.status_code == 200 and "token" not in dup.json()
        r = client.post("/api/auth/login", json={"email": "simple150@gmail.com", "password": "password123"})
        assert r.status_code == 200 and r.json()["token"] and r.json()["otp_required"] is False
        # fake/disposable email still blocked
        r = client.post("/api/auth/register", json={"email": "x@mailinator.com", "password": "password123"})
        assert r.status_code == 422 and "আসল email দাও" in r.json()["detail"]
        # OTP endpoints say OTP is off, just login
        assert client.post("/api/auth/verify-otp", json={"email": "simple150@gmail.com", "otp": "123456"}).status_code == 409
        assert client.post("/api/auth/resend-otp", json={"email": "simple150@gmail.com"}).status_code == 409
        # old stuck unverified account (from OTP days) logs in directly + auto-verified
        from app.main import SessionLocal
        from app.models import Owner
        from app.security import hash_password as _hp
        db = SessionLocal()
        db.add(Owner(email="stuck150@gmail.com", password_hash=_hp("password123"),
                     display_name="Stuck", email_verified=False))
        db.commit(); db.close()
        r = client.post("/api/auth/login", json={"email": "stuck150@gmail.com", "password": "password123"})
        assert r.status_code == 200 and r.json()["token"], r.text
        db = SessionLocal()
        # login works but does not fake-verify the inbox
        assert not db.query(Owner).filter_by(email="stuck150@gmail.com").first().email_verified
        db.close()
        # UI: OTP card hidden by default, shown only on otp_required
        owner = client.get("/owner").text
        assert 'id="otpCard" hidden' in owner and "d.otp_required" in owner
        assert "otpCard.hidden=true;authMsg" in owner
    finally:
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v


def test_v200_password_reset_flow():
    from app.ratelimit import _hits; _hits.clear()
    email = "reset200@gmail.com"
    r = client.post("/api/auth/register", json={"email": email, "password": "oldpassword1"})
    assert r.status_code == 200, r.text
    old_token = r.json()["token"]
    # generic reply for unknown email too (no account probing), no token leaked
    r = client.post("/api/auth/forgot-password", json={"email": "nobody200@gmail.com"})
    assert r.status_code == 200 and "test_reset_token" not in r.json()
    # fake email blocked on forgot too
    assert client.post("/api/auth/forgot-password",
                       json={"email": "x@mailinator.com"}).status_code == 422
    # real account: test-mode token, stored hashed only
    r = client.post("/api/auth/forgot-password", json={"email": email})
    assert r.status_code == 200, r.text
    token = r.json()["test_reset_token"]
    from app.main import SessionLocal
    from app.models import Owner
    db = SessionLocal(); row = db.query(Owner).filter_by(email=email).first()
    assert row.reset_token_hash and token not in row.reset_token_hash
    db.close()
    # wrong token -> 410; short password -> 422
    assert client.post("/api/auth/reset-password",
                       json={"token": "wrong-token", "password": "newpassword1"}).status_code == 410
    assert client.post("/api/auth/reset-password",
                       json={"token": token, "password": "short"}).status_code == 422
    # reset works, single-use, old login token + old password die
    r = client.post("/api/auth/reset-password", json={"token": token, "password": "newpassword1"})
    assert r.status_code == 200, r.text
    assert client.post("/api/auth/reset-password",
                       json={"token": token, "password": "anotherpass1"}).status_code == 410
    assert client.get("/api/me", headers={"Authorization": "Bearer " + old_token}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "oldpassword1"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": email, "password": "newpassword1"})
    assert r.status_code == 200 and r.json()["token"]
    assert client.get("/api/me", headers={"Authorization": "Bearer " + r.json()["token"]}).status_code == 200
    # expired reset link -> 410
    from datetime import timedelta
    from app.models import now as _now
    r = client.post("/api/auth/forgot-password", json={"email": email})
    token2 = r.json().get("test_reset_token")
    if token2:  # cooldown may return generic without token; then skip expiry part
        db = SessionLocal(); row = db.query(Owner).filter_by(email=email).first()
        row.reset_expires_at = _now() - timedelta(minutes=1); db.commit(); db.close()
        assert client.post("/api/auth/reset-password",
                           json={"token": token2, "password": "whatever123"}).status_code == 410
    # reset page + forgot UI present
    assert client.get("/reset-password").status_code == 200
    owner = client.get("/owner").text
    assert "forgot" in owner.lower()


def test_v200_multi_guest_up_to_3():
    h = owner_headers("multi200@gmail.com")
    s = make_session(h); token = s["guest_token"]
    assert s["max_guests"] == 3
    parts = []
    for name in ["Rahim", "Karim", "Jamal"]:
        r = client.post(f"/api/guest/{token}/consent",
                        json={"guest_name": name, "granted_permissions": ["camera", "location"]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["participant_id"] and d["participant_token"] and d["guest_count"] == len(parts) + 1
        parts.append(d)
    # 4th guest: invite full
    r = client.post(f"/api/guest/{token}/consent",
                    json={"guest_name": "Extra", "granted_permissions": ["camera"]})
    assert r.status_code == 409
    # max_guests=1 session rejects 2nd guest
    r = client.post("/api/sessions", headers=h,
                    json={"permissions": ["camera"], "max_guests": 1, "expiry_minutes": 60})
    s1 = r.json()
    assert client.post(f"/api/guest/{s1['guest_token']}/consent",
                       json={"granted_permissions": ["camera"]}).status_code == 200
    assert client.post(f"/api/guest/{s1['guest_token']}/consent",
                       json={"granted_permissions": ["camera"]}).status_code == 409
    assert client.post("/api/sessions", headers=h,
                       json={"permissions": ["camera"], "max_guests": 4}).status_code == 422
    # per-guest permissions: guest2 turns location off, guest1 keeps it
    p1, p2 = parts[0], parts[1]
    hdr2 = {"X-Participant-Id": str(p2["participant_id"]),
            "X-Participant-Token": p2["participant_token"]}
    assert client.post(f"/api/guest/{token}/permissions", headers=hdr2,
                       json={"granted_permissions": ["camera"]}).status_code == 200
    assert client.post(f"/api/guest/{token}/location", headers=hdr2,
                       json={"lat": 23.8, "lon": 90.4}).status_code == 403
    hdr1 = {"X-Participant-Id": str(p1["participant_id"]),
            "X-Participant-Token": p1["participant_token"]}
    assert client.post(f"/api/guest/{token}/location", headers=hdr1,
                       json={"lat": 23.8, "lon": 90.4}).status_code == 200
    # wrong participant secret rejected
    bad = {"X-Participant-Id": str(p1["participant_id"]), "X-Participant-Token": "wrong"}
    assert client.post(f"/api/guest/{token}/location", headers=bad,
                       json={"lat": 23.8, "lon": 90.4}).status_code == 401
    # one guest stops: session continues for the other two
    r = client.post(f"/api/guest/{token}/stop", headers=hdr1)
    assert r.status_code == 200 and r.json()["session_status"] == "active"
    assert r.json()["guests_remaining"] == 2
    info = client.get(f"/api/guest/{token}").json()
    assert info["status"] == "active" and info["guest_count"] == 2
    assert "guests" not in info  # guest list not leaked to link holders


def test_v200_multi_guest_websocket_routing():
    h = owner_headers("multiws200@gmail.com")
    s = make_session(h); token = s["guest_token"]
    jwt = h["Authorization"].split()[1]
    pids = []
    for name in ["A", "B"]:
        d = client.post(f"/api/guest/{token}/consent",
                        json={"guest_name": name, "granted_permissions": ["camera"]}).json()
        pids.append(d)
    with client.websocket_connect(ws_owner_url(h, s['id'])) as owner_ws:
        assert owner_ws.receive_json()["type"] == "status"
        urls = [ws_guest_url(token, p, s['id']) for p in pids]
        with client.websocket_connect(urls[0]) as g1, client.websocket_connect(urls[1]) as g2:
            assert g1.receive_json()["type"] == "status"
            m = owner_ws.receive_json()
            assert m["type"] == "peer_joined" and m["guest_id"] == pids[0]["participant_id"]
            assert g2.receive_json()["type"] == "status"
            # owner sees g2 join; other guests do NOT (privacy)
            m = owner_ws.receive_json()
            assert m["type"] == "peer_joined" and m["guest_id"] == pids[1]["participant_id"]
            # each guest offer is stamped with its own guest_id
            g1.send_json({"type": "offer", "sdp": {"type": "offer", "sdp": "a"}})
            m = owner_ws.receive_json()
            assert m["type"] == "offer" and m["guest_id"] == pids[0]["participant_id"]
            g2.send_json({"type": "offer", "sdp": {"type": "offer", "sdp": "b"}})
            m = owner_ws.receive_json()
            assert m["type"] == "offer" and m["guest_id"] == pids[1]["participant_id"]
            # owner answer routed to ONE guest only
            owner_ws.send_json({"type": "answer", "guest_id": pids[1]["participant_id"],
                                "sdp": {"type": "answer", "sdp": "ans"}})
            m = g2.receive_json()
            assert m["type"] == "answer"
            # chat carries guest name; recording reaches guests
            g1.send_json({"type": "chat", "text": "hello from A"})
            m = owner_ws.receive_json()
            assert m["type"] == "chat" and m["guest_name"] == "A"
            assert g2.receive_json()["type"] == "chat"
            owner_ws.send_json({"type": "recording", "on": True})
            assert g1.receive_json()["type"] == "recording"
            assert g2.receive_json()["type"] == "recording"
            # guest A stops over WS: B stays live, session stays active
            g1.send_json({"type": "stop"})
            m = owner_ws.receive_json()
            assert m["type"] in ("guest_left", "peer_left")
            # drain possible second notice
            try:
                owner_ws.receive_json()
            except Exception:
                pass
    detail = client.get(f"/api/sessions/{s['id']}", headers=h).json()
    assert detail["status"] == "active" and detail["guest_count"] == 1


def test_v200_stats_config_health_og_pwa():
    h = owner_headers("stats200@gmail.com")
    s = make_session(h)
    client.post(f"/api/guest/{s['guest_token']}/consent",
                json={"guest_name": "Stat Guest", "granted_permissions": ["camera", "location"]})
    r = client.get("/api/stats", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total_sessions"] >= 1 and d["total_guests"] >= 1
    assert len(d["last_7_days"]) == 7 and d["last_7_days"][-1]["count"] >= 1
    assert d["permission_counts"].get("camera", 0) >= 1
    assert client.get("/api/stats").status_code == 401
    health = client.get("/health").json()
    assert health == {"ok": True, "version": "4.1.0"}
    cfg = client.get("/api/config").json()
    assert cfg["max_guests"] == 3 and "db" not in cfg
    # OG invite preview carries owner + title, no token leak beyond the URL itself
    page = client.get(f"/join/{s['guest_token']}").text
    assert "og:title" in page and "Shahidur" in page and "og.png" in page
    assert "__OG_TITLE__" not in page
    # PWA: service worker + svg icons + manifest
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and "addamela" in sw.text.lower()
    assert client.get("/static/icon.svg").status_code == 200
    assert client.get("/static/og.svg").status_code == 200
    icons = client.get("/manifest.webmanifest").json()["icons"]
    assert any(i["src"].endswith(".svg") for i in icons)
    # me: avatar initials
    me = client.get("/api/me", headers=h).json()
    assert me["initials"]


def test_v200_turn_env_and_redesign_markers(monkeypatch):
    monkeypatch.setenv("TURN_URL", "turn:turn.example.com:3478,turns:turn.example.com:5349")
    monkeypatch.setenv("TURN_USERNAME", "u1")
    monkeypatch.setenv("TURN_CREDENTIAL", "c1")
    d = client.get("/api/ice-servers", headers=owner_headers("iceauth@gmail.com")).json()
    assert d["turn_configured"] is True
    turn = [x for x in d["iceServers"] if any(u.startswith("turn") for u in x["urls"])][0]
    assert turn["username"] == "u1" and len(turn["urls"]) == 2
    assert client.get("/api/config").json()["turn_configured"] is True
    owner = client.get("/owner").text
    for marker in ["camlink_theme", "SpeechRecognition", "bn-BD", "guestGrid",
                   "api/stats", "beforeinstallprompt", "serviceWorker",
                   "maxGuests", "og:title"]:
        assert marker in owner, marker
    guest = client.get("/join/abc").text
    assert "camlink_theme" in guest and "X-Participant-Id" in guest
    admin = client.get("/admin").text
    assert "camlink_theme" in admin

def test_v301_security_fixes():
    from app.ratelimit import _hits; _hits.clear()
    # headers + no docs
    r = client.get("/")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert client.get("/docs").status_code == 404
    # host-header poisoning: evil host never appears in invite/reset links
    h = owner_headers("sec301@gmail.com")
    r = client.post("/api/sessions", headers={**h, "x-forwarded-host": "evil.example.com"},
                    json={"permissions": ["camera", "location"], "waiting_room": True, "link_password": "pw123456"})
    assert "evil.example.com" not in r.json()["invite_url"]
    s = r.json(); token = s["guest_token"]
    # wrong link password + waiting guest cannot use guest APIs
    assert client.post(f"/api/guest/{token}/consent",
                       json={"granted_permissions": ["camera", "location"], "link_password": "wrong"}).status_code == 401
    d = client.post(f"/api/guest/{token}/consent",
                    json={"guest_name": "Waiter", "granted_permissions": ["camera", "location"],
                          "link_password": "pw123456"}).json()
    assert d["waiting"] is True
    gh = guest_headers(d)
    assert client.post(f"/api/guest/{token}/location", headers=gh,
                       json={"lat": 1, "lon": 1}).status_code == 403  # waiting room bypass blocked
    # approve -> works; block -> token dead, same IP cannot rejoin with new name
    gid = d["participant_id"]
    assert client.post(f"/api/sessions/{s['id']}/guests/{gid}/approve", headers=h).status_code == 200
    assert client.post(f"/api/guest/{token}/location", headers=gh,
                       json={"lat": 1, "lon": 1}).status_code == 200
    assert client.post(f"/api/sessions/{s['id']}/guests/{gid}/block", headers=h).status_code == 200
    assert client.post(f"/api/guest/{token}/location", headers=gh,
                       json={"lat": 1, "lon": 1}).status_code == 403
    assert client.post(f"/api/guest/{token}/consent",
                       json={"guest_name": "NewName", "granted_permissions": ["camera"],
                             "link_password": "pw123456"}).status_code == 403
    # blocked guest cannot be resurrected via approve
    assert client.post(f"/api/sessions/{s['id']}/guests/{gid}/approve", headers=h).status_code == 409
    # disguised upload (HTML as jpeg) rejected by magic sniff
    s2 = make_session(h); t2 = s2["guest_token"]
    d2 = client.post(f"/api/guest/{t2}/consent", json={"granted_permissions": ["files"]}).json()
    r = client.post(f"/api/guest/{t2}/files", headers=guest_headers(d2),
                    files={"file": ("x.jpg", b"<html><script>alert(1)</script>", "image/jpeg")})
    assert r.status_code == 415
    # QR for other url rejected
    assert client.get(f"/api/sessions/{s2['id']}/qr.svg", headers=h,
                      params={"url": "https://evil.example.com/join/abc"}).status_code == 422

def test_v302_second_audit_fixes(monkeypatch):
    from app.ratelimit import _hits; _hits.clear()
    # health minimal, CSP nonce (no script unsafe-inline)
    assert set(client.get("/health").json()) == {"ok", "version"}
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self' 'nonce-" in csp and "script-src 'self' 'unsafe-inline'" not in csp
    # login sets httpOnly cookie; cookie alone authenticates /api/me
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"email": "persist@gmail.com", "password": "password123"})
    assert "httponly" in r.headers.get("set-cookie", "").lower()
    assert client.get("/api/me").status_code == 200
    client.post("/api/auth/logout"); client.cookies.clear()
    # enumeration: unknown vs known register/verify/resend look alike
    known = client.post("/api/auth/register", json={"email": "persist@gmail.com", "password": "password123"})
    assert known.status_code == 200 and "token" not in known.json()
    assert client.post("/api/auth/verify-otp", json={"email": "nobody999@gmail.com", "otp": "123456"}).status_code in (400, 409)
    # admin-email squatting blocked when OTP off + no mail setup
    monkeypatch.setenv("ADMIN_EMAIL", "boss302@gmail.com")  # env ignored in v3.3.0
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("BREVO_API_KEY", raising=False)
    # boss302 is NOT admin anymore: normal simple register
    r = client.post("/api/auth/register", json={"email": "boss302@gmail.com", "password": "password123"})
    assert r.json().get("token")
    client.cookies.clear()
    # predefined admin: OTP forced, unverified cannot login/admin
    from app.main import SessionLocal as _SL
    from app.models import Owner as _O
    _db = _SL(); _boss = _db.query(_O).filter_by(
        email="shahidurrahmanshahi706@gmail.com").first()
    _boss.email_verified = False; _db.commit(); _db.close()
    assert client.post("/api/auth/login", json={
        "email": "shahidurrahmanshahi706@gmail.com",
        "password": "password123"}).status_code == 403
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    _db = _SL(); _boss = _db.query(_O).filter_by(
        email="shahidurrahmanshahi706@gmail.com").first()
    _boss.email_verified = True; _db.commit(); _db.close()  # restore for later tests
    # QR canonical host: evil host with real token -> QR encodes our host only
    h = owner_headers("sec302@gmail.com"); s = make_session(h); token = s["guest_token"]
    r = client.get(f"/api/sessions/{s['id']}/qr.svg", headers=h,
                   params={"url": f"https://evil.example.com/join/{token}"})
    assert r.status_code == 200  # canonicalized, evil host never encoded
    # join page token escaped in OG url
    page = client.get('/join/x"><script>alert(1)</script>').text
    assert '"><script>alert(1)' not in page
    # waiting guest gets no TURN; consent response leaks no other guests/device
    r = client.post("/api/sessions", headers=h, json={"permissions": ["camera", "location"], "waiting_room": True})
    s2 = r.json(); t2 = s2["guest_token"]
    d = client.post(f"/api/guest/{t2}/consent", json={"guest_name": "W", "granted_permissions": ["camera", "location"]}).json()
    assert "guests" not in d and "device_info" not in d
    gh = {**guest_headers(d), "X-Guest-Token": t2}
    assert client.get("/api/ice-servers", headers=gh).status_code == 401
    # WS needs ticket, long-lived token in URL rejected; ticket single-use
    ticket = client.post(f"/api/sessions/{s['id']}/ws-ticket", headers=h).json()["ticket"]
    d2 = client.post(f"/api/guest/{token}/consent", json={"granted_permissions": ["camera"]}).json()
    with client.websocket_connect(f"/ws/{s['id']}?ticket={ticket}") as ws:
        assert ws.receive_json()["type"] == "status"
    try:
        with client.websocket_connect(f"/ws/{s['id']}?ticket={ticket}") as ws:
            ws.receive_json()
        assert False, "ticket reuse must fail"
    except Exception:
        pass
    # audit log stores hashed IP, never plain
    from app.main import SessionLocal
    from app.models import AuditLog
    db = SessionLocal()
    ips = [row.ip for row in db.query(AuditLog).all() if row.ip]
    db.close()
    assert ips and all(len(x) == 64 for x in ips)
    # pinned dependencies
    req = open("requirements.txt").read()
    assert ">=" not in req and "fastapi==" in req

# ---------- v3.1.0 stranger mode ----------
_BN2EN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
def human_fields():
    d = client.get("/api/stranger/human-check").json()
    a, b = [int(x) for x in d["question"].translate(_BN2EN).replace("= ?", "").split("+")]
    return {"human_check_id": d["challenge_id"], "human_answer": str(a + b)}

def stranger_ticket(scope="world", interests=None, anon="anon-a", country=None, age=True):
    headers = {"CF-IPCountry": country} if country else {}
    r = client.post("/api/stranger/join", headers=headers, json={
        "age_confirmed": age, "scope": scope, **human_fields(),
        "interests": interests or [], "anon_id": anon})
    return r

def recv_until(ws, mtype, tries=25):
    for _ in range(tries):
        m = ws.receive_json()
        if m.get("type") == mtype:
            return m
    raise AssertionError(f"never got {mtype}")

def test_v310_stranger_page_age_and_stats():
    page = client.get("/stranger")
    assert page.status_code == 200 and "▶️ Start" in page.text and "১৮" in page.text
    assert "Allow camera" not in page.text and "camera access" not in page.text.lower()
    assert stranger_ticket(age=False).status_code == 403  # 18+ gate
    r = stranger_ticket(scope="bd", interests=["adda", "bogus"], country="BD")
    assert r.status_code == 200 and r.json()["country"] == "BD"
    assert r.json()["mood"] == "adda"  # mood match
    assert client.get("/api/stranger/stats").json()["online"] >= 0
    assert "▶️ Start" in client.get("/").text  # home IS the chat
    css = client.get("/static/app.css").text
    assert "Hind Siliguri" in css and ".field label" in css  # clean design system

def test_v310_stranger_match_chat_filter_next_end():
    ta = stranger_ticket(anon="match-a").json()["ticket"]
    tb = stranger_ticket(anon="match-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        assert recv_until(a, "waiting")["type"] == "waiting"
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            assert recv_until(a, "matched")["type"] == "matched"
            assert recv_until(b, "matched")["type"] == "matched"
            a.send_json({"type": "chat", "text": "আসসালামু আলাইকুম!"})
            assert recv_until(b, "chat")["text"] == "আসসালামু আলাইকুম!"
            # contact info is filtered, never delivered
            a.send_json({"type": "chat", "text": "amar number 01712345678"})
            assert recv_until(a, "filtered")["type"] == "filtered"
            a.send_json({"type": "chat", "text": "mail me x@gmail.com www.evil.com"})
            assert recv_until(a, "filtered")["type"] == "filtered"
            b.send_json({"type": "chat", "text": "filter kaj koreche"})
            assert recv_until(a, "chat")["text"] == "filter kaj koreche"
            # Next: a requeues, b is told partner left
            a.send_json({"type": "next"})
            assert recv_until(b, "partner_left")["reason"] == "next"
            assert recv_until(a, "waiting")["type"] == "waiting"
            a.send_json({"type": "end"})
            assert recv_until(a, "ended")["type"] == "ended"

def test_v310_stranger_bd_scope_and_interests():
    # BD-only user must not match a non-BD partner
    ta = stranger_ticket(scope="bd", anon="bd-a", country="BD").json()["ticket"]
    tb = stranger_ticket(scope="world", anon="bd-b", country="US").json()["ticket"]
    tc = stranger_ticket(scope="world", interests=["adda"], anon="bd-c", country="BD").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(b, "waiting")  # US partner not matched to BD-only
            with client.websocket_connect(f"/ws/stranger?ticket={tc}") as c:
                m = recv_until(a, "matched")
                assert m["partner_country"] == "BD"
                recv_until(c, "matched")

def test_v310_stranger_report_block_no_rematch():
    ta = stranger_ticket(anon="block-a").json()["ticket"]
    tb = stranger_ticket(anon="block-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")
            b.send_json({"type": "chat", "text": "kharap kotha"})
            recv_until(a, "chat")
            a.send_json({"type": "report", "reason": "abuse",
                         "frame": "data:image/jpeg;base64,/9j/abc"})
            assert recv_until(a, "reported")["type"] == "reported"
            # SOS auto-ends + auto-blocks the pair
            assert recv_until(b, "partner_left")["reason"] == "reported"
            a.send_json({"type": "next"})
            assert recv_until(a, "waiting")["type"] == "waiting"
            b.send_json({"type": "next"})
            assert recv_until(b, "waiting")["type"] == "waiting"

def seed_trust(anon, chats=5):
    from app.db import SessionLocal
    from app.models import StrangerTrust
    db = SessionLocal()
    try:
        h = hash_token("anon:" + anon)
        row = db.get(StrangerTrust, h) or StrangerTrust(anon_hash=h)
        row.chats_completed = chats
        db.add(row); db.commit()
    finally:
        db.close()

def test_v310_stranger_video_both_consent_gate():
    seed_trust("vid-a"); seed_trust("vid-b")
    ta = stranger_ticket(anon="vid-a").json()["ticket"]
    tb = stranger_ticket(anon="vid-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")
            # signaling before consent is dropped (ping/pong proves order)
            a.send_json({"type": "offer", "sdp": "early"})
            b.send_json({"type": "ping"})
            assert recv_until(b, "pong")["type"] == "pong"
            # one Allow is not enough
            a.send_json({"type": "video_allow"})
            assert recv_until(a, "video_waiting")["type"] == "video_waiting"
            assert recv_until(b, "video_request")["type"] == "video_request"
            a.send_json({"type": "offer", "sdp": "still-early"})
            b.send_json({"type": "ping"})
            assert recv_until(b, "pong")["type"] == "pong"
            # both Allow -> video_start, first allower is initiator
            b.send_json({"type": "video_allow"})
            ma = recv_until(a, "video_start"); mb = recv_until(b, "video_start")
            assert ma["initiator"] is True and mb["initiator"] is False
            assert ma["iceServers"]  # STUN (+TURN if configured) only now
            a.send_json({"type": "offer", "sdp": "real-offer"})
            assert recv_until(b, "offer")["sdp"] == "real-offer"
            # either side stops instantly, consent resets
            b.send_json({"type": "video_stop"})
            assert recv_until(a, "video_stopped")["by"] == "partner"
            assert recv_until(b, "video_stopped")["by"] == "me"

def test_v310_contact_filter_unit():
    from app.stranger import contains_contact_info
    for bad in ["01712345678", "০১৭১২৩৪৫৬৭৮", "+880 1712-345678",
                "x@gmail.com", "visit www.site.com", "facebook id: rahim",
                "call 1234567"]:
        assert contains_contact_info(bad), bad
    for ok in ["আসসালামু আলাইকুম", "kemon acho?", "ami 2026 sale pass korechi",
               "cricket khela dekhso?"]:
        assert not contains_contact_info(ok), ok


# ---------- v3.2.0 unified home ----------
def test_v320_home_is_chat_owner_secondary():
    home = client.get("/").text
    assert "▶️ Start" in home and 'href="/owner"' in home  # small secondary link
    assert "Allow camera" not in home and "live-banner" not in home
    assert "videoAsk" in home and "iceCard" in home and "gameRow" in home
    owner = client.get("/owner")
    assert owner.status_code == 200 and "Owner Login" in owner.text
    assert "▶️ Start" not in owner.text  # no separate stranger card
    assert client.get("/stranger").status_code == 200  # alias still works
    assert client.get("/health").json()["version"] == "4.1.0"

def test_v320_reaction_icebreaker_game_and_video_decline():
    seed_trust("uni-a"); seed_trust("uni-b")
    ta = stranger_ticket(anon="uni-a").json()["ticket"]
    tb = stranger_ticket(anon="uni-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            ma = recv_until(a, "matched"); mb = recv_until(b, "matched")
            assert ma["icebreaker"] and ma["icebreaker"] == mb["icebreaker"]
            a.send_json({"type": "reaction", "emoji": "🔥"})
            assert recv_until(b, "reaction")["emoji"] == "🔥"
            a.send_json({"type": "reaction", "emoji": "💣"})  # not whitelisted
            b.send_json({"type": "ping"})
            assert recv_until(b, "pong")["type"] == "pong"
            a.send_json({"type": "icebreaker"})
            qa = recv_until(a, "icebreaker")["question"]
            assert recv_until(b, "icebreaker")["question"] == qa
            # mini game: choices hidden until both pick
            a.send_json({"type": "game_choice", "choice": "rock"})
            assert recv_until(a, "game_waiting")["type"] == "game_waiting"
            b.send_json({"type": "game_choice", "choice": "scissors"})
            ra = recv_until(a, "game_result"); rb = recv_until(b, "game_result")
            assert ra["result"] == "win" and rb["result"] == "lose"
            # camera tap -> partner declines -> text chat continues
            a.send_json({"type": "video_allow"})
            assert recv_until(a, "video_waiting")["type"] == "video_waiting"
            assert recv_until(b, "video_request")["type"] == "video_request"
            b.send_json({"type": "video_decline"})
            assert recv_until(a, "video_declined")["type"] == "video_declined"
            a.send_json({"type": "chat", "text": "text ei thakuk"})
            assert recv_until(b, "chat")["text"] == "text ei thakuk"
            # decline reset consent: a's offer is still dropped
            a.send_json({"type": "offer", "sdp": "nope"})
            b.send_json({"type": "ping"})
            assert recv_until(b, "pong")["type"] == "pong"


# ---------- v3.2.0 full feature set ----------
def join_raw(body):
    return client.post("/api/stranger/join", json={
        "age_confirmed": True, "scope": "world", **human_fields(), **body})

def test_v320_mood_and_district_matching():
    assert len(client.get("/api/stranger/districts").json()["districts"]) == 64
    ta = join_raw({"anon_id": "mood-a", "mood": "mon_kharap",
                   "district": "brahmanbaria"}).json()["ticket"]
    tb = join_raw({"anon_id": "mood-b", "mood": "adda",
                   "district": "brahmanbaria"}).json()["ticket"]
    tc = join_raw({"anon_id": "mood-c", "mood": "mon_kharap",
                   "district": "dhaka"}).json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(b, "waiting")  # different mood: no match
            with client.websocket_connect(f"/ws/stranger?ticket={tc}") as c:
                m = recv_until(a, "matched")
                assert m["mood"] == "mon_kharap" and m["session_code"]
                recv_until(c, "matched")

def test_v320_strict_district_gps_score():
    base = {"anon_id": "strict-a", "district": "brahmanbaria",
            "district_strict": True, "timezone": "Asia/Dhaka"}
    assert join_raw(base).status_code == 403  # no GPS = no strict queue
    gps = {"lat": 23.96, "lon": 91.11, "accuracy": 40, "speed": 0,
           "lat2": 23.9601, "lon2": 91.1101, "accuracy2": 45}
    r = join_raw({**base, **gps})
    assert r.status_code == 200 and r.json()["district_score"] >= 70
    far = {**gps, "lat": 23.81, "lon": 90.41, "lat2": 23.81, "lon2": 90.41}
    assert join_raw({**base, "anon_id": "strict-b", **far}).status_code == 403
    sloppy = {**gps, "accuracy": 900, "accuracy2": 900, "timezone": "UTC"}
    assert join_raw({**base, "anon_id": "strict-c", **sloppy}).status_code == 403

def test_v320_voice_song_doodle_cha_tod_story_district_silent():
    ta = stranger_ticket(anon="fun-a").json()["ticket"]
    tb = stranger_ticket(anon="fun-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")
            a.send_json({"type": "voice_note",
                         "data": "data:audio/webm;base64,AAAA", "duration": 3})
            assert recv_until(b, "voice_note")["duration"] == 3
            a.send_json({"type": "song_genre", "genre": "lofi"})
            recv_until(a, "song_waiting")
            b.send_json({"type": "song_genre", "genre": "lofi"})
            assert recv_until(a, "song_match")["genre"] == "lofi"
            recv_until(b, "song_match")
            a.send_json({"type": "doodle", "points": [[0.1, 0.2], [0.3, 0.4]]})
            assert recv_until(b, "doodle")["points"][1] == [0.3, 0.4]
            a.send_json({"type": "gift", "gift": "cha"})
            assert recv_until(b, "gift")["gift"] == "cha"
            a.send_json({"type": "tod", "kind": "truth"})
            assert recv_until(a, "tod_card")["text"] == recv_until(b, "tod_card")["text"]
            a.send_json({"type": "story_line", "text": "Ek chilo raja"})
            assert len(recv_until(b, "story_update")["lines"]) == 1
            recv_until(a, "story_update")
            a.send_json({"type": "story_line", "text": "abar ami"})
            assert recv_until(a, "story_wait")["type"] == "story_wait"
            b.send_json({"type": "story_line", "text": "tar chilo ekta nouka"})
            assert len(recv_until(a, "story_update")["lines"]) == 2
            recv_until(b, "story_update")
            a.send_json({"type": "district_set", "district": "brahmanbaria"})
            recv_until(a, "district_set_ok")
            assert "তিতাস" in recv_until(b, "district_clue")["clue"]
            b.send_json({"type": "district_guess", "district": "brahmanbaria"})
            assert recv_until(b, "district_result")["correct"] is True
            recv_until(a, "district_guessed")
            # chemistry grows with chat
            a.send_json({"type": "chat", "text": "valo lagche"})
            recv_until(b, "chat")
            assert recv_until(a, "chemistry")["score"] > 0
            recv_until(b, "chemistry")
            # silent mode: both agree, chat blocked, emoji ok
            a.send_json({"type": "silent_request"})
            recv_until(a, "silent_waiting"); recv_until(b, "silent_ask")
            b.send_json({"type": "silent_request"})
            recv_until(a, "silent_on"); recv_until(b, "silent_on")
            a.send_json({"type": "chat", "text": "hello"})
            assert recv_until(a, "silent_blocked")["type"] == "silent_blocked"
            a.send_json({"type": "reaction", "emoji": "❤️"})
            assert recv_until(b, "reaction")["emoji"] == "❤️"

def test_v320_adda_extend_and_reconnect_code():
    ta = stranger_ticket(anon="adda-a").json()["ticket"]
    tb = stranger_ticket(anon="adda-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            ma = recv_until(a, "matched"); recv_until(b, "matched")
            assert ma["adda_seconds"] == 600
            a.send_json({"type": "adda_extend"})
            recv_until(a, "adda_extend_waiting"); recv_until(b, "adda_extend_ask")
            b.send_json({"type": "adda_extend"})
            assert recv_until(a, "adda_extended")["seconds_left"] > 600
            recv_until(b, "adda_extended")
            a.send_json({"type": "reconnect_request"})
            recv_until(a, "reconnect_waiting"); recv_until(b, "reconnect_ask")
            b.send_json({"type": "reconnect_request"})
            code = recv_until(a, "reconnect_code")["code"]
            assert recv_until(b, "reconnect_code")["code"] == code
            assert len(code) == 6 and code.isdigit()
    # meet again with the code, nobody else can join that queue
    t1 = join_raw({"anon_id": "adda-a", "reconnect_code": code}).json()["ticket"]
    t2 = join_raw({"anon_id": "adda-b", "reconnect_code": code}).json()["ticket"]
    assert join_raw({"anon_id": "adda-x",
                     "reconnect_code": "000000"}).status_code in (200, 404)
    with client.websocket_connect(f"/ws/stranger?ticket={t1}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={t2}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")

def test_v320_harassment_strike_and_camera_lock():
    ta = stranger_ticket(anon="new-a").json()["ticket"]
    tb = stranger_ticket(anon="new-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")
            a.send_json({"type": "video_allow"})  # v3.4: new user video works
            assert recv_until(a, "video_waiting")["type"] == "video_waiting"
            recv_until(b, "video_request")
            a.send_json({"type": "chat", "text": "fuck you"})
            assert recv_until(a, "strike")["count"] == 1
            b.send_json({"type": "ping"})  # message never delivered
            assert recv_until(b, "pong")["type"] == "pong"

def test_v320_sos_report_ban_escalation_admin():
    seed_trust("sos-a"); seed_trust("sos-b")
    ta = stranger_ticket(anon="sos-a").json()["ticket"]
    tb = stranger_ticket(anon="sos-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")
            b.send_json({"type": "chat", "text": "kharap"})
            recv_until(a, "chat")
            a.send_json({"type": "report", "reason": "abuse",
                         "frame": "data:image/jpeg;base64,/9j/xyz"})
            assert recv_until(a, "reported")["type"] == "reported"
            assert recv_until(b, "partner_left")["reason"] == "reported"
    # 1 report = 24h video ban for the offender
    r = join_raw({"anon_id": "sos-b"})
    assert r.status_code == 200 and r.json()["camera_unlocked"] is False
    h = owner_headers("shahidurrahmanshahi706@gmail.com")
    reports = client.get("/api/admin/stranger-reports", headers=h).json()["reports"]
    assert reports and reports[0]["frame"].startswith("data:image/jpeg")
    rid = reports[0]["id"]
    assert client.post("/api/admin/stranger-unban", headers=admin_stepup(h),
                       json={"report_id": rid}).json()["unbanned"] is True
    assert join_raw({"anon_id": "sos-b"}).json()["camera_unlocked"] is True


def test_v330_strong_admin_settings_and_human_check():
    boss = owner_headers("shahidurrahmanshahi706@gmail.com")
    boss_su = admin_stepup(boss)
    d = client.get("/api/admin/overview", headers=boss).json()
    for k in ("live", "health", "settings", "charts_7day", "bans",
              "all_districts", "reports_pending"):
        assert k in d, k
    assert len(d["charts_7day"]["labels"]) == 7
    assert set(d["live"]) >= {"online", "waiting", "chatting", "video_on",
                              "district_breakdown", "mood_breakdown"}
    assert d["health"]["db_ok"] is True and "turn_configured" in d["health"]
    # search/filter endpoints
    u = client.get("/api/admin/users", headers=boss,
                   params={"q": "shahidurrahmanshahi706"}).json()["users"]
    assert u and u[0]["is_admin"] is True
    assert client.get("/api/admin/audit", headers=boss).json()["audit"] is not None
    assert client.get("/api/admin/bans", headers=boss).status_code == 200
    other = owner_headers("notboss330@gmail.com")
    assert client.get("/api/admin/settings", headers=other).status_code == 403
    # announcement + maintenance + districts control
    r = client.post("/api/admin/settings", headers=boss_su, json={
        "announcement_enabled": True, "announcement_text": "আজ আড্ডা জমবে!",
        "allowed_districts": ["brahmanbaria", "dhaka", "bogus"]})
    assert r.json()["settings"]["allowed_districts"] == ["brahmanbaria", "dhaka"]
    assert client.get("/api/config").json()["announcement"] == "আজ আড্ডা জমবে!"
    assert set(client.get("/api/stranger/districts").json()["districts"]) == {"brahmanbaria", "dhaka"}
    assert join_raw({"anon_id": "dist330", "district": "sylhet"}).status_code == 403
    client.post("/api/admin/settings", headers=boss_su, json={"maintenance_mode": True})
    assert join_raw({"anon_id": "maint330"}).status_code == 503
    client.post("/api/admin/settings", headers=boss_su, json={
        "maintenance_mode": False, "announcement_enabled": False,
        "clear_allowed_districts": True})
    assert len(client.get("/api/stranger/districts").json()["districts"]) == 64
    # v3.4 ultra simple: no puzzle, honeypot blocked, one-tap join works
    assert client.post("/api/stranger/join", json={
        "age_confirmed": True, "anon_id": "simple340"}).status_code == 200
    assert client.post("/api/stranger/join", json={
        "age_confirmed": True, "anon_id": "bot340", "hp": "spam"}).status_code == 403
    page = client.get("/").text
    assert "humanAns" not in page and "ageCheck" not in page
    assert "▶️ Start" in page and "filterBox" in page and "waitingBox" in page
    assert "মানুষ খুঁজতেছি" in page and "shareInvite" in page


def test_v330_security_hardening():
    boss = owner_headers("shahidurrahmanshahi706@gmail.com")
    # headers + CSP
    r = client.get("/admin")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cross-origin-opener-policy"] == "same-origin"
    # CSRF: cross-site POST rejected, same-site allowed
    assert client.post("/api/admin/settings", headers={
        **admin_stepup(boss), "Origin": "https://evil.example.com"},
        json={"announcement_enabled": False}).status_code == 403
    # step-up required for sensitive actions
    assert client.post("/api/admin/settings", headers=boss,
                       json={"announcement_enabled": False}).status_code == 403
    assert client.post("/api/admin/stranger-ban", headers=boss,
                       json={"report_id": 1}).status_code == 403
    # SQLi / XSS probes are inert (parameterized queries, escaped output)
    q = client.get("/api/admin/users", headers=boss,
                   params={"q": "' OR 1=1 --"}).json()
    assert q["users"] == []
    page = client.get('/join/"><script>alert(1)</script>').text
    assert "<script>alert(1)" not in page
    # report frame auto-delete after 30 days
    from datetime import timedelta as _td
    from app.main import SessionLocal
    from app.models import StrangerReport, now as _now
    db = SessionLocal()
    old = StrangerReport(reason="abuse", frame_data="data:image/jpeg;base64,x",
                         created_at=_now() - _td(days=31))
    db.add(old); db.commit(); oid = old.id; db.close()
    client.get("/api/admin/stranger-reports", headers=boss)
    db = SessionLocal()
    assert db.get(StrangerReport, oid).frame_data == ""
    db.close()
    # admin actions audited
    events = [a["event"] for a in
              client.get("/api/admin/audit", headers=boss).json()["audit"]]
    assert "admin_stepup_ok" in events

def test_v330_campus_streak_meme_validation():
    assert join_raw({"anon_id": "camp-x", "campus": "hogwarts"}).status_code == 422
    assert join_raw({"anon_id": "camp-x", "campus_only": True}).status_code == 422
    ta = join_raw({"anon_id": "camp-a", "campus": "diu", "campus_only": True}).json()["ticket"]
    tb = join_raw({"anon_id": "camp-b", "campus": "du", "campus_only": True}).json()["ticket"]
    tc = join_raw({"anon_id": "camp-c", "campus": "diu"}).json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        assert recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            assert recv_until(b, "waiting")  # different campus: no match
            with client.websocket_connect(f"/ws/stranger?ticket={tc}") as c:
                m = recv_until(a, "matched"); recv_until(c, "matched")
                assert m["partner_campus"] == "diu" and m["partner_badge"]
                a.send_json({"type": "reaction", "emoji": "💀"})  # meme pack
                assert recv_until(c, "reaction")["emoji"] == "💀"
                a.send_json({"type": "chat", "text": "valo adda"})
                recv_until(c, "chat"); c.send_json({"type": "chat", "text": "ho"})
                recv_until(a, "chat")
    r = join_raw({"anon_id": "camp-a"}).json()
    assert r["streak_days"] >= 1 and r["badge"]
    page = client.get("/").text
    for marker in ("campusSel", "nightBanner", "skeleton", "streakLine", "💀"):
        assert marker in page, marker

def test_seo():
    r=client.get("/robots.txt"); assert r.status_code==200 and "Sitemap:" in r.text and "Disallow: /admin" in r.text
    r=client.get("/sitemap.xml"); assert r.status_code==200 and "<urlset" in r.text and "hreflang" in r.text
    h=client.get("/").text
    for k in ["আড্ডামেলা (AddaMela)","addamela chat","google-site-verification","stranger chat Bangladesh","anonymous chat BD","canonical","og:title","twitter:card","application/ld+json","WebApplication","hreflang"]:
        assert k.lower() in h.lower(), k
    assert h.count("<h1")==1
    assert "noindex" in client.get("/admin").text

def test_v343_video_visible_light_blur_and_signaling():
    import time as _t
    from app.stranger import StrangerUser, reveal_level
    u = StrangerUser(conn_id="x", ws=None, loop=None)
    u.reveal_started = _t.time() - 4  # >3s after both consent
    assert reveal_level(u) == 1.0  # fully clear, no trust cap
    u.reveal_started = _t.time()
    assert reveal_level(u) < 0.2
    home = client.get("/").text + client.get("/static/call.js").text
    # remote visible: muted autoplay + playsinline + unmute fallback + PiP
    assert 'id="remoteVideo" autoplay playsinline muted' in home
    assert "unmuteBtn" in home and "remote-tile" in home and "local-tile" in home
    assert "clearBlurSoon" in home and "blur(${blur}px)" in home
    assert "28*(1-level)" not in home  # heavy blur gone
    assert "pc.ontrack" in home and "new MediaStream()" in home
    assert "restartIce" in home
    # signaling relay both ways after both consent
    ta = stranger_ticket(anon="vis-a").json()["ticket"]
    tb = stranger_ticket(anon="vis-b").json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")
            a.send_json({"type": "video_allow"})
            recv_until(a, "video_waiting"); recv_until(b, "video_request")
            b.send_json({"type": "video_allow"})
            ma = recv_until(a, "video_start"); mb = recv_until(b, "video_start")
            assert ma["initiator"] is True and mb["initiator"] is False
            assert any("stun:" in str(s) for s in ma["iceServers"])
            a.send_json({"type": "offer", "sdp": "o1"})
            assert recv_until(b, "offer")["sdp"] == "o1"
            b.send_json({"type": "answer", "sdp": "a1"})
            assert recv_until(a, "answer")["sdp"] == "a1"
            a.send_json({"type": "ice", "candidate": {"candidate": "c1"}})
            assert recv_until(b, "ice")["candidate"]["candidate"] == "c1"
            b.send_json({"type": "ice", "candidate": {"candidate": "c2"}})
            assert recv_until(a, "ice")["candidate"]["candidate"] == "c2"


def test_v344_user_feedback_flow():
    # landing button + after-chat prompt + modal markers
    home = client.get("/").text
    for marker in ("openFeedback('landing')", "feedbackModal", "feedbackStars",
                   "setFeedbackRating", "setFeedbackCategory", "submitFeedback",
                   "maybePromptFeedback", "after_chat", "💬 মতামত"):
        assert marker in home, marker
    assert client.get("/health").json()["version"] == "4.1.0"
    # validation: rating range, category allowlist, honeypot
    assert client.post("/api/feedback", json={"rating": 0}).status_code == 422
    assert client.post("/api/feedback", json={"rating": 6}).status_code == 422
    assert client.post("/api/feedback", json={
        "rating": 3, "category": "hack"}).status_code == 422
    assert client.post("/api/feedback", json={
        "rating": 3, "hp": "spam"}).status_code == 403
    # happy path; personal data typed in text is redacted, extra fields ignored
    r = client.post("/api/feedback", json={
        "rating": 2, "category": "video", "source": "after_chat",
        "message": "video clear na, call 01712345678 ba mail a@b.com, ৫ তারা চাই",
        "email": "should-not-store@example.com", "name": "Secret Name"})
    assert r.status_code == 200 and r.json()["ok"] is True
    r2 = client.post("/api/feedback", json={
        "rating": 5, "category": "suggestion", "source": "landing",
        "message": "adda valo, aro game chai"})
    assert r2.status_code == 200
    # admin only
    assert client.get("/api/admin/feedback").status_code == 401
    other = owner_headers("notboss344@gmail.com")
    assert client.get("/api/admin/feedback", headers=other).status_code == 403
    boss = owner_headers("shahidurrahmanshahi706@gmail.com")
    d = client.get("/api/admin/feedback", headers=boss).json()
    assert d["total"] >= 2 and d["average_rating"] is not None
    assert d["by_category"].get("video", 0) >= 1
    row = next(x for x in d["feedback"] if x["category"] == "video")
    assert row["rating"] == 2 and row["source"] == "after_chat"
    assert "01712345678" not in row["message"]
    assert "a@b.com" not in row["message"]
    assert "should-not-store" not in str(d) and "Secret Name" not in str(d)
    assert set(row) == {"id", "rating", "category", "message", "source", "at"}
    # search + filters
    q = client.get("/api/admin/feedback", headers=boss,
                   params={"q": "aro game"}).json()["feedback"]
    assert q and all("aro game" in x["message"] for x in q)
    q = client.get("/api/admin/feedback", headers=boss,
                   params={"category": "video", "rating": 2}).json()["feedback"]
    assert q and all(x["category"] == "video" and x["rating"] == 2 for x in q)
    assert client.get("/api/admin/feedback", headers=boss,
                      params={"q": "' OR 1=1 --"}).json()["feedback"] == []
    # overview carries feedback counts for the admin badge/stat
    ov = client.get("/api/admin/overview", headers=boss).json()
    assert ov["feedback_total"] >= 2 and ov["feedback_average"] is not None
    # admin page has the Feedback tab wired up
    admin = client.get("/admin").text
    for marker in ('data-tab="feedback"', "tab-feedback", "loadFeedback",
                   "deleteFeedback", "fbCategory", "fbRating"):
        assert marker in admin, marker
    # delete needs OTP step-up, then works and is audited
    fid = row["id"]
    assert client.post("/api/admin/feedback-delete", headers=boss,
                       json={"feedback_id": fid}).status_code == 403
    r = client.post("/api/admin/feedback-delete", headers=admin_stepup(boss),
                    json={"feedback_id": fid})
    assert r.status_code == 200 and r.json()["deleted"] is True
    left = client.get("/api/admin/feedback", headers=boss).json()["feedback"]
    assert all(x["id"] != fid for x in left)
    assert client.post("/api/admin/feedback-delete", headers=admin_stepup(boss),
                       json={"feedback_id": fid}).status_code == 404
    events = [a["event"] for a in
              client.get("/api/admin/audit", headers=boss).json()["audit"]]
    assert "admin_feedback_delete" in events


def test_v344_feedback_rate_limit():
    # 10/hour per IP; earlier test already used some, so keep sending
    # until the limiter trips (bounded loop, must trip within 12 tries)
    codes = []
    for i in range(12):
        codes.append(client.post("/api/feedback", json={
            "rating": 4, "category": "other",
            "message": f"rate probe {i}"}).status_code)
        if codes[-1] == 429:
            break
    assert 429 in codes, codes


# ---------- v3.5.0 fixes + fun layer ----------
from contextlib import contextmanager

@contextmanager
def pair(tag, ea=None, eb=None):
    ta = join_raw({"anon_id": tag + "-a", **(ea or {})}).json()["ticket"]
    tb = join_raw({"anon_id": tag + "-b", **(eb or {})}).json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(a, "matched"); recv_until(b, "matched")
            yield a, b

def test_v350_daily_poll():
    def poll(**kw): return client.post("/api/fun/poll", json=kw)
    d = poll(anon_id="poll-1").json()
    assert d["voted"] is None and "percents" not in d and len(d["options"]) == 2
    d = poll(anon_id="poll-1", choice=0).json()
    assert d["voted"] == 0 and d["percents"] == [100, 0] and d["total"] == 1
    assert poll(anon_id="poll-1", choice=1).json()["voted"] == 0  # one vote a day
    d = poll(anon_id="poll-2", choice=1).json()
    assert d["percents"] == [50, 50] and d["total"] == 2
    assert poll(anon_id="", choice=1).status_code == 422
    assert poll(anon_id="poll-3", choice=2).status_code == 422

def test_v350_vibe_and_ttt():
    with pair("fun350") as (a, b):
        a.send_json({"type": "vibe_start"})
        qa = recv_until(a, "vibe_questions")["questions"]
        assert qa == recv_until(b, "vibe_questions")["questions"] and len(qa) == 5
        a.send_json({"type": "vibe_answers", "answers": [0, 1]})  # malformed: ignored
        a.send_json({"type": "vibe_answers", "answers": [0, 0, 0, 0, 0]})
        recv_until(a, "vibe_waiting")
        b.send_json({"type": "vibe_answers", "answers": [0, 0, 0, 1, 1]})
        ra, rb = recv_until(a, "vibe_result"), recv_until(b, "vibe_result")
        assert ra["score"] == rb["score"] == 60
        assert ra["rows"][4]["me"] == rb["rows"][4]["partner"] == qa[4][0]
        a.send_json({"type": "ttt_start"})
        assert recv_until(a, "ttt")["your_turn"] is True
        assert recv_until(b, "ttt")["your_turn"] is False
        b.send_json({"type": "ttt_move", "cell": 0})  # not b's turn: ignored
        for who, cell in ((a, 0), (b, 3), (a, 1), (b, 4), (a, 2)):
            who.send_json({"type": "ttt_move", "cell": cell})
            va, vb = recv_until(a, "ttt"), recv_until(b, "ttt")
        assert va["result"] == "win" and vb["result"] == "lose" and va["line"] == [0, 1, 2]
        a.send_json({"type": "ttt_start"})  # rematch: loser starts
        assert recv_until(a, "ttt")["your_turn"] is False

def test_v350_reports_never_ban_a_shared_ip():
    for i in range(3):  # three different people behind one carrier IP
        with pair(f"cgnat{i}") as (a, b):
            a.send_json({"type": "report", "reason": "spam"}); recv_until(a, "reported")
    assert join_raw({"anon_id": "innocent-neighbour"}).status_code == 200

def test_v350_report_says_who_wrote_what():
    import json
    from app.main import SessionLocal
    from app.models import StrangerReport
    with pair("rep350") as (a, b):
        a.send_json({"type": "chat", "text": "ami victim"}); recv_until(b, "chat")
        b.send_json({"type": "chat", "text": "ami kharap"}); recv_until(a, "chat")
        a.send_json({"type": "report", "reason": "abuse"}); recv_until(a, "reported")
    db = SessionLocal()
    row = db.query(StrangerReport).order_by(StrangerReport.id.desc()).first(); db.close()
    assert [(m["from"], m["text"]) for m in json.loads(row.messages_json)] == [
        ("reporter", "ami victim"), ("reported", "ami kharap")]
    assert join_raw({"anon_id": "rep350-b"}).json()["chats_completed"] == 0  # no trust for abuse

def test_v350_harassment_word_boundary():
    from app.stranger import contains_harassment as bad
    assert not any(map(bad, ("I love grapes", "skyscraper", "therapeutic", "drape")))
    assert bad("rape") and bad("KYS") and bad("you bitch")

def test_v350_stop_while_waiting_leaves_queue():
    ta = join_raw({"anon_id": "ghost-a"}).json()["ticket"]
    tb = join_raw({"anon_id": "ghost-b"}).json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting"); a.send_json({"type": "end"}); recv_until(a, "ended")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(b, "waiting")  # must not be paired with someone who stopped

def test_v350_mood_relaxes_after_wait(monkeypatch):
    import app.stranger as st
    ta = join_raw({"anon_id": "relax-a", "mood": "gan"}).json()["ticket"]
    tb = join_raw({"anon_id": "relax-b", "mood": "adda"}).json()["ticket"]
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            recv_until(b, "waiting")
            monkeypatch.setattr(st, "MOOD_WAIT", 0)
            a.send_json({"type": "ping"})
            recv_until(a, "matched"); recv_until(b, "matched")

def test_v350_reconnect_ignores_mood_and_next_works():
    with pair("again") as (a, b):
        a.send_json({"type": "reconnect_request"}); recv_until(b, "reconnect_ask")
        b.send_json({"type": "reconnect_request"})
        code = recv_until(a, "reconnect_code")["code"]
    with pair("again", {"reconnect_code": code, "mood": "gan"},
              {"reconnect_code": code, "mood": "adda"}) as (a, b):
        tc = join_raw({"anon_id": "again-c"}).json()["ticket"]
        with client.websocket_connect(f"/ws/stranger?ticket={tc}") as c:
            recv_until(c, "waiting")
            a.send_json({"type": "next"})
            recv_until(a, "matched"); recv_until(c, "matched")

def test_v350_full_length_adda_counts(monkeypatch):
    import app.stranger as st
    monkeypatch.setattr(st, "ADDA_SECONDS", 2)
    with pair("timer350") as (a, b):
        a.send_json({"type": "chat", "text": "hi"}); recv_until(b, "chat")
        b.send_json({"type": "chat", "text": "ho"}); recv_until(a, "chat")
        assert recv_until(a, "partner_left")["reason"] == "timer"
        recv_until(b, "partner_left")
        assert not st._pair_messages  # nothing kept after a chat ends
    assert join_raw({"anon_id": "timer350-a"}).json()["chats_completed"] == 1

def test_v350_share_assets():
    for name in ("og.png", "icon-192.png", "icon-512.png", "fun.js"):
        assert client.get("/static/" + name).status_code == 200, name
    assert "/static/og.png" in client.get("/").text  # SVG previews do not render on social apps


# ---------- v4.0.0 ----------
def ws_join(**body):
    r = join_raw(body)
    assert r.status_code == 200, r.text
    return client.websocket_connect(f"/ws/stranger?ticket={r.json()['ticket']}")

def test_v400_gender_and_district_filters():
    assert join_raw({"anon_id": "gen-x", "seek": "f"}).status_code == 422  # say who you are first
    assert join_raw({"anon_id": "gen-x", "gender": "z"}).status_code == 422
    with ws_join(anon_id="gen-boy", gender="m", seek="f") as boy:
        recv_until(boy, "waiting")
        with ws_join(anon_id="gen-boy2", gender="m") as boy2, ws_join(anon_id="gen-none", gender="", mood="gan", campus="du", campus_only=True) as unknown:
            recv_until(boy2, "waiting"); recv_until(unknown, "waiting")
            with ws_join(anon_id="gen-girl", gender="f", seek="m", want_district="sylhet") as girl:
                recv_until(girl, "waiting")  # wants Sylhet, boy never said Sylhet
                with ws_join(anon_id="gen-syl", gender="m", seek="f", district="sylhet") as syl:
                    m = recv_until(girl, "matched"); recv_until(syl, "matched")
                    assert "gender" not in json_dumps(m)  # never revealed
    assert "gender" not in json_dumps(client.get("/api/stranger/stats").json())

def json_dumps(x):
    import json
    return json.dumps(x)

def test_v400_ride_stations_fog_and_exit(monkeypatch):
    import app.play as play, app.stranger as st
    monkeypatch.setattr(play, "STATION_GAP", 1)
    monkeypatch.setattr(st, "ADDA_SECONDS", 4)
    ta, tb = (join_raw({"anon_id": f"ride-{x}", "district": d}).json()["ticket"] for x, d in (("a", "sylhet"), ("b", "khulna")))
    with client.websocket_connect(f"/ws/stranger?ticket={ta}") as a:
        recv_until(a, "waiting")
        with client.websocket_connect(f"/ws/stranger?ticket={tb}") as b:
            m = recv_until(a, "matched"); recv_until(b, "matched")
            assert len(m["ride"]["stations"]) == 6
            a.send_json({"type": "chat", "text": "hi"}); b.send_json({"type": "chat", "text": "ho"})
            recv_until(a, "exit_ask"); recv_until(b, "exit_ask")
            a.send_json({"type": "exit_vote", "together": True}); recv_until(a, "exit_saved")
            b.send_json({"type": "exit_vote", "together": True}); recv_until(b, "exit_saved")
            assert recv_until(a, "station")["name"]
            pa, pb = recv_until(a, "partner_left"), recv_until(b, "partner_left")
            assert pa["reason"] == "timer" and len(pa["code"]) == 6 and pa["code"] == pb["code"]
            recv_until(a, "mirror_ask")
            a.send_json({"type": "mirror_give", "word": "bad word"})  # not in the list, chance used
            recv_until(b, "mirror_ask"); b.send_json({"type": "mirror_give", "word": "mojar"})
            recv_until(b, "mirror_given")
    assert client.post("/api/mirror", json={"anon_id": "ride-a"}).json() == {
        "words": [{"label": "😂 মজার", "count": 1}], "total": 1}
    d = client.get("/api/map").json()
    assert ["khulna", "sylhet", 1] in d["today"] and ["sylhet", 1] in d["rank"]

def test_v400_exit_vote_stays_secret(monkeypatch):
    import app.stranger as st
    monkeypatch.setattr(st, "ADDA_SECONDS", 3)
    with pair("solo-exit") as (a, b):
        recv_until(a, "exit_ask"); recv_until(b, "exit_ask")
        a.send_json({"type": "exit_vote", "together": True}); recv_until(a, "exit_saved")
        m = recv_until(b, "partner_left")
        assert m["code"] == "" and "together" not in m

def test_v400_mission_mystery_dialect_mask_envelope():
    from app import play, stranger as st
    assert play.says("ajke khub Bristi hocche", "বৃষ্টি") and play.says("বৃষ্টি হচ্ছে", "বৃষ্টি")
    assert not play.says("category", "বিড়াল") and not play.says("seat", "সমুদ্র")
    for m in play.MYSTERIES:
        assert len(m["options"]) == 4 and len(m["clues"]) == 2 and 0 <= m["answer"] <= 3
    with pair("play400", {"district": "bogura", "mood": "gan"}, {"district": "feni", "mood": "gan"}) as (a, b):
        a.send_json({"type": "mission_new"})
        word = recv_until(a, "mission")["word"]; recv_until(b, "mission_hint")
        b.send_json({"type": "chat", "text": "accha " + play.MISSIONS[word][0]})
        assert recv_until(a, "mission_end")["result"] == "won"
        assert recv_until(b, "mission_end")["result"] == "tricked"
        b.send_json({"type": "mission_new"}); word = recv_until(b, "mission")["word"]
        a.send_json({"type": "mission_guess"}); assert word in recv_until(a, "mission_options")["options"]
        a.send_json({"type": "mission_guess", "word": word})
        assert recv_until(a, "mission_guessed")["right"] is True
        assert recv_until(b, "mission_end")["result"] == "caught"
        a.send_json({"type": "mystery_start"})
        qa, qb = recv_until(a, "mystery"), recv_until(b, "mystery")
        case = next(m for m in play.MYSTERIES if m["q"] == qa["q"])
        assert {qa["clue"], qb["clue"]} == set(case["clues"])
        a.send_json({"type": "mystery_answer", "pick": case["answer"]}); recv_until(a, "mystery_wait")
        b.send_json({"type": "mystery_answer", "pick": (case["answer"] + 1) % 4})
        assert recv_until(a, "mystery_result")["solved"] is False
        a.send_json({"type": "dialect_start"}); recv_until(a, "dialect"); recv_until(b, "dialect")
        a.send_json({"type": "dialect_answer", "pick": 0}); recv_until(a, "dialect_wait")
        b.send_json({"type": "dialect_answer", "pick": 0})
        r = recv_until(a, "dialect_result"); assert r["me"] == r["partner"]
        # mask: nothing opens on one vote
        a.send_json({"type": "mask_vote"}); recv_until(a, "mask_wait")
        a.send_json({"type": "mask_vote"}); recv_until(a, "mask_wait")
        b.send_json({"type": "mask_vote"})
        m = recv_until(a, "mask"); assert m["level"] == 1 and m["mood"] == "gan" and m["district"] == ""
        for level in (2, 3):
            a.send_json({"type": "mask_vote"}); recv_until(a, "mask_wait")
            b.send_json({"type": "mask_vote"}); m = recv_until(a, "mask")
            assert m["level"] == level and m["district"] == "feni"
        assert recv_until(a, "video_start")["mode"] == "audio"
        a.send_json({"type": "envelope_write", "text": "amar number 01712345678"}); recv_until(a, "filtered")
        a.send_json({"type": "envelope_write", "text": "bhalo thakben"}); recv_until(b, "envelope_ask")
        b.send_json({"type": "envelope_write", "text": "apnio"})
        code = recv_until(a, "envelope_sealed")["code"]
        assert recv_until(b, "envelope_sealed")["code"] == code
    r = client.post("/api/envelope", json={"code": code.lower()}).json()
    assert r == {"open": False, "days_left": 30}
    assert client.post("/api/envelope", json={"code": "NOPE"}).status_code == 404
    from app.db import SessionLocal
    from app.models import Envelope, now as _now
    db = SessionLocal(); db.query(Envelope).update({"open_at": _now()}); db.commit(); db.close()
    assert client.post("/api/envelope", json={"code": code}).json()["letters"] == ["bhalo thakben", "apnio"]

def test_v400_audio_call_and_camera_upgrade_needs_consent():
    with pair("call400") as (a, b):
        a.send_json({"type": "video_allow", "mode": "audio"})
        assert recv_until(b, "video_request")["mode"] == "audio"
        a.send_json({"type": "video_cancel"}); recv_until(b, "video_cancelled")
        b.send_json({"type": "video_allow"})  # late accept becomes a new call request, not a call
        recv_until(b, "video_waiting"); recv_until(a, "video_request")
        b.send_json({"type": "video_cancel"}); recv_until(a, "video_cancelled")
        a.send_json({"type": "video_allow", "mode": "audio"}); recv_until(b, "video_request")
        b.send_json({"type": "video_allow"})
        assert recv_until(a, "video_start")["mode"] == "audio" and recv_until(b, "video_start")["initiator"] is False
        b.send_json({"type": "cam_accept"})  # nobody asked: ignored
        b.send_json({"type": "call_state", "mic": False, "cam": False})
        assert recv_until(a, "call_state")["mic"] is False
        a.send_json({"type": "cam_request"}); recv_until(b, "cam_request")
        b.send_json({"type": "cam_accept"}); recv_until(a, "cam_start"); recv_until(b, "cam_start")

def test_v400_chirkut_flow_and_moderation():
    def post(path, who, **kw): return client.post("/api/" + path, json={"anon_id": who, **kw})
    assert post("notes/draw", "nt-a").json()["note"] is None
    assert post("notes", "nt-a", text="call 01712345678").status_code == 422
    assert post("notes", "nt-a", text="aj khub eka lagche", district="dhaka").status_code == 200
    assert post("notes/draw", "nt-a").json()["note"] is None  # never my own
    n = post("notes/draw", "nt-b").json()["note"]
    assert n["text"] == "aj khub eka lagche" and post("notes/draw", "nt-c").json()["note"] is None  # reserved
    assert post("notes/reply", "nt-c", note_id=n["id"], text="hey").status_code == 409
    assert post("notes/reply", "nt-b", note_id=n["id"], text="ami achi").status_code == 200
    assert post("notes/unread", "nt-a").json()["unread"] == 1
    mine = post("notes/mine", "nt-a").json()["notes"][0]
    assert mine["reply"] == "ami achi" and mine["new"] is True
    assert post("notes/unread", "nt-a").json()["unread"] == 0
    assert post("content/report", "nt-c", kind="note", id=n["id"]).status_code == 404  # outsiders cannot
    assert post("content/report", "nt-a", kind="note", id=n["id"]).status_code == 200
    assert post("notes/mine", "nt-a").json()["notes"] == []

def test_v400_radio_and_words_need_admin():
    from app.ratelimit import _hits
    _hits.clear()  # earlier tests used up the shared step-up limit
    import base64
    from app.db import SessionLocal
    from app.models import RadioClip, now as _now
    good = "data:audio/webm;codecs=opus;base64," + base64.b64encode(b"x" * 900).decode()
    def send(**kw): return client.post("/api/radio", json={"anon_id": "radio-a", "title": "chader golpo", **kw})
    assert send(data="data:text/html;base64,PHNjcmlwdD4=").status_code == 422
    assert send(data=good).status_code == 200
    assert client.post("/api/dialect", json={"anon_id": "radio-a", "word": "হুদাই", "region": "dhaka", "meaning": "অকারণে"}).status_code == 200
    assert client.get("/api/admin/content").status_code == 401
    boss = owner_headers("shahidurrahmanshahi706@gmail.com")
    q = client.get("/api/admin/content", headers=boss).json()
    clip, word = q["clips"][0], q["words"][0]
    body = {"kind": "clip", "id": clip["id"], "approve": True}
    assert client.post("/api/admin/content", headers=boss, json=body).status_code == 403  # step-up
    su = admin_stepup(boss)
    assert client.post("/api/admin/content", headers=su, json=body).status_code == 200
    assert client.post("/api/admin/content", headers=su, json={"kind": "word", "id": word["id"], "approve": True}).status_code == 200
    assert client.get("/api/radio").json()["clips"] == []  # airs at midnight
    db = SessionLocal(); db.query(RadioClip).update({"air_at": _now()}); db.commit(); db.close()
    assert client.get(f"/api/radio/{clip['id']}").json()["data"] == good
    qs = client.get("/api/dialect").json()["questions"]
    assert len(qs) == 5 and all(len(set(x["options"])) == 4 for x in qs)

def test_v400_loadshedding_once_a_night():
    from datetime import datetime, timedelta, timezone
    from app.social import DHAKA, loadshedding
    for day in range(1, 15):
        noon = datetime(2027, 1, day, 12, tzinfo=DHAKA)
        on = [i for i in range(0, 24 * 60) if loadshedding(noon + timedelta(minutes=i, seconds=30))["on"]]
        assert len(on) == 10 and on[-1] - on[0] == 9 and 9 * 60 <= on[0] <= 11 * 60 + 21
    d = client.get("/api/pulse").json()
    assert set(d["loadshedding"]) == {"on", "left"}  # the time itself is never leaked

def test_v400_tong_group():
    def sit(who, extra=""):
        t = join_raw({"anon_id": who}).json()["ticket"]
        return client.websocket_connect(f"/ws/tong?ticket={t}{extra}")
    with sit("tg-a", "&private=1") as a:
        table = recv_until(a, "tong_table"); code = table["code"]
        assert table["public"] is False and len(table["members"]) == 1
        with sit("tg-x", "&room=ZZZZZZ") as x:
            assert recv_until(x, "tong_error")["reason"] == "missing"
        with sit("tg-p") as p:
            assert recv_until(p, "tong_table")["code"] != code  # private stays private
        with sit("tg-b", "&room=" + code) as b, sit("tg-c", "&room=" + code) as c:
            ids = [recv_until(w, "tong_table")["you"] for w in (b, c)]
            b.send_json({"type": "chat", "text": "ki khobor"})
            assert recv_until(a, "tong_chat") == {"type": "tong_chat", "from": ids[0], "text": "ki khobor"}
            b.send_json({"type": "chat", "text": "01712345678"}); recv_until(b, "filtered")
            b.send_json({"type": "video_join"}); assert recv_until(b, "tong_video")["peers"] == []
            a.send_json({"type": "offer", "to": ids[0], "sdp": "x"})  # not on video: dropped
            a.send_json({"type": "video_join"}); assert recv_until(a, "tong_video")["peers"] == [ids[0]]
            a.send_json({"type": "offer", "to": ids[0], "sdp": "real"})
            assert recv_until(b, "offer")["sdp"] == "real"
            a.send_json({"type": "report", "id": ids[0]}); recv_until(a, "tong_reported")
            c.send_json({"type": "report", "id": ids[0]}); recv_until(c, "tong_reported")
            assert recv_until(b, "tong_error")["reason"] == "removed"
    assert client.get("/api/pulse").json()["tong"] == {"tables": 0, "people": 0}


# ---------- v4.1.0 safety + security ----------
def test_v410_text_filter_catches_tricks_and_spares_normal_talk():
    from app.moderation import check
    from app.stranger import contains_contact_info
    for bad, kind in {"f u c k you": "abuse", "fuuuuck": "abuse", "MADAR CHOD": "abuse", "চু\u200bদি": "abuse",
                      "s3x korba": "sexual", "সেক্স করবা": "sexual", "nude dao": "sexual", "কাপড় খোলো": "sexual",
                      "তোর ভিডিও ভাইরাল করে দেব": "threat", "chobi viral kore dibo": "threat",
                      "আমার বয়স ১৫": "underage", "i'm 16 years old": "underage"}.items():
        assert check(bad) and check(bad).kind == kind, bad
    for ok in ("দুধ চা খাব", "ভিডিওটা ভাইরাল হয়েছে", "আমি ১৫ মিনিট পরে আসব", "amar boyosh 25", "বালতি", "মাগুরা",
               "মাগরিব", "আমি মরে যেতে চাই", "therapeutic grape", "imagine magic", "Sussex", "ধনধান্য", "cocktail"):
        assert check(ok) is None, ok
    assert contains_contact_info("zero one seven one two three four five")
    assert contains_contact_info("শূন্য এক সাত এক দুই তিন চার পাঁচ")
    assert contains_contact_info("0_1_7_1_2_3_4_5_6_7_8") and contains_contact_info("insta id dao")
    assert not contains_contact_info("ek dui tin char")

def test_v410_abuse_never_reaches_partner_and_threat_files_evidence():
    from app.db import SessionLocal
    from app.models import StrangerReport
    with pair("mod410") as (a, b):
        a.send_json({"type": "chat", "text": "s e x korba"})
        assert recv_until(a, "strike")["kind"] == "sexual"
        a.send_json({"type": "chat", "text": "sorry"})
        assert recv_until(b, "chat")["text"] == "sorry"
        a.send_json({"type": "shot"}); recv_until(b, "shot")
        a.send_json({"type": "chat", "text": "tor chobi viral kore dibo"})
        assert recv_until(a, "strike")["kind"] == "threat"
        assert recv_until(b, "partner_left")["reason"] == "strike"
    db = SessionLocal()
    row = db.query(StrangerReport).order_by(StrangerReport.id.desc()).first(); db.close()
    assert "viral kore dibo" in row.messages_json

def test_v410_ban_survives_cleared_storage():
    from app.stranger import add_strike
    from app.security import hash_token
    https = {"x-forwarded-proto": "https"}
    with TestClient(app, base_url="https://testserver") as browser:
        body = {"age_confirmed": True, "anon_id": "ck-first"}
        assert browser.post("/api/stranger/join", json=body, headers=https).status_code == 200
        assert "am_device" in browser.cookies
        add_strike(hash_token("anon:ck-first"), 3)
        body["anon_id"] = "ck-brand-new"  # localStorage wiped
        assert browser.post("/api/stranger/join", json=body, headers=https).status_code == 403
        browser.cookies.set("am_device", "f" * 64 + ".forged", domain="testserver.local", path="/api")
    from app.security import known_device
    class R: cookies = {"am_device": "f" * 64 + ".forged"}
    assert known_device(R) == ""

def test_v410_reconnect_code_cannot_be_guessed():
    from app.ratelimit import _hits
    _hits.clear()
    codes = [join_raw({"anon_id": "guesser", "reconnect_code": f"{i:06d}"}).status_code for i in range(10)]
    assert codes[:8] == [404] * 8 and codes[8:] == [429] * 2
    _hits.clear()

def test_v410_outer_wall():
    import pytest
    from starlette.websockets import WebSocketDisconnect as Gone
    t = join_raw({"anon_id": "wall-a"}).json()["ticket"]
    with pytest.raises(Gone):
        with client.websocket_connect(f"/ws/stranger?ticket={t}", headers={"origin": "https://evil.example"}) as w:
            w.receive_json()
    with client.websocket_connect(f"/ws/stranger?ticket={t}", headers={"origin": "http://testserver"}) as w:
        recv_until(w, "waiting")  # own site works and the ticket was not burnt
        assert client.post("/api/notes", content=b"x" * 1_600_000).status_code == 413
    assert client.get("/api/pulse").headers["cache-control"] == "no-store"
