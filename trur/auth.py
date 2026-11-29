"""The player cookie and user lookup (docs/architecture.md §2, S2).

The cookie carries a random token; the database stores only its SHA-256, so a leaked database
can't be replayed as cookies. Nicknames are unique by their folded form, so FIoMo can't pose as
FloMo (S8).
"""

import hashlib
import hmac
import re
import secrets
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from trur.db import iso
from trur.errors import ApiError

COOKIE = "trur_token"
COOKIE_MAX_AGE = 400 * 86400  # 400 days, so closing the browser doesn't lose the player

# 3–16 characters; spaces only inside, and never two in a row (checked separately).
_NICKNAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9 _-]{1,14}[A-Za-z0-9_-]")


_FOLD = str.maketrans("i10", "llo")

# Blocklist words this short match only a whole part of the nickname, never inside one: substring
# matching would refuse Cassandra, Titus and Cucumber (owner, 2026-10-11).
SHORT_WORD = 4
# Except these, which hide in few real words: FuckYou and BigDick are refused, at the cost of
# Dickens and Scunthorpe (owner, 2026-10-11). They only apply while they are on the blocklist.
ANYWHERE = frozenset({"fuck", "shit", "cunt", "porn", "slut", "twat", "wank", "jizz", "dick"})


def fold_nickname(nick: str) -> str:
    """lower(); 'i', '1' → 'l'; '0' → 'o'. FIoMo, F1oMo, Fl0M0 and FLOMO all fold to "flomo"."""
    return nick.lower().translate(_FOLD)


_ANYWHERE_FOLDED = frozenset(fold_nickname(w) for w in ANYWHERE)


def load_blocklist(data_dir: Path) -> frozenset[str]:
    """data/blocklist.txt, folded like nicknames. Blank lines and # comments are ignored."""
    text = (data_dir / "blocklist.txt").read_text(encoding="utf-8")
    lines = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return frozenset(fold_nickname(line) for line in lines if line)


def _blocked(nick: str, blocklist: frozenset[str]) -> bool:
    """Long words and ANYWHERE words match anywhere in the folded nickname with separators removed. Other
    short words match the whole of it, or one part between separators: a_s_s and ass_king are blocked,
    Cassandra isn't."""
    parts = re.split(r"[ _-]+", fold_nickname(nick))
    squashed = "".join(parts)
    if blocklist & {squashed, *parts}:
        return True
    return any(word in squashed for word in blocklist if len(word) > SHORT_WORD or word in _ANYWHERE_FOLDED)


def check_nickname(nick: str, blocklist: frozenset[str]) -> str:
    if not _NICKNAME.fullmatch(nick) or "  " in nick:
        raise ApiError(
            422, "invalid_nickname",
            "Use 3 to 16 letters, digits, spaces, _ or -, with no space at the start or end and no double spaces.",
        )
    if _blocked(nick, blocklist):
        raise ApiError(422, "nickname_not_allowed", "That nickname isn't allowed. Please pick another one.")
    return nick


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(conn: sqlite3.Connection, nickname: str, now: datetime) -> str:
    """Store a new player and return their cookie token (256 random bits). 409 if the nickname is taken."""
    token = secrets.token_urlsafe(32)
    try:
        conn.execute(
            "INSERT INTO users (id, token_hash, nickname, nickname_key, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), hash_token(token), nickname, fold_nickname(nickname), iso(now)),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "nickname_taken", "That nickname is already taken.") from None
    return token


def user_for_token(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    """The player a cookie token belongs to: the token from registering, or one from a recovery."""
    if not token:
        return None
    hashed = hash_token(token)
    return conn.execute(
        "SELECT id, nickname, nickname_key FROM users WHERE token_hash = ?"
        " UNION ALL"
        " SELECT u.id, u.nickname, u.nickname_key FROM user_tokens t JOIN users u ON u.id = t.user_id"
        " WHERE t.token_hash = ? LIMIT 1",
        (hashed, hashed),
    ).fetchone()


# --- the recovery code (todo B1): a player's way back after a lost cookie, or onto a second device ---
#
# Four made-up words of the shape consonant-vowel-consonant-vowel, such as "lodi-banu-kefa-tumo": easy to
# write down, and 80² words to the fourth is about 2^50 codes. That is far out of reach through the
# rate-limited route, but too few to store as a plain SHA-256 like the 256-bit cookie token: a leaked
# database could be searched. So the code is stored as scrypt(code, per-player salt), and recovering
# takes the nickname as well, which names the row to check.

_CONSONANTS = "bdfghjklmnprstvz"
_VOWELS = "aeiou"
RECOVERY_WORDS = 4
_CODE_WORD = re.compile(r"[a-z]+")
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1  # about 16 MB and some tens of milliseconds per try
_NO_SALT = bytes(16)  # for nicknames without a code: the same work is done, and the answer is the same
MAX_TOKENS = 10       # recovered browsers per player; the oldest token goes first


def new_recovery_code(blocklist: frozenset[str]) -> str:
    words: list[str] = []
    while len(words) < RECOVERY_WORDS:
        word = "".join(secrets.choice(_CONSONANTS) + secrets.choice(_VOWELS) for _ in range(2))
        if fold_nickname(word) not in blocklist:  # a made-up word can still land on a real, rude one
            words.append(word)
    return "-".join(words)


def normalize_code(raw: str) -> str:
    """Lower case, the words joined by "-", whatever stood between them: "Lodi banu  KEFA_tumo" works too."""
    return "-".join(_CODE_WORD.findall(raw.lower()))


def _code_hash(code: str, salt: bytes) -> str:
    return hashlib.scrypt(code.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32).hex()


def set_recovery_code(conn: sqlite3.Connection, user_id: str, blocklist: frozenset[str]) -> str:
    """Make a new code for the player, replacing any old one, and return it. Only its hash is stored."""
    code = new_recovery_code(blocklist)
    salt = secrets.token_bytes(16)
    conn.execute(
        "UPDATE users SET recovery_salt = ?, recovery_hash = ? WHERE id = ?", (salt.hex(), _code_hash(code, salt), user_id)
    )
    return code


def recover(conn: sqlite3.Connection, nickname: str, code: str, now: datetime) -> tuple[str, str] | None:
    """A new cookie token and the nickname as stored, for a nickname and its code; else None.

    An unknown nickname, a player without a code and a wrong code all cost one scrypt and return None,
    so neither the answer nor the time taken tells them apart.
    """
    row = conn.execute(
        "SELECT id, nickname, recovery_salt, recovery_hash FROM users WHERE nickname_key = ?", (fold_nickname(nickname),)
    ).fetchone()
    has_code = row is not None and row["recovery_hash"] is not None
    attempt = _code_hash(normalize_code(code), bytes.fromhex(row["recovery_salt"]) if has_code else _NO_SALT)
    if not has_code or not hmac.compare_digest(attempt, row["recovery_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO user_tokens (token_hash, user_id, created_at) VALUES (?, ?, ?)", (hash_token(token), row["id"], iso(now))
    )
    conn.execute(  # keep the newest MAX_TOKENS, so one leaked code can't fill the table
        "DELETE FROM user_tokens WHERE user_id = ? AND token_hash NOT IN"
        " (SELECT token_hash FROM user_tokens WHERE user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?)",
        (row["id"], row["id"], MAX_TOKENS),
    )
    return token, row["nickname"]
