# আড্ডামেলা (AddaMela) v4.1.0

## v4.1.0 — Safety + security
- **লেখার filter:** গালি, যৌন কথা, হুমকি/blackmail, ১৮-র নিচে; `s e x`, `f@ck` ধরনের চালাকিও ধরে। লেখাটা অন্যজনের কাছে যায়ই না। ৩ বারে ২৪ ঘণ্টা বন্ধ, হুমকিতে সাথে সাথে
- **Video পাহারা:** নগ্নতা মনে হলে video ঝাপসা। Model user-এর browser-এ চলে, কোনো ছবি server-এ যায় না
- **Screenshot ঢাল:** screenshot key ধরলে chat ঝাপসা + অন্যজনকে জানানো, app ছাড়লে ঝাপসা, watermark। Web-এ screenshot ১০০% আটকানো সম্ভব না
- **Security:** WebSocket origin check, size ও connection সীমা, ৬ সংখ্যার reconnect code + guess limit, signed device cookie (data মুছলেও ban থাকে), call-এ IP লুকানোর option (TURN লাগে)
- `app/static/nsfw/`: TensorFlow.js (Apache-2.0), NSFWJS MobileNetV2 model (MIT)

## v4.0.0
- **কাকে চাই:** ছেলে/মেয়ে আর জেলা filter (দুই দিক থেকেই মিলতে হয়; পরিচয় user নিজে বলে, যাচাই হয় না)
- **☕ টং দোকান:** ৬ জনের group chat, ৪ জনের video, private table link `/?room=CODE`
- **Call:** voice + video, mic/camera/flip, timer, network মান, নিজে থেকে reconnect
- **১১টা feature:** রাতের ট্রেন, চিরকুট, আড্ডার মানচিত্র, গোপন মিশন, আধখানা রহস্য, মুখোশ, লোডশেডিং, অচেনার চোখে আমি, ভাষার লড়াই, মাঝরাতের রেডিও, ৩০ দিনের খাম
- লোডশেডিং দেখতে: `/?demo=loadshedding`
- Radio clip আর নতুন শব্দ admin panel-এর 🗂️ Content tab-এ approve করতে হয়
- চিরকুট, মানচিত্র, আয়না, খাম টিকিয়ে রাখতে Postgres `DATABASE_URL` লাগবে (নিচে Free Postgres setup)

> v3.5.0: **fun layer + bug fix**
> - নতুন: 🔥 আজকের তর্ক (দৈনিক poll, শুধু আসল ভোট), 🎭 personality quiz + share card, 💞 Vibe Match, ⭕ কাটাকুটি, match হলে শব্দ + tab title, WhatsApp/Facebook-এ PNG preview।
> - Fix: Next চাপার পর JS crash (timer/badge/icebreaker আসত না); reactions, chemistry আর “আরো থাকো” button লুকানো ছিল; খোঁজা থামালেও match হয়ে যেত; chat শেষ হওয়ার পরও camera/mic চালু থাকতে পারত; পুরো ১০ মিনিটের আড্ডা streak-এ গোনা হতো না; reconnect code-এর পর Next আটকে যেত; “grape”/“skyscraper” লিখলে strike পড়ত; report-এ কে কী লিখেছে বোঝা যেত না।
> - Matching: mood না মিললে ১৫ সেকেন্ড পর অন্য mood-এর মানুষের সাথেও match হয় (campus/জেলা-only আগের মতোই কড়া)।
> - Moderation: ৩ report-এর automatic ban এখন device-এ, IP-তে না (এক mobile IP-তে হাজারো user থাকে)। Admin নিজে ban করলে IP + device দুটোই।

> v3.4.4: **user feedback** — landing-এ 💬 মতামত button, আর আসল chat শেষ হইলে একবার feedback popup (⭐ 1-5 rating + category: সমস্যা/Video/Chat/Safety/পরামর্শ/অন্য + লেখা)। Feedback `user_feedback` table-এ জমে, **কোনো personal data নাই** (নাম/email/anon-id/IP/session কিছুই store হয় না; লেখায় নম্বর/email থাকলে redact হয়)। Admin panel-এ নতুন **💬 Feedback tab**: মোট/গড় rating/category count, search + category/rating filter, delete (OTP step-up লাগবে)। Spam আটকাতে honeypot + 10/hour/IP rate limit।
> v3.4.3: video-তে একে অপরকে দেখা যাচ্ছিল না — heavy Blur Reveal (28px, নতুন user-এর জন্য কখনো পুরা clear হইত না) বদলে হালকা blur শুধু প্রথম ~3 second, তারপর পুরা clear; remote video বড়, নিজের preview ছোট PiP; muted autoplay + 🔊 unmute fallback (iPhone-এ sound-সহ autoplay আটকায়); ontrack-এ stream fallback, ICE restart।
> v3.4.2: product-এর নাম **আড্ডামেলা (AddaMela)** — আগের অচেনা (Ochena) নাম সব user-visible জায়গা ও SEO title/meta/JSON-LD থেকে বদলানো হয়েছে (অচেনা নামে আগেই আরেকটা chat app আছে)। URL/repo আগেরটাই (`addamela.onrender.com`), Google verification tag অপরিবর্তিত।

Consent-first invite-link sharing: owner একটা link/QR পাঠায়, guest (Android Chrome / iPhone Safari)
নিজে দেখে Allow করলেই শুধু camera, microphone, location, screen, বেছে দেওয়া file/contact share হয়।
Guest যেকোনো সময় বড় লাল বাটনে সব বন্ধ করতে পারে। গোপনে কিছুই চালু হয় না।

## v3.3.0 — Strong admin + human-only chat
- **Admin শুধু একজন**: predefined `shahidurrahmanshahi706@gmail.com`,
  hardcoded, OTP-verified login ছাড়া admin access নেই। কোনো ADMIN_KEY /
  ADMIN_EMAIL env দিয়ে অন্য admin বানানো যায় না। Password কখনো দেখানো হয় না।
- **Admin panel**: live dashboard (online/waiting/chatting/video on,
  জেলা+mood breakdown, auto-refresh), report queue (ছবি+মেসেজ,
  ban/unban/dismiss), bans list, user list search/filter, ৭ দিনের chart,
  audit log search, system health (DB/mail/TURN/OTP/uptime),
  announcement banner, allowed-districts toggle, maintenance mode toggle।
- **শুধু আসল মানুষ**: কোনো AI/bot chat বা fake partner নেই; কেউ online
  না থাকলে সৎ waiting। Queue-তে simple human check, join rate-limit,
  bot-pattern (একই মেসেজ spam / অমানুষিক speed) ধরলে block।
- **Video**: chat-এর ভিতরে Messenger-এর মতো 📹 Video button, দুইজনের
  consent ছাড়া চালু হয় না (Blur Reveal আগের মতোই)।
- **Security hardening**: strict CSP/COOP/CORP headers, CSRF (cross-site
  POST block), rate limits, admin session ১২ ঘণ্টা, ban/settings-এ admin
  OTP step-up (১৫ মিনিট), সব admin action audit, IP hashed, log-এ personal
  data নেই, report ছবি ৩০ দিনে auto-delete, client+server দুই দিকেই
  validation (server-ই শেষ কথা), SQLi/XSS test, dependency audit+update।
  সৎ কথা: ১০০% hack-proof বলে কিছু নেই — সর্বোচ্চ শক্ত করা হয়েছে।
- **18-35 polish**: micro-animations, skeleton loading, haptic feedback,
  good-chat streak + badge (🌱/📹/🛡️/⭐/👑), রাত ৯টা Nightly Adda banner,
  optional campus mode (শুধু আমার campus), meme reaction pack (🤣💀🫡🥲)।

## v3.2.0 — ONE product: stranger chat is home
- **Home (`/`) = stranger chat**, owner invite dashboard ছোট link-এ (`/owner`),
  `/stranger` alias। Premium landing: animated gradient orbs, glass card,
  বড় typography, live online pulse।
- **Mood match** (আড্ডা/মন খারাপ/study break/গান/হাসি/রাত জাগা) +
  **জেলা mode**: ৬৪ জেলা, same-district আগে match; **শুধু আমার জেলা** strict
  queue-তে GPS বাধ্যতামূলক — দুই reading (৩ সেকেন্ড ব্যবধান), accuracy <500m,
  timezone Asia/Dhaka, IP-country, VPN hint মিলিয়ে score ≥70 লাগবে;
  coordinate যাচাইয়ের পর ফেলে দেওয়া হয়, শুধু জেলা+verified থাকে;
  ১০ মিনিটে re-verify। Admin `ALLOWED_DISTRICTS` env দিয়ে জেলা সীমিত করতে পারে।
  সৎ কথা: web-এ fake GPS ১০০% আটকানো যায় না (~৯০% block)।
- **Blur Reveal**: camera দুইজনেই ✓ দিলে video ঘোলা silhouette থেকে শুরু,
  chat/সময়ে আস্তে পরিষ্কার; 🫥 re-blur, ⏹ stop, ছোট ● LIVE, session-code
  watermark। নতুন user প্রথম ৩ আড্ডা text-only, trust না বাড়লে blur পুরো খোলে না।
- **৬০ সেকেন্ডের আড্ডা**: দুইজনেই ‘আরো থাকো’ চাপলে বাড়ে। Voice note
  (hold-to-talk, waveform), same-song vibe visualizer, doodle together,
  এক কাপ চা gift, chemistry meter, reconnect ৪-সংখ্যার code, rainy adda
  (animated rain + generated sound), Truth-or-Dare বাংলা card, এক লাইন গল্প,
  জেলা guess, silent mode (২ মিনিট শুধু emoji/doodle), icebreaker, reactions,
  rock-paper-scissors — সব + menu-তে।
- **Safety**: বড় 🆘 Report এক চাপে frame+মেসেজ+জেলা+session code admin
  queue-তে (শুধু Report চাপলেই capture), auto-end+block; ১ report=২৪ঘণ্টা
  video ban, ২=৭ দিন, ৩=permanent device+IP ban; harassment filter+strike
  (৩ strike=২৪ঘণ্টা ban); নম্বর/email/link কখনো যায় না; admin queue-তে
  ছবিসহ Ban/Unban/Dismiss এক ক্লিকে।

## v3.1.0 — Stranger mode + premium clean design
- **Stranger chat** (`/stranger`, home page থেকেও): Two Strangers BD-র মতো
  anonymous random text chat, **account লাগে না**। Landing-এ "Start chatting",
  **১৮+ confirm** বাধ্যতামূলক, **🇧🇩 শুধু বাংলাদেশ / 🌍 সারা বিশ্ব** choice
  (CDN country header থাকলে সেটা দিয়ে partner-এর দেশ দেখায়; Render-এ header
  না থাকলে user-এর choice-ই match ঠিক করে), optional **interests** (সর্বোচ্চ ৬টা,
  মিল থাকলে আগে match), **Next / End**, typing indicator, online count।
- **Safety**: phone/email/link/social-handle **server-side filter** — পাঠানোই যায় না
  (বাংলা সংখ্যাও ধরে)। **Report** (শেষ ≤১০ মেসেজের snapshot moderation-এর জন্য
  `stranger_reports` table-এ, IP hash only) + **Block** (ওই জুটি আর কখনো match হবে না)।
- **Video শুধু দুইজনেই "Allow camera" চাপলে**: একজনের Allow-তে চালু হয় না,
  signaling-ও server আটকে রাখে; দুই পাশে **● LIVE**, যেকোনো একজন instantly বন্ধ
  করতে পারে, stranger mode-এ **recording নেই**। TURN/STUN config শুধু দুইজনের
  consent-এর মুহূর্তে দেওয়া হয়।
- **Premium clean design system** (`app.css`): Hind Siliguri/Inter font stack
  (external dependency নেই, CSP self-only), deep slate + teal palette, professional
  form (label, hint, focus ring, full-width actions), clean card/button/spacing —
  owner, guest, admin, reset, stranger সব page-এ একই system, dark/light দুটোই।
- Existing owner/guest invite system অপরিবর্তিত। Admin overview-তে stranger
  online/waiting/chatting + report count।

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

## v2.0.0 — Beautiful system (সুন্দর + পাকা)
- **Password reset**: Login page-এ "Password ভুলে গেছেন?" → email-এ (Brevo/Resend/SMTP)
  ৩০ মিনিটের single-use reset link। Token hash করে রাখা হয়; reset হইলে পুরানো সব
  login token বাতিল (auth_version)। Account আছে কিনা বোঝা যায় না এমন generic reply।
- **নতুন design**: owner + guest + admin — animated gradient, glass card, dark/light
  toggle (মনে রাখে), profile avatar (নামের initials), dashboard stats card +
  শেষ ৭ দিনের bar chart (`/api/stats`), invite share (WhatsApp/native share/copy),
  WhatsApp/Facebook invite preview (Open Graph ছবি + কে invite করেছে)।
- **Multi-guest**: এক invite link-এ একসাথে সর্বোচ্চ **৩ জন guest** (owner বেছে দিতে
  পারে ১/২/৩)। প্রত্যেক guest-এর আলাদা consent, আলাদা WebRTC connection, owner-এর
  screen-এ guest grid। একজন বন্ধ করলে বাকিরা চলতে থাকে; ৪র্থ জন "link full" দেখে।
- **Recording**: সব guest-এর stream একসাথে record, auto-save নাম
  `addamela-<guest>-<তারিখ-সময়>.webm`; guest-দের screen-এ ⏺ REC আগের মতোই।
- **PWA**: service worker (`/sw.js`), install button, SVG icon,
  guest-join notification service worker দিয়ে (app খোলা থাকলে)।
- **বাংলা voice command**: owner page-এ 🎙️ বাটন — "লিংক বানাও" কইলেই invite,
  "বন্ধ করো" = session stop, "রেকর্ড" = recording (Web Speech API, bn-BD;
  Chrome/Edge-এ চলে, iPhone Safari-তে সাধারণত না)।
- **TURN ready**: env বসাইলেই mobile-data NAT-এও video চলবে (নিচে free setup)।
  `/health` + `/api/config` + admin-এ `turn_configured`, `db` (sqlite/postgresql) দেখায়।
- **Postgres-ready**: `DATABASE_URL` free Postgres-এ বসাইলেই account restart-এও থাকবে
  (নিচে Neon setup)। Migration নিজে নিজে নতুন column যোগ করে, পুরানো data থাকে।
- Consent/LIVE/REC, fake-email block, OTP (OTP_ENABLED=1) — সব safeguard আগের মতোই।

### Free TURN setup (mobile data-তে video পাকা করতে)
1. metered.ca → free signup (card লাগে না) → "Open Relay" / TURN credentials নিন।
2. Render → camlink-pro → Environment-এ বসান:
   `TURN_URL=turn:openrelay.metered.ca:80,turn:openrelay.metered.ca:443,turns:openrelay.metered.ca:443`
   `TURN_USERNAME=<metered username>`, `TURN_CREDENTIAL=<metered credential>`
   (নিজের credential ব্যবহার করুন; public demo credential production-এ না।)
3. Save → redeploy। `/health`-এ `"turn_configured": true` দেখলেই হইছে।
   বিকল্প: নিজের server-এ coturn (docker-compose profile আছে)।

### Free Postgres setup (account যেন মুছে না যায়)
1. neon.tech → free signup → project বানান → connection string copy করুন
   (`postgresql://...sslmode=require` আকারে)।
2. Render → camlink-pro → Environment → `DATABASE_URL` = ওই string → Save।
3. Redeploy-এর পর `/health`-এ `"db": "postgresql"` দেখলেই হইছে।
   পুরানো SQLite account আসবে না — একবার নতুন করে register করতে হবে, তারপর থেকে থাকবে।

## v1.1.0 নতুন / What's new
- সুন্দর app-এর মতো design (owner + guest), বাংলা/English toggle (মনে রাখে)
- Video recording: owner consented session record করে download করতে পারে (MediaRecorder,
  webm/mp4); record চালু হলে guest-এর screen-এ ⏺ REC দেখা যায় — গোপনে record হয় না
- In-call chat (WebSocket, দুই পাশেই)
- Guest: সামনে/পিছনে camera বদলানো + torch/flash (browser/camera support করলে)
- Location OpenStreetMap embed map-এ owner dashboard-এ + বড় map link
- Invite expiry বেছে নেওয়া যায় (10/30/60/180/1440 মিনিট, default 10)
- Guest join করলে owner-এর browser notification + শব্দ (permission দিলে)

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
- Live: https://addamela.onrender.com (Render free plan — কিছুক্ষণ না চালালে ঘুমিয়ে যায়,
  প্রথম খুলতে ~১ মিনিট লাগতে পারে; SQLite data redeploy/restart-এ reset হতে পারে)।
- সব free/open-source, কোনো paid API/card লাগে না। Server/domain আপনার নিজের খরচ হতে পারে।


## v1.1.2 fixes
- Owner page element-id conflicts (history/status/name) fixed; history/status/name now work.
- Video autoplay muted + Unmute button (iPhone blocks unmuted autoplay).
- Invite expiry no longer kills a live session; only unused invites expire.
- Rate-limit/audit use real client IP behind Render proxy; invite links forced https on onrender.com.
- WS reconnect no longer duplicates/loops after stop; XSS escaping added.

## TURN (if video fails on mobile data but works on Wi-Fi)
STUN-only cannot cross some mobile NATs. Free option without card: create a free account at https://www.metered.ca/tools/openrelay/ (Open Relay, free tier) or self-host coturn (docker-compose profile included). Then set Render env vars TURN_URL (comma-separated turn:/turns: urls), TURN_USERNAME, TURN_CREDENTIAL and redeploy. No paid plan needed for the app itself.


## v1.2.0 — Admin panel
- `/admin` page + `GET /api/admin/overview`, protected by `ADMIN_KEY` env var
  (constant-time compare, rate limited). Shows total users, user list
  (name, email, registered date, last login, sessions per user),
  active/recent sessions, and audit summary.
- Passwords are stored only as hashes and are NEVER shown in the admin panel.
- Render: service → Environment → add `ADMIN_KEY` = a long random secret →
  Save (redeploys). Then open `https://addamela.onrender.com/admin` and
  enter that key. Without `ADMIN_KEY` set, the admin API returns 503.
- Note: Render free SQLite resets on redeploy/restart, so the user list
  only shows users registered since the last restart.

## v1.2.1 — Easy admin

`/admin` now opens with the site owner's normal login (email from `ADMIN_EMAIL` env, default the owner's Gmail): login/register on the home page with that email, then open `/admin` — no key to copy. `ADMIN_KEY` still works as a fallback under "Admin key দিয়ে ঢুকুন" on the page. Other accounts get 403. Passwords are still hashed and never shown.

## v1.2.2 — Login/admin loading fix

Root cause: owner had registered/logged in with a non-admin email and there was no logout/switch-account button, so `/admin` always failed; login/admin fetches also had no timeout or loading message while the free Render server wakes (~1 min), so it looked stuck; HTML had no cache headers so iPhone could serve a stale page; and the permission checkbox selector was wrong (`#permsBoxBox`) so invite creation sent no permissions. Fixes: Logout/অন্য account + 👑 Admin button and logged-in email shown, admin page names the current account and offers one-tap logout to login with the admin Gmail, 75s fetch timeout with clear Bangla waiting/error messages, buttons disabled while loading, stale token cleared on 401 (owner + admin), `Cache-Control: no-store` on all HTML pages, Bangla auth errors, email lower-cased client-side, permission selector fixed.

## v1.3.0 — Persistent login (login once, stay logged in)

- JWT now lasts **30 days** (was 12 hours). Owner + admin pages auto-restore
  the saved login from `localStorage` on load — no re-login every visit.
- Saved login is cleared **only on a confirmed 401**. Network errors,
  timeouts and server 5xx (e.g. free Render waking up) keep the login and
  show a retry message instead of logging you out.
- Email + name are remembered and prefilled; the login form uses
  `autocomplete="username" / "current-password" / "new-password"` so iPhone
  offers to save the password in iCloud Keychain.
- PWA manifest (`/manifest.webmanifest`) + icon + Apple home-screen meta:
  "Add to Home Screen" installs আড্ডামেলা as an app whose storage (saved
  login) persists.
- `GET /api/me` session check returns the logged-in owner (401 if not).

### ⚠️ Honest limit — accounts vs. login persistence
The 30-day login only survives while the **account** survives. Render's free
plan uses SQLite on ephemeral disk: **every redeploy/restart wipes the
database and all registered accounts**, so the saved token then gets a real
401 and you must register again. To truly persist accounts for free, point
`DATABASE_URL` at an external free Postgres (e.g. a free Neon.tech database:
create project → copy connection string → set Render env `DATABASE_URL` to
`postgresql://...` → redeploy; no card needed on Neon's free tier). The app
already supports Postgres via SQLAlchemy — no code change required.

## v1.4.0 — Real email only + email OTP verification

- **Fake email blocked** at register AND login (server-side, owner page
  mirrors a quick check): strict format, disposable domains
  (tempmail/guerrillamail/mailinator/10minutemail/yopmail/throwaway/…),
  fake domains (example.com/test.com/…), blocked TLDs (.test/.invalid/…),
  obviously fake local parts (test/fake/asdf/qwerty/abc123/aaaa…), and a
  DNS MX check for unknown domains (dnspython, socket fallback;
  fail-open on DNS timeout, fail-closed on NXDOMAIN/no-MX;
  `EMAIL_DNS_CHECK=0` disables). Error: "আসল email দাও".
- **Email OTP**: register sends a 6-digit OTP by email (SMTP env below).
  OTP is stored only as a keyed HMAC hash, expires in **10 minutes**,
  max **5 attempts**, resend cooldown **60 seconds**
  (`POST /api/auth/verify-otp`, `POST /api/auth/resend-otp`).
  Account is **inactive until verified**; login before verification
  returns 403 with `otp_required` and the UI shows the OTP step +
  resend button (simple Bangla).
- **SMTP setup (required for registration)**: Render → camlink-pro →
  Environment → set `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`,
  `SMTP_USER=<your gmail>`, `SMTP_PASS=<Gmail App Password>`,
  `SMTP_FROM=<your gmail>` → Save (redeploys). Until then register
  returns a clear Bangla 503 "OTP mail setup এখনো হয়নি" — no fake send,
  OTP never appears in any API response. `OTP_TEST_MODE=1` exists only
  for automated tests (returns `test_otp`); **never set it in production**.
- Existing accounts from before OTP stay verified (migration).

## v1.4.1 — OTP mail fix for Render free (HTTPS API, not SMTP)

**Problem:** live register returned 502 "OTP mail পাঠানো যায়নি" because
Render's free plan blocks outbound SMTP ports 587/465 — Gmail SMTP can
never work there. **Fix:** OTP mail now goes over HTTPS first
(`app/mailer.py`, stdlib `urllib`, no new dependency), SMTP is only a
fallback for hosts that allow it. Provider order: Resend → Brevo → SMTP.
Admin overview (`/api/admin/overview`) now shows `mail_provider` +
`mail_configured` (name/bool only, never secrets) so you can check the
setup. Gmail App Passwords pasted with spaces are auto-cleaned.

### Free Resend setup (recommended, ~2 minutes, no card)
1. https://resend.com → Sign up (free plan) with your Gmail.
2. Left menu **API Keys** → **Create API Key** → copy the key (`re_...`).
3. Render → **camlink-pro** service → **Environment** → add
   `RESEND_API_KEY` = that key → **Save Changes** (redeploys).
4. Register on the site with **your own Gmail** — OTP should arrive.

> ⚠️ **Honest limit:** without a verified domain, Resend's default sender
> `onboarding@resend.dev` only delivers to the **Resend account owner's
> own email**. Other people's OTPs will fail until you either verify a
> domain in Resend (Domains → Add Domain, then set
> `MAIL_FROM=আড্ডামেলা <otp@your-domain>`) or use Brevo below.

### Brevo alternative (free, sends to anyone after sender verification)
1. https://www.brevo.com → sign up (free, no card).
2. **Senders & IP / Senders** → add + verify your Gmail as a sender
   (click the link in the verification email Brevo sends you).
3. **SMTP & API → API Keys** → create a key.
4. Render Environment: `BREVO_API_KEY` = that key,
   `MAIL_FROM` = your verified sender Gmail → Save (redeploys).
   (If both keys are set, Resend is tried first — set only one.)

> v3.4.1: SEO — Bangla+English meta/OG/Twitter, canonical, hreflang bn/en, JSON-LD WebApplication, robots.txt, sitemap.xml, gzip. Google indexing takes days-weeks; submit sitemap in Google Search Console.
