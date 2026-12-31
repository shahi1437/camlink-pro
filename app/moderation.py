"""Text safety (v4.1.0): one verdict for every sentence people send.

check(text) returns None (fine) or a Verdict. Text is first normalised, so
"f u c k", "s3x", "চুউউদ" and hidden zero-width letters are read as words.
Nothing here is stored; a blocked message never reaches the other person.
"""
import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Verdict:
    kind: str      # abuse|sexual|threat|underage
    strikes: int   # 3 = out at once
    message: str


ABUSE = Verdict("abuse", 1, "🚫 পাঠানো হয়নি: গালি বা অপমান করা যাবে না")
SEXUAL = Verdict("sexual", 1, "🚫 পাঠানো হয়নি: যৌন কথাবার্তা এখানে নিষেধ")
THREAT = Verdict("threat", 3, "⛔ হুমকি বা blackmail: chat বন্ধ, প্রমাণ admin-এর কাছে গেছে")
UNDERAGE = Verdict("underage", 3, "⛔ এই site শুধু ১৮+ মানুষের জন্য")

# Python's \b breaks inside Bangla words (vowel signs are not \w).
_L, _R = r"(?<![\w\u0980-\u09ff])", r"(?![\w\u0980-\u09ff])"


# য়/ড়/ঢ় typed as one letter or as letter + nukta must read the same
_NUKTA = (("\u09af\u09bc", "\u09df"), ("\u09a1\u09bc", "\u09dc"), ("\u09a2\u09bc", "\u09dd"))


def _joined(t: str) -> str:
    for split, joined in _NUKTA:
        t = t.replace(split, joined)
    return t


def _words(*parts: str) -> re.Pattern:
    """Whole words; a trailing * lets the word go on ("fuck*")."""
    alts = [p[:-1] + r"[\w\u0980-\u09ff]*" if p.endswith("*") else p for p in parts]
    return re.compile(_joined(_L + "(?:" + "|".join(alts) + ")" + _R), re.I)


_ABUSE = _words(
    "মাদারচ[োু]দ*", "মাদারচোত*", "বা[ইহ]?নচ[োু][দত]*", "ব[েহ]+নচোদ*", "বোকাচোদা*", "খানক[িী]*", "মাগ[িী](?:র|রা|টা)?",
    "বেশ্যা*", "চ[ুো]দ(?!্যু)*", "হারামজাদ*", "হারামি*", "শুয়োর*", "শুওর*", "কুত্তার ?বাচ্চা*",
    "বাল(?:ের|ডা)?", "পোঁ?দ ?মার*", "মরে যা", "গলায় দড়ি দে",
    "ma+da+r ?cho+[dt]*", "motherfuck*", "ba+(?:i|h)?n ?cho+[dt]*", "b[ae]+hen ?cho+d*", "boka ?cho+da*",
    "khan?ki*", "ma+gi(?:r|ra|ta)?", "be+shs?h?a+(?:r|ra)?", "chudi*", "chuda*", "chudte*", "chudbo*", "choda*", "chodi*", "chodon*",
    "haramjad*", "haram[iy]", "shuor(?:er)?", "kutt?ar ba+c+h?a*", "po+d ?mar*",
    "fu+c?k*", "fa?ck*", "bi+tch*", "whor*", "slut*", "cunt*", "asshole*", "bastard*", "dickhead*", "faggot*", "retard(?:ed)?",
    "kill (?:yourself|urself)", "kys", "go die", "more ja")
_SEXUAL = _words(
    "সে+ক্স*", "যৌন*", "গুদ(?:ে|ের)?", "ভোদা*", "ধোন(?:টা|ের|ে)?", "নুনু*", "উলঙ্গ*", "ল্যাং?টা*", "নগ্ন*", "পর্ন*", "হস্তমৈথুন*",
    "ধর্ষণ*", "স্তন*", "দুদু?(?:টা)?", "দুধ (?:দেখা|টিপ|চুষ|খাব তোমার)*", "(?:কাপড়|জামা|ব্রা|প্যান্টি) ?খো?ল*",
    "se+x+*", "s3x*", "secs", "nu+d(?:e|es|ity)", "po+rn*", "x{3,}", "boo+b*", "tits?", "ni+ple*", "di+cks?", "co+cks?", "pus+(?:y|ies)",
    "peni+s*", "vagina*", "blow ?job*", "hand ?job*", "masturbat*", "horny*", "orgasm*", "rap(?:e|ed|ist)", "naked",
    "(?:bh|v)o+da(?:r|y)?", "gu+d mar*", "dhon(?:er|ta)", "nunu*", "lengta*", "langta*", "dho+rsho?n*",
    "(?:du+dh?|dudu) (?:dekha|tip|chus)*", "(?:kapo+r|jama|bra|panty) ?kh[ou]l*")
_THREAT = re.compile(_joined(
    r"(?:ভাইরাল|ফাঁস|লিক|viral|fash|phas|leak)\s*(?:করে|কইরা|kore|koira|kre)?\s*"
    r"(?:করব|করবো|করমু|দেব|দেবো|দিব|দিবো|দিমু|korbo|korum|kormu|debo|dibo|dimu)" + _R +
    r"|(?:মেরে|মাইরা|খুন করে|mere|maira|khun kore)\s*(?:ফেলব|ফেলবো|ফালামু|felbo|falamu)" + _R +
    r"|(?:খুন|khun)\s*(?:করব|করবো|করমু|korbo|kormu|korum)" + _R +
    r"|\bi(?:'ll| will) (?:kill you|leak your|rape you)"), re.I)
_AGE = r"(?:9|1[0-7])"
_UNDERAGE = re.compile(_joined(
    r"(?:আমার বয়স|amar (?:boyosh?|bois|age)|my age is|my age)\s*(?:holo|hocche|হলো|হচ্ছে|:)?\s*" + _AGE + r"(?!\d)"
    r"|" + _L + r"(?:আমি|ami|i am|i'm|im)\s*(?:মাত্র|matro|only|just)?\s*" + _AGE +
    r"\s*(?:বছরের|বছর বয়সী|bochorer|years? old|yrs? old|y/?o)" + _R), re.I)

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_LEET = str.maketrans({"@": "a", "$": "s", "0": "o", "1": "i", "3": "e", "!": "i", "*": "", "|": "i"})
_HIDDEN = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad\ufe0f]")


def normalize(text: str) -> str:
    t = _HIDDEN.sub("", unicodedata.normalize("NFKC", text or "")).lower().translate(_BN_DIGITS)
    return re.sub(r"\s+", " ", _joined(t))


def _variants(t: str):
    yield t
    squeezed = re.sub(r"(.)\1{2,}", r"\1", t)               # fuuuuck -> fuck
    yield squeezed
    yield re.sub(r"[a-z@$0134!*|]+", lambda m: m[0].translate(_LEET)
                 if re.search(r"[a-z]", m[0]) else m[0], squeezed)   # s3x, f@ck
    # single letters pulled apart: "f u c k", "s.e.x", "চু দা"
    yield re.sub(r"(?<![\w\u0980-\u09ff])(?:[a-z][\s.\-_,*]+){2,}[a-z](?![\w\u0980-\u09ff])",
                 lambda m: re.sub(r"[^a-z]", "", m[0]), squeezed)
    yield re.sub(r"(?<=[\w\u0980-\u09ff])[.\-_*]+(?=[\w\u0980-\u09ff])", "", squeezed)


def check(text: str) -> Verdict | None:
    t = normalize(text)
    if _UNDERAGE.search(t):
        return UNDERAGE
    if _THREAT.search(t):
        return THREAT
    for v in _variants(t):
        if _SEXUAL.search(v):
            return SEXUAL
        if _ABUSE.search(v):
            return ABUSE
    return None


# ---------------- phone numbers written as words ----------------
_NUM = {w: str(i) for i, ws in enumerate((
    "zero shunno শূন্য জিরো", "one ek এক ওয়ান", "two dui দুই টু", "three tin তিন থ্রি",
    "four char চার ফোর", "five pach panch পাঁচ ফাইভ", "six choy chhoy ছয় সিক্স",
    "seven sat shat সাত সেভেন", "eight at aat আট এইট", "nine noy নয় নাইন")) for w in ws.split()}
_NUM = {normalize(k): v for k, v in _NUM.items()}


def spells_number(text: str) -> bool:
    """"zero one seven one two ...": seven or more digits in a row."""
    run = 0
    for w in re.split(r"[\s,.\-]+", normalize(text)):
        run = run + 1 if w in _NUM else run + len(w) if w.isdigit() else 0
        if run >= 7:
            return True
    return False
