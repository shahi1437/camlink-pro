"""Two-player play inside a chat (v4.0.0): the train ride, secret missions,
half-clue mysteries, dialect duel, masks and the 30-day envelope.
State lives in `me.shared`, one dict both partners point at."""
import random
import re
import time
import unicodedata

STATION_GAP = 120      # seconds between stations
FOG_SECONDS = 30
FINAL_SECONDS = 60     # "get off together?" is asked this long before the end

ROUTES = [
    ("ঢাকা", "কক্সবাজার", ["কমলাপুর", "ভৈরব", "কুমিল্লা", "ফেনী", "চট্টগ্রাম", "কক্সবাজার"], "sea"),
    ("ঢাকা", "সিলেট", ["কমলাপুর", "ভৈরব", "শায়েস্তাগঞ্জ", "শ্রীমঙ্গল", "কুলাউড়া", "সিলেট"], "hill"),
    ("ঢাকা", "রাজশাহী", ["কমলাপুর", "জয়দেবপুর", "টাঙ্গাইল", "সিরাজগঞ্জ", "ঈশ্বরদী", "রাজশাহী"], "field"),
    ("ঢাকা", "পঞ্চগড়", ["কমলাপুর", "টাঙ্গাইল", "নাটোর", "সান্তাহার", "দিনাজপুর", "পঞ্চগড়"], "snow"),
]
CHAI_QUESTIONS = [
    "এই ট্রেনটা যেখানে খুশি থামতে পারলে কোথায় নামতেন?",
    "ছোটবেলায় ট্রেনের জানালা দিয়ে কী খুঁজতেন?",
    "পাশের সিটে কাকে বসাতে চাইতেন, যে এখন আর পাশে নেই?",
    "ব্যাগে একটা জিনিস নেওয়া যাবে, কী নেবেন?",
    "কোন কথাটা কাউকে বলা হয়নি, অথচ বলা দরকার ছিল?",
    "আজকের দিনটার একটা নাম দিলে কী দিতেন?",
    "কোন গন্ধটা পেলে বাড়ির কথা মনে পড়ে?",
    "শেষ কবে কেউ আপনাকে অবাক করেছে?",
    "এমন কী পারেন, যেটা কেউ জানে না?",
    "১০ বছর আগের নিজেকে এক লাইনে কী বলতেন?",
]
HAWKER_DARES = [
    "ঝালমুড়িওয়ালার মতো করে নিজেকে বিক্রি করুন, এক লাইনে 🌶️",
    "শুধু ৩টা emoji দিয়ে নিজের জীবনকাহিনি বলুন",
    "যে গানটা এখন মাথায় ঘুরছে, তার এক লাইন লিখুন 🎵",
    "নিজের এলাকার ভাষায় একটা কথা লিখুন, partner মানে ধরবে",
    "Partner-কে একটা মজার উপাধি দিন (ভদ্র হতে হবে 😄)",
]

# ---------------- secret missions ----------------
MISSIONS = {
    "বৃষ্টি": ["বৃষ্টি", "bristi", "brishti", "rain"],
    "বিরিয়ানি": ["বিরিয়ানি", "বিরিয়ানি", "biriyani", "biryani", "biriani"],
    "সমুদ্র": ["সমুদ্র", "somudro", "shomudro", "sea"],
    "ঘুম": ["ঘুম", "ghum", "sleep"],
    "ক্রিকেট": ["ক্রিকেট", "cricket"],
    "বিয়ে": ["বিয়ে", "বিয়ে", "biye", "biya", "wedding"],
    "ভূত": ["ভূত", "ভুত", "bhut", "vut", "voot", "ghost"],
    "ইলিশ": ["ইলিশ", "ilish", "elish"],
    "পরীক্ষা": ["পরীক্ষা", "porikkha", "porikha", "exam"],
    "টাকা": ["টাকা", "taka", "money"],
    "বিড়াল": ["বিড়াল", "বিড়াল", "biral", "cat"],
    "চাঁদ": ["চাঁদ", "chad", "chand", "moon"],
}


def says(text: str, target: str) -> bool:
    def norm(t):  # য় can be one code point or two
        return unicodedata.normalize("NFC", t).lower()
    text = norm(text or "")
    return any(re.search(r"(?<!\w)" + re.escape(norm(w)) + (r"(?![a-z])" if w.isascii() else ""), text)
               for w in MISSIONS[target])


# ---------------- half-clue mysteries: neither side can solve alone ----------------
MYSTERIES = [
    {"q": "নাড়ু চুরি করল কে?", "options": ["রাতুল", "মিতু", "সুমন", "নীলা"], "answer": 2,
     "clues": ["চোর চশমা পরে না। রাতুল আর মিতু চশমা পরে।", "চোর একজন ছেলে। মিতু আর নীলা মেয়ে।"]},
    {"q": "সিন্দুকের code কত?", "options": ["২৬৪", "২৪৬", "৪৬২", "২৪৮"], "answer": 0,
     "clues": ["প্রথম অঙ্ক ২, আর তিনটা অঙ্কের যোগফল ১২।", "শেষ অঙ্কটা মাঝেরটার চেয়ে ছোট।"]},
    {"q": "অচেনা মানুষটা এসেছিল কী বারে?", "options": ["শনি", "সোম", "বুধ", "শুক্র"], "answer": 2,
     "clues": ["সেদিন অফিস খোলা ছিল। শুক্র-শনি অফিস বন্ধ থাকে।",
               "রবিবারে শুরু হওয়া সপ্তাহে মঙ্গলবার পার হওয়ার পর সে আসে।"]},
    {"q": "রহস্যময় যাত্রী কোন আসনে ছিল? (বাঁ থেকে ডানে ক খ গ ঘ)",
     "options": ["ক", "খ", "গ", "ঘ"], "answer": 2,
     "clues": ["সে একদম কিনারার আসনে বসেনি।", "তার বাঁ পাশে অন্তত দুইটা আসন ছিল।"]},
    {"q": "কোন চায়ে চিঠিটা লুকানো ছিল?", "options": ["দুধ চা", "রং চা", "লেবু চা", "মাল্টা চা"], "answer": 2,
     "clues": ["চায়ে দুধ ছিল না, আর রং চা সেদিন শেষ হয়ে গিয়েছিল।",
               "চায়ের দাম ২০ টাকার কম। দুধ ১৫, রং ১০, লেবু ১৫, মাল্টা ৩০ টাকা।"]},
    {"q": "নামহীন চিঠিটা এসেছে কোন জেলা থেকে?",
     "options": ["সিলেট", "রাজশাহী", "কক্সবাজার", "চট্টগ্রাম"], "answer": 3,
     "clues": ["জেলাটায় সমুদ্র আছে।", "জেলার শহরটা একটা বিভাগীয় শহর।"]},
    {"q": "নিখোঁজ গায়কের বয়স কত?", "options": ["১৮", "২১", "২৪", "২৭"], "answer": 2,
     "clues": ["বয়সটা জোড় সংখ্যা।", "বয়স ২০-এর বেশি, কিন্তু ২৫-এর কম।"]},
    {"q": "চাবিটা কোন ড্রয়ারে?", "options": ["লাল", "নীল", "সবুজ", "হলুদ"], "answer": 3,
     "clues": ["লাল বা নীল ড্রয়ারে চাবি নেই।", "সবুজ ড্রয়ার খালি, আর লালটায় শুধু পুরনো ছবি।"]},
]

# ---------------- dialect ----------------
REGIONS = {"chattogram": "চাটগাঁইয়া", "sylhet": "সিলেটি", "noakhali": "নোয়াখাইল্লা",
           "barishal": "বরিশাইল্লা", "rangpur": "রংপুরিয়া", "mymensingh": "ময়মনসিংহ",
           "rajshahi": "রাজশাহী", "khulna": "খুলনা", "dhaka": "ঢাকাইয়া"}
DIALECT_SEED = [
    ("আঁই", "chattogram", "আমি"), ("গম", "chattogram", "ভালো"),
    ("হডে", "chattogram", "কোথায়"), ("বেগ্গুন", "chattogram", "সবাই"),
    ("ফুরি", "sylhet", "মেয়ে"), ("কিতা", "sylhet", "কী"), ("হকল", "sylhet", "সবাই"),
    ("দামান", "sylhet", "বর / জামাই"), ("মাত", "sylhet", "কথা"),
    ("হোলা", "noakhali", "ছেলে"), ("হানি", "noakhali", "পানি"), ("হাঁচা", "noakhali", "সত্যি"),
    ("মুই", "barishal", "আমি"), ("মোরা", "barishal", "আমরা"), ("হেইয়া", "barishal", "সেটা"),
    ("কোনঠে", "rangpur", "কোথায়"), ("ছাওয়া", "rangpur", "বাচ্চা"), ("এলা", "rangpur", "এখন"),
]


def dialect_question(pool: list, picked: tuple | None = None) -> dict:
    word, region, meaning = picked or random.choice(pool)
    wrong = sorted({m for _w, _r, m in pool if m != meaning})
    options = random.sample(wrong, 3) + [meaning]
    random.shuffle(options)
    return {"word": word, "region": REGIONS.get(region, region), "options": options,
            "answer": options.index(meaning)}


# ---------------- the ride ----------------
def new_ride() -> dict:
    a, b, stations, scene = random.choice(ROUTES)
    return {"from": a, "to": b, "stations": stations, "scene": scene,
            "started": time.time(), "n": 0, "final": 0.0, "exit": {}}


def ride_public(ride: dict) -> dict:
    return {k: ride[k] for k in ("from", "to", "stations", "scene")} | {"gap": STATION_GAP}


def station_index(n: int) -> int:
    """0..5 out, then back again if the pair keeps extending the ride."""
    n %= 10
    return n if n <= 5 else 10 - n


async def tick_ride(a, b, send):
    """Called every second while the pair is chatting."""
    ride = a.shared.get("ride")
    if not ride:
        return
    t = time.time()
    n = int((t - ride["started"]) // STATION_GAP)
    if n > ride["n"]:
        ride["n"] = n
        idx, kind = station_index(n), n % 5
        out = {"type": "station", "index": idx, "name": ride["stations"][idx], "event": ""}
        if kind == 2 and not a.video_consent and t > a.silent_until:
            a.silent_until = b.silent_until = t + FOG_SECONDS
            out.update(event="fog", seconds=FOG_SECONDS)
        elif kind == 3:
            out.update(event="hawker", text=random.choice(HAWKER_DARES))
        elif kind in (1, 4):
            out.update(event="chai", text=random.choice(CHAI_QUESTIONS))
        for u in (a, b):
            await send(u, out)
    if a.adda_deadline - t <= FINAL_SECONDS and ride["final"] != a.adda_deadline:
        ride["final"], ride["exit"] = a.adda_deadline, {}
        for u in (a, b):
            await send(u, {"type": "exit_ask"})


def ride_together(a, b) -> bool:
    votes = (a.shared.get("ride") or {}).get("exit", {})
    return bool(votes.get(a.conn_id) and votes.get(b.conn_id))


# ---------------- chat text hook ----------------
async def on_chat(me, partner, text, send):
    missions = me.shared.get("missions", {})
    mine, theirs = missions.get(me.conn_id), missions.get(partner.conn_id)
    if mine and not mine["done"] and says(text, mine["word"]):
        mine["done"] = "failed"  # said it yourself: too obvious
        await send(me, {"type": "mission_end", "result": "self", "word": mine["word"]})
    if theirs and not theirs["done"] and says(text, theirs["word"]):
        theirs["done"] = "won"
        await send(partner, {"type": "mission_end", "result": "won", "word": theirs["word"]})
        await send(me, {"type": "mission_end", "result": "tricked", "word": theirs["word"]})


# ---------------- websocket messages ----------------
async def handle(me, partner, msg, send, filtered) -> bool:
    """True when the message belonged to this module."""
    kind, sh = msg.get("type"), me.shared
    both = (me, partner)
    if kind == "exit_vote":
        ride = sh.get("ride")
        if ride and ride["final"]:
            ride["exit"][me.conn_id] = msg.get("together") is True
            await send(me, {"type": "exit_saved"})  # never reveal it to the partner
    elif kind == "mission_new":
        missions = sh.setdefault("missions", {})
        mine = missions.get(me.conn_id)
        if not mine or mine["done"]:
            used = {m["word"] for m in missions.values()}
            word = random.choice([w for w in MISSIONS if w not in used])
            missions[me.conn_id] = mine = {"word": word, "done": "", "guessed": False}
        await send(me, {"type": "mission", "word": mine["word"]})
        if partner.conn_id not in missions:
            await send(partner, {"type": "mission_hint"})
    elif kind == "mission_guess":
        theirs = sh.get("missions", {}).get(partner.conn_id)
        if not theirs or theirs["done"]:
            await send(me, {"type": "mission_none"})
        elif msg.get("word") is None:
            options = theirs.setdefault("options", random.sample(
                [w for w in MISSIONS if w != theirs["word"]], 3) + [theirs["word"]])
            random.shuffle(options)
            await send(me, {"type": "mission_options", "options": options})
        elif not theirs["guessed"]:
            theirs["guessed"] = True
            right = msg.get("word") == theirs["word"]
            if right:
                theirs["done"] = "caught"
                await send(partner, {"type": "mission_end", "result": "caught", "word": theirs["word"]})
            await send(me, {"type": "mission_guessed", "right": right})
        else:
            await send(me, {"type": "mission_guessed", "right": None})
    elif kind == "mystery_start":
        case = sh.get("mystery")
        if not case or len(case["answers"]) == 2:
            seen = sh.setdefault("mysteries_seen", [])
            fresh = [i for i in range(len(MYSTERIES)) if i not in seen] or list(range(len(MYSTERIES)))
            i = random.choice(fresh)
            seen.append(i)
            sh["mystery"] = {"i": i, "answers": {}, "order": random.sample([0, 1], 2)}
            for u, half in zip(both, sh["mystery"]["order"]):
                await send(u, {"type": "mystery", "q": MYSTERIES[i]["q"],
                               "options": MYSTERIES[i]["options"], "clue": MYSTERIES[i]["clues"][half]})
    elif kind == "mystery_answer":
        case, pick = sh.get("mystery"), msg.get("pick")
        if case and type(pick) is int and 0 <= pick <= 3 and me.conn_id not in case["answers"]:
            case["answers"][me.conn_id] = pick
            if len(case["answers"]) < 2:
                await send(me, {"type": "mystery_wait"})
            else:
                m = MYSTERIES[case["i"]]
                solved = all(v == m["answer"] for v in case["answers"].values())
                for u in both:
                    await send(u, {"type": "mystery_result", "solved": solved,
                                   "answer": m["options"][m["answer"]], "clues": m["clues"]})
    elif kind == "dialect_start":
        duel = sh.get("dialect")
        if not duel or len(duel["answers"]) == 2:
            from .social import new_dialect_question
            q = new_dialect_question()
            sh["dialect"] = {"q": q, "answers": {}}
            for u in both:
                await send(u, {"type": "dialect", "word": q["word"], "region": q["region"],
                               "options": q["options"]})
    elif kind == "dialect_answer":
        duel, pick = sh.get("dialect"), msg.get("pick")
        if duel and type(pick) is int and 0 <= pick <= 3 and me.conn_id not in duel["answers"]:
            duel["answers"][me.conn_id] = pick
            if len(duel["answers"]) == 2:
                right = duel["q"]["answer"]
                for u, o in (both, both[::-1]):
                    await send(u, {"type": "dialect_result", "answer": duel["q"]["options"][right],
                                   "me": duel["answers"][u.conn_id] == right,
                                   "partner": duel["answers"][o.conn_id] == right})
            else:
                await send(me, {"type": "dialect_wait"})
    elif kind == "mask_vote":
        mask = sh.setdefault("mask", {"level": 0, "votes": set()})
        if mask["level"] < 4:
            mask["votes"].add(me.conn_id)
            if len(mask["votes"]) < 2:
                await send(me, {"type": "mask_wait"})
                await send(partner, {"type": "mask_ask", "next": mask["level"] + 1})
                return True
            mask["votes"] = set()
            mask["level"] += 1
            from .stranger import start_call
            if mask["level"] >= 3 and (me.video_banned or partner.video_banned):
                mask["level"] = 2
                for u in both:
                    await send(u, {"type": "video_banned"})
                return True
            for u, o in (both, both[::-1]):
                await send(u, {"type": "mask", "level": mask["level"], "mood": o.mood,
                               "campus": o.campus,
                               "district": o.district if mask["level"] >= 2 else ""})
            # both just voted for exactly this step, so it is mutual consent
            if mask["level"] == 3 and not (me.video_consent and partner.video_consent):
                await start_call(me, partner, "audio")
            elif mask["level"] == 4:
                if not (me.video_consent and partner.video_consent):
                    await start_call(me, partner, "video")
                else:
                    for u in both:
                        await send(u, {"type": "cam_start"})
    elif kind == "envelope_write":
        text = str(msg.get("text", "")).strip()[:300]
        if len(text) < 2:
            return True
        if filtered(text):
            await send(me, {"type": "filtered", "message": "এই লেখাটা খামে দেওয়া যাবে না"})
            return True
        env = sh.setdefault("envelope", {})
        env[me.conn_id] = text
        if len(env) == 2:
            from .social import seal_envelope
            code = seal_envelope(list(env.values()))
            sh.pop("envelope")
            for u in both:
                await send(u, {"type": "envelope_sealed", "code": code})
        else:
            await send(me, {"type": "envelope_wait"})
            await send(partner, {"type": "envelope_ask"})
    else:
        return False
    return True
