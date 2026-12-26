"""Accounts, sessions and role checks. Standard library only (hashlib.scrypt)."""
from datetime import timedelta
from secrets import token_urlsafe
from uuid import uuid4
import hashlib
import hmac
import json

from db.conn import DS, now, session, stamp

ROLES = ("analyst", "dispatcher", "admin")
SESSION_HOURS = 12
SCRYPT = dict(n=2 ** 14, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


class AuthError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def hash_password(password, salt=None):
    salt = salt or token_urlsafe(16)
    digest = hashlib.scrypt(password.encode("utf8"), salt=salt.encode("utf8"), **SCRYPT)
    return digest.hex(), salt


def verify_password(password, pw_hash, salt):
    digest, _ = hash_password(password, salt)
    return hmac.compare_digest(digest, pw_hash)


def create_user(db, name, password, role, must_change=1):
    if role not in ROLES:
        raise ValueError("未知角色")
    pw_hash, salt = hash_password(password)
    db.execute("INSERT INTO users VALUES(?,?,?,?,?,?)",
               (uuid4().hex, name, role, pw_hash, salt, must_change))


def login(db, name, password):
    row = db.execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
    if row is None or not verify_password(password, row["pw_hash"], row["salt"]):
        raise AuthError(401, "用户名或密码错误")
    token = token_urlsafe(24)
    db.execute("INSERT INTO sessions VALUES(?,?,?,?)",
               (token, row["id"], stamp(), stamp(now() + timedelta(hours=SESSION_HOURS))))
    return token, dict(row)


def logout(db, token):
    db.execute("DELETE FROM sessions WHERE token=?", (token,))


def current_user(db, token):
    """Return the signed-in user row, or None for anonymous access."""
    if not token:
        return None
    row = db.execute("""SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
        WHERE s.token=? AND s.expires_at>?""", (token, stamp())).fetchone()
    return dict(row) if row else None


def require(user, *roles):
    if user is None:
        raise AuthError(401, "需要登录")
    if roles and user["role"] not in roles:
        raise AuthError(403, "权限不足：需要 " + "/".join(roles))


def change_password(db, user, old, new, confirm):
    if not verify_password(old, user["pw_hash"], user["salt"]):
        raise AuthError(400, "原密码错误")
    if new != confirm:
        raise AuthError(400, "两次输入不一致")
    if len(new) < 8:
        raise AuthError(400, "新密码至少 8 位")
    pw_hash, salt = hash_password(new)
    db.execute("UPDATE users SET pw_hash=?,salt=?,must_change=0 WHERE id=?",
               (pw_hash, salt, user["id"]))


def notify(db, user_id, kind, payload):
    if not user_id:
        return
    db.execute("INSERT INTO notifications VALUES(?,?,?,?,0,?)",
               (uuid4().hex, user_id, kind, json.dumps(payload, ensure_ascii=False), stamp()))


def owner_user(db, owner):
    """Resolve a beat code or explicit user name to a user id."""
    if not owner:
        return None
    row = db.execute("SELECT id FROM users WHERE name=? OR id=?", (owner, owner)).fetchone()
    return row["id"] if row else None


def seed_users(db):
    for name, password, role in (("admin", "admin123", "admin"),
                                 ("disp1", "disp123", "dispatcher"),
                                 ("analyst", "ana123", "analyst")):
        if db.execute("SELECT 1 FROM users WHERE name=?", (name,)).fetchone() is None:
            create_user(db, name, password, role)
