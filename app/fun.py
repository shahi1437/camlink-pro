"""Fun layer (v3.5.0): daily poll, vibe match, tic-tac-toe.

Nothing here is simulated: poll percentages are real votes only, and the
two-player games are decided on the server so neither side can cheat.
"""
import random
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from .db import SessionLocal
from .models import DailyVote, now
from .ratelimit import rate_limit
from .security import hash_token

router = APIRouter(tags=["fun"])

POLLS = [
    ("বিরিয়ানিতে আলু?", "🥔 থাকতেই হবে", "🙅 একদম না"),
    ("চায়ে কোনটা?", "🥛 দুধ চা", "🍋 রং চা"),
    ("Message seen করে reply না দেওয়া…", "😤 অপরাধ", "😌 স্বাভাবিক"),
    ("ছুটির দিনে?", "🛏️ সারাদিন ঘুম", "🎒 ঘুরতে যাওয়া"),
    ("ভাতের সাথে?", "🐟 মাছ", "🍗 মাংস"),
    ("বৃষ্টির দিনে?", "🍲 খিচুড়ি", "🍢 সিঙাড়া-চা"),
    ("প্রেম আগে, না career আগে?", "❤️ প্রেম", "💼 Career"),
    ("বন্ধুর ধার দেওয়া টাকা…", "📞 চেয়ে নিই", "🥲 ভুলে যাই"),
    ("কোনটা বেশি টানে?", "⛰️ পাহাড়", "🌊 সমুদ্র"),
    ("Voice call নাকি text?", "📞 Call", "💬 Text"),
    ("ফুচকা কেমন চাই?", "🌶️ আগুন ঝাল", "🍋 টক বেশি"),
    ("সকালের মানুষ, নাকি রাতের?", "🌅 সকাল", "🌙 রাত"),
    ("পুরনো বন্ধু হঠাৎ message দিলে?", "🥰 খুশি", "🤨 টাকা চাইবে"),
    ("সিনেমা কোথায় জমে?", "🍿 হলে", "🛋️ বাসায়"),
]

VIBE_SIZE = 5
VIBE_QUESTIONS = [
    ("☕ চা", "🥤 কফি"), ("⛰️ পাহাড়", "🌊 সমুদ্র"), ("🌙 রাত জাগা", "🌅 ভোরে ওঠা"),
    ("🎧 গান", "🎬 সিনেমা"), ("🏙️ শহর", "🌾 গ্রাম"), ("🐱 বিড়াল", "🐶 কুকুর"),
    ("🌧️ বৃষ্টি", "☀️ রোদ"), ("📞 Call", "💬 Text"), ("🧠 যুক্তি", "❤️ মন"),
    ("🎉 ভিড়", "🧘 একা থাকা"), ("🌶️ ঝাল", "🍮 মিষ্টি"), ("📅 Plan করে", "🎲 হুট করে"),
    ("📚 বই", "🎮 Game"), ("🕰️ অতীতে যাব", "🚀 ভবিষ্যতে যাব"),
]
TTT_LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8),
             (0, 4, 8), (2, 4, 6)]


# ---------------- daily poll ----------------
def _today():
    return (now() + timedelta(hours=6)).date()  # Dhaka day


def _poll_view(db, anon_hash: str) -> dict:
    day = _today()
    question, a, b = POLLS[day.toordinal() % len(POLLS)]
    mine = db.get(DailyVote, (day.isoformat(), anon_hash)) if anon_hash else None
    out = {"day": day.isoformat(), "question": question, "options": [a, b],
           "voted": mine.choice if mine else None}
    if mine:  # results only after voting, so nobody is influenced
        counts = dict(db.query(DailyVote.choice, func.count())
                      .filter(DailyVote.day == day.isoformat())
                      .group_by(DailyVote.choice).all())
        total = sum(counts.values())
        first = round(counts.get(0, 0) * 100 / total)
        out.update(total=total, percents=[first, 100 - first])
    return out


def _anon_hash(anon_id: str) -> str:
    anon_id = (anon_id or "").strip()
    # separate namespace: votes cannot be joined to chat trust/ban rows
    return hash_token("poll:" + anon_id) if anon_id else ""


class PollIn(BaseModel):
    anon_id: str = Field(default="", max_length=64)
    choice: int | None = Field(default=None, ge=0, le=1)


@router.post("/api/fun/poll")
def daily_poll(body: PollIn, request: Request):
    """No choice = just read today's poll. With a choice = vote once."""
    rate_limit(request, "poll", 60)
    anon_hash = _anon_hash(body.anon_id)
    db = SessionLocal()
    try:
        if body.choice is not None:
            if not anon_hash:
                raise HTTPException(422, "আবার চেষ্টা করুন")
            rate_limit(request, "poll-vote", 20, 3600)
            day = _today()
            if not db.get(DailyVote, (day.isoformat(), anon_hash)):
                db.query(DailyVote).filter(
                    DailyVote.day < (day - timedelta(days=30)).isoformat()).delete()
                db.add(DailyVote(day=day.isoformat(), anon_hash=anon_hash,
                                 choice=body.choice))
                try:
                    db.commit()
                except IntegrityError:  # double tap: first vote stays
                    db.rollback()
        return _poll_view(db, anon_hash)
    finally:
        db.close()


# ---------------- vibe match (5 this-or-that, answers hidden until both done) ----------------
def vibe_new() -> dict:
    return {"questions": random.sample(VIBE_QUESTIONS, VIBE_SIZE), "answers": {}}


def vibe_clean(raw) -> list | None:
    if isinstance(raw, list) and len(raw) == VIBE_SIZE and \
            all(type(x) is int and x in (0, 1) for x in raw):
        return raw
    return None


def vibe_result(vibe: dict, me: str, other: str) -> dict:
    mine, theirs = vibe["answers"][me], vibe["answers"][other]
    rows = [{"me": q[m], "partner": q[t], "same": m == t}
            for q, m, t in zip(vibe["questions"], mine, theirs)]
    return {"type": "vibe_result", "rows": rows,
            "score": sum(r["same"] for r in rows) * 100 // VIBE_SIZE}


# ---------------- tic-tac-toe ----------------
def ttt_new(first: str, second: str) -> dict:
    return {"board": [""] * 9, "x": first, "o": second, "turn": first,
            "winner": "", "line": [], "over": False}


def ttt_move(game: dict, who: str, cell) -> bool:
    if game["over"] or game["turn"] != who or type(cell) is not int or \
            not 0 <= cell <= 8 or game["board"][cell]:
        return False
    mark = "X" if who == game["x"] else "O"
    board = game["board"]
    board[cell] = mark
    for line in TTT_LINES:
        if all(board[i] == mark for i in line):
            game.update(winner=who, line=list(line), over=True)
    if all(board):
        game["over"] = True
    game["turn"] = game["o"] if who == game["x"] else game["x"]
    return True


def ttt_view(game: dict, who: str) -> dict:
    result = ""
    if game["over"]:
        result = "draw" if not game["winner"] else \
            "win" if game["winner"] == who else "lose"
    return {"type": "ttt", "board": game["board"], "line": game["line"],
            "you": "X" if who == game["x"] else "O",
            "your_turn": not game["over"] and game["turn"] == who,
            "result": result}
