"""Block fake / disposable emails at register + login.

Server-side is the authority; the owner page mirrors a quick subset.
Error message is always the same simple Bangla: "আসল email দাও".
DNS MX check: dnspython if installed, else socket fallback.
Fail-open on DNS timeout/errors (never lock out a real user because
DNS hiccuped), fail-closed only on NXDOMAIN / no MX record.
Disable with EMAIL_DNS_CHECK=0 (tests).
"""
import os, re, socket

FAKE_MSG = "আসল email দাও — fake/temporary email চলবে না / Please use a real email address"

# well-known real providers: skip DNS (fast, no false negatives)
KNOWN_GOOD = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "ymail.com",
    "outlook.com", "hotmail.com", "live.com", "msn.com", "icloud.com",
    "me.com", "mac.com", "proton.me", "protonmail.com", "aol.com",
    "zoho.com", "gmx.com", "mail.com", "yandex.com", "qq.com", "163.com",
    "diu.edu.bd",
}

DISPOSABLE_DOMAINS = {
    "tempmail.com", "temp-mail.org", "temp-mail.com", "tempmail.net",
    "guerrillamail.com", "guerrillamail.net", "guerrillamail.org",
    "guerrillamail.biz", "guerrillamail.de", "sharklasers.com",
    "mailinator.com", "mailinator.net", "mailinator.org",
    "10minutemail.com", "10minutemail.net", "10minutemail.org",
    "yopmail.com", "yopmail.net", "yopmail.fr",
    "throwawaymail.com", "throwaway.email", "getnada.com", "nada.email",
    "maildrop.cc", "mailnesia.com", "trashmail.com", "trashmail.net",
    "fakeinbox.com", "fakemail.net", "dispostable.com", "mailcatch.com",
    "mintemail.com", "mohmal.com", "emailondeck.com", "tempinbox.com",
    "burnermail.io", "inboxkitten.com", "mail.tm", "1secmail.com",
    "1secmail.net", "1secmail.org", "vjuum.com", "laafd.com",
    "moakt.com", "moakt.cc", "tmail.ws", "dropmail.me", "mail7.io",
    "anonbox.net", "spamgourmet.com", "mytemp.email", "tempr.email",
    "discard.email", "discardmail.com", "spambog.com", "getairmail.com",
    "filzmail.com", "incognitomail.org", "mailexpire.com", "mailforspam.com",
    "safetymail.info", "spambox.us", "tempemail.com", "temporaryemail.net",
    "tmpmail.org", "tmpmail.net", "wegwerfmail.de", "zeroe.ml",
    "binkmail.com", "bobmail.info", "chammy.info", "devnullmail.com",
    "e4ward.com", "emailias.com", "gishpuppy.com", "haltospam.com",
    "inboxalias.com", "jetable.org", "kasmail.com", "mailin8r.com",
    "mailshell.com", "mailzilla.com", "neverbox.com", "nomail.xl.cx",
    "pookmail.com", "proxymail.eu", "rcpt.at", "sneakemail.com",
    "spam.la", "spamavert.com", "spamex.com", "spamfree24.org",
    "spamhole.com", "spaml.com", "spamspot.com", "spamthisplease.com",
    "suremail.info", "thisisnotmyrealemail.com", "wh4f.org",
    "wuzupmail.net", "xagloo.com", "zippymail.info",
}

# substrings that mark a disposable/fake domain even on new variants
DISPOSABLE_KEYWORDS = (
    "tempmail", "temp-mail", "tempemail", "temporarymail", "temporaryemail",
    "guerrillamail", "mailinator", "10minutemail", "10minmail", "yopmail",
    "throwaway", "trashmail", "fakeinbox", "fakemail", "disposablemail",
    "burnermail", "spamgourmet", "maildrop", "getnada", "sharklasers",
    "inboxkitten", "1secmail", "moakt", "dropmail", "anonbox",
    "discardmail", "spambox", "tmpmail", "wegwerfmail", "mintemail",
    "mohmal", "emailondeck", "tempinbox", "mailcatch", "mailnesia",
    "dispostable", "mytemp", "tempr.", "spamfree", "spamhole",
)

FAKE_DOMAINS = {
    "example.com", "example.net", "example.org", "example.edu",
    "test.com", "test.net", "test.org", "testing.com", "domain.com",
    "email.com", "mail.com.example", "yourmail.com", "youremail.com",
    "yourdomain.com", "mysite.com", "website.com", "sample.com",
    "demo.com", "fake.com", "fakeemail.com", "asdf.com", "abc.com",
    "xyz.com", "localhost", "invalid.com", "none.com", "noemail.com",
    "nomail.com", "placeholder.com", "company.com",
}
BLOCKED_TLDS = {"test", "example", "invalid", "localhost", "local",
                "internal", "onion", "home", "lan", "corp", "fake"}

FAKE_LOCALS = {
    "test", "tests", "testing", "test123", "test1234", "testuser",
    "fake", "fake123", "fakeuser", "dummy", "sample", "demo", "demouser",
    "asdf", "asdf123", "asdfgh", "asdfghjkl", "qwerty", "qwerty123",
    "abc123", "abcd1234", "xyz", "xyz123", "user", "username",
    "yourname", "yourmail", "youremail", "your-email", "name", "email",
    "mail", "nobody", "noone", "unknown", "anonymous", "anon",
    "temp", "tempmail", "temporary", "throwaway", "trash", "spam",
    "123456", "12345678", "123456789", "111111", "000000", "password",
    "letmein", "admin123", "root123", "guest123", "random", "whatever",
    "blah", "blahblah", "foo", "foobar", "bar", "baz", "lorem",
}
_LOCAL_RE = re.compile(r"^[a-z0-9!#$%&'*+/=?^_`{|}~.-]+$")
_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
_mx_cache: dict[str, bool] = {}


def _mx_ok(domain: str) -> bool:
    """True = domain can receive mail (or DNS unsure -> fail-open).
    False only on NXDOMAIN / definitively no MX."""
    if domain in _mx_cache:
        return _mx_cache[domain]
    result = True
    try:
        import dns.resolver, dns.exception  # dnspython, if installed
        resolver = dns.resolver.Resolver()
        resolver.timeout = 3
        resolver.lifetime = 3
        try:
            answers = resolver.resolve(domain, "MX")
            result = len(answers) > 0
        except dns.resolver.NXDOMAIN:
            result = False
        except dns.resolver.NoAnswer:
            result = False  # domain exists but no mail server
        except Exception:
            result = True  # timeout / no nameserver -> fail-open
    except ImportError:
        # fallback: does the domain resolve at all? (A/AAAA, not MX)
        try:
            socket.setdefaulttimeout(3)
            socket.getaddrinfo(domain, None)
            result = True
        except socket.gaierror as e:
            # EAI_NONAME = no such domain -> fake; other errors fail-open
            result = e.errno not in (getattr(socket, "EAI_NONAME", -2),)
        except Exception:
            result = True
    _mx_cache[domain] = result
    return result


def dns_check_enabled() -> bool:
    return os.environ.get("EMAIL_DNS_CHECK", "1").strip().lower() not in ("0", "off", "false", "no")


def validate_email(email: str, dns_check: bool | None = None) -> str:
    """Return normalized email or raise ValueError(FAKE_MSG)."""
    e = (email or "").strip().lower()
    def bad():
        raise ValueError(FAKE_MSG)
    if not e or len(e) > 254 or e.count("@") != 1:
        bad()
    local, domain = e.split("@")
    if not (1 <= len(local) <= 64) or not _LOCAL_RE.match(local):
        bad()
    if local.startswith(".") or local.endswith(".") or ".." in local:
        bad()
    labels = domain.split(".")
    if len(labels) < 2 or len(domain) > 253:
        bad()
    if any(not _LABEL_RE.match(l) or len(l) > 63 for l in labels):
        bad()
    tld = labels[-1]
    if len(tld) < 2 or not tld.isalpha() or tld in BLOCKED_TLDS:
        bad()
    # fake / disposable domain (exact or any subdomain of it)
    for i in range(len(labels) - 1):
        suffix = ".".join(labels[i:])
        if suffix in DISPOSABLE_DOMAINS or suffix in FAKE_DOMAINS:
            bad()
    if any(k in domain for k in DISPOSABLE_KEYWORDS):
        bad()
    # obviously fake local part (exact / keyboard mash / repeated char)
    base = re.split(r"[.+_-]", local)[0]
    strong = {"test", "testing", "fake", "dummy", "asdf", "qwerty", "tempmail"}
    if local in FAKE_LOCALS or base in strong:
        bad()
    if re.fullmatch(r"(.)\1{2,}", local):  # aaaa@, 1111@
        bad()
    if re.fullmatch(r"(asdf|qwer|zxcv|1234|abcd|xyz)+[0-9]*", local):
        bad()
    # DNS MX check for unknown domains
    if dns_check is None:
        dns_check = dns_check_enabled()
    if dns_check and domain not in KNOWN_GOOD and not _mx_ok(domain):
        bad()
    return e
