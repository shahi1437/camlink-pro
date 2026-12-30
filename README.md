# CamLink Pro v1.0.0

Consent-first invite-link sharing: owner একটা link/QR পাঠায়, guest (Android Chrome / iPhone Safari)
নিজে দেখে Allow করলেই শুধু camera, microphone, location, screen, বেছে দেওয়া file/contact share হয়।
Guest যেকোনো সময় বড় লাল বাটনে সব বন্ধ করতে পারে। গোপনে কিছুই চালু হয় না।

## যা যা আছে / Features
- FastAPI backend, PostgreSQL (SQLAlchemy) — local test-এ SQLite fallback
- Owner register/login (PBKDF2 hashed password, JWT session)
- Invite link + QR code, guest token hashed at rest, expiry, revoke
- Consent screen: কে invite করেছে, কী কী চাওয়া হচ্ছে — guest টিক দিয়ে Allow/Decline করে
- WebRTC camera + microphone live stream, WebSocket signaling
- Screen sharing (getDisplayMedia — যেসব browser support করে; iPhone Safari-তে সাধারণত হয় না)
- Location (guest Allow করলেই), live map link owner dashboard-এ
- Gallery/file sharing: guest নিজে বেছে দিলে শুধু সেগুলো (image/video/audio/pdf/text, size limit)
- Contacts: Contact Picker API দিয়ে guest বেছে দিলে শুধু সেগুলো (Android Chrome; iOS-এ নেই)
- Basic device info (platform, ভাষা, screen size, timezone) — guest Allow করলে
- Live session status, আলাদা permission toggle (camera/mic/location/screen)
- Instant disconnect: guest বা owner বন্ধ করলেই stream বন্ধ
- Connection recovery: WebSocket auto-reconnect (backoff)
- Session history, expiry, revocation, audit log, rate limiting (auth/invite/join)
- TURN server config (env) + coturn docker-compose profile
- HTTPS: Caddy reverse proxy (auto Let's Encrypt) docker-compose-এ
- Visible ● LIVE indicator guest ও owner দুই পাশেই

## যা কখনোই হবে না / Never
Browser link দিয়ে পাওয়া যায় না, এই app-এও নেই:
- সম্পূর্ণ SMS inbox, saved password দেখা
- অনুমতি ছাড়া সব contacts / পুরো file system
- গোপনে camera/mic চালানো, অজান্তে ফোন নিয়ন্ত্রণ

## Local-এ চালানো / Run locally (free)
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
DATABASE_URL=sqlite:///./camlink.db uvicorn app.main:app --reload --port 8000
```
Browser-এ http://localhost:8000 খুলুন, Register করুন, Invite Link বানান।
একই Wi-Fi-তে ফোন থেকে test করতে চাইলে camera/mic-এর জন্য HTTPS বা localhost লাগবে —
browser নিরাপত্তার জন্য HTTP-তে camera দেয় না।

Test:
```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```

## Production deploy (Docker + PostgreSQL + HTTPS)
আপনার নিজের server/domain লাগবে (এই package-এ deployment করা হয়নি, ready করে দেওয়া হয়েছে):
```bash
cp .env.example .env   # secret, password, DOMAIN বদলান
export DOMAIN=camlink.example.com
export POSTGRES_PASSWORD='strong-password'
export CAMLINK_SECRET='long-random-secret'
docker compose up -d --build
```
Caddy নিজে HTTPS certificate নেবে (domain-এর DNS server-এর দিকে point করতে হবে)।
App চলবে https://আপনার-domain — owner dashboard ওখানেই, guest link-ও ওই domain-এর।

## TURN server (কিছু network-এ দরকার)
দুই ফোন আলাদা network/NAT-এ থাকলে শুধু STUN-এ stream নাও চলতে পারে, TURN লাগে:
```bash
export TURN_URL=turn:আপনার-domain:3478
export TURN_USERNAME=camlink
export TURN_CREDENTIAL='strong-turn-password'
docker compose --profile turn up -d
```
Firewall-এ UDP 3478 ও 49152–49200 খুলতে হবে। coturn free/open-source।

## সৎ সীমা / Honest limits
- আসল Android ফোন + iPhone Safari দিয়ে এই environment-এ test করা হয়নি — code ও automated
  test আছে, real-device test আপনার server-এ deploy করে করতে হবে।
- iPhone Safari: screen share ও Contact Picker সাধারণত নেই; camera/mic/location/file হয়।
- Internet-এ live deployment এখান থেকে করা হয়নি (server/credentials নেই) — উপরের Docker
  package দিয়ে আপনি deploy করতে পারবেন।
- সব free/open-source, কোনো paid API/card লাগে না। Server/domain আপনার নিজের খরচ হতে পারে।
