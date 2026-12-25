import hashlib
import os
import re
import secrets
import time
from typing import Literal

from .core import (
    FACTORY,
    MARKETS,
    TRADERS,
    Id,
    Note,
    Text,
    Work,
    action,
    audit,
    check,
    conflict,
    dump,
    require,
    uid,
)

Role = Literal["owner", "seller", "approve", "dispatch"]
Market = Literal["Ozon", "Wildberries"]
Flag = Literal["distribute", "demand", "cost"]
TTL = 12 * 3600
TEMP = 48 * 3600


def digest(value):
    return hashlib.sha256(
        value if isinstance(value, bytes) else value.encode()
    ).hexdigest()


def policy():
    text = os.getenv("URUSOV_CONSENT", "").strip()
    return text, digest(text) if text else ""


def login_name(value):
    check(
        isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._-]{3,48}", value),
        "Логин от 3 до 48 знаков латиницей",
    )
    return value.lower()


def password_hash(password, salt=None):
    check(
        isinstance(password, str)
        and 12 <= len(password) <= 128
        and len(password.strip()) >= 12,
        "Пароль от 12 до 128 символов",
    )
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=2**16,
        r=8,
        p=2,
        maxmem=128 * 1024**2,
    )
    return salt + ":" + key.hex()


def matches(password, stored):
    return secrets.compare_digest(password_hash(password, stored.split(":")[0]), stored)


def bootstrap(db, login, password):
    conflict(
        not db.execute("SELECT 1 FROM users").fetchone(), "Первый кабинет уже настроен"
    )
    ident = uid()
    db.execute(
        "INSERT INTO users(id,login,password,role,profile,shops) VALUES(?,?,?,'lead',?,'{}')",
        (ident, login_name(login), password_hash(password), dump({"name": "Таулан"})),
    )
    audit(db, ident, int(time.time()), "bootstrap", ident)


def session(db, ident, now):
    token = secrets.token_urlsafe(36)
    db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), ident, now + TTL))
    return token


def authenticate(db, data, ip, now):
    check(set(data) == {"login", "password"})
    login = login_name(data["login"])
    password = data["password"]
    check(isinstance(password, str) and len(password) <= 128)
    db.execute("DELETE FROM failures WHERE stamp<?", (now - 900,))
    for key, limit in [(digest(login), 8), ("ip" + digest(ip), 50)]:
        require(
            db.execute(
                "SELECT count(*) FROM failures WHERE subject=?", (key,)
            ).fetchone()[0]
            < limit,
            "Слишком много попыток. Повтори через 15 минут",
            429,
        )
    row = db.execute("SELECT * FROM users WHERE login=?", (login,)).fetchone()
    valid = matches(
        password if len(password.strip()) >= 12 else "invalid-passphrase",
        row["password"] if row else "00" * 16 + ":" + "00" * 64,
    )
    if not (
        valid
        and len(password.strip()) >= 12
        and row
        and row["enabled"]
        and (not row["expires"] or row["expires"] > now)
    ):
        db.executemany(
            "INSERT INTO failures VALUES(?,?)",
            [(digest(login), now), ("ip" + digest(ip), now)],
        )
        return None
    db.execute("DELETE FROM failures WHERE subject=?", (digest(login),))
    audit(db, row["id"], now, "login")
    return session(db, row["id"], now)


def current(db, token, now):
    row = db.execute(
        """SELECT id FROM sessions JOIN users ON users.id=sessions.uid
  WHERE digest=? AND sessions.expires>? AND enabled AND (users.expires IS NULL OR users.expires>?)""",
        (digest(token), now, now),
    ).fetchone()
    require(row, "Войди в кабинет", 401)
    return Work(db, row[0], now)


def setup_needed(w):
    return w.u["temporary"] or w.u["consent"] != policy()[1]


def setup(w, data):
    _text, rev = policy()
    check(set(data) == {"name", "surname", "phone", "shops", "password", "consent"})
    check(data["consent"] == rev, "Проверь согласие")
    for key in ("name", "surname"):
        v = data[key]
        check(
            isinstance(v, str) and 1 <= len(v.strip()) <= 60 and v.strip()[0].isalpha(),
            "Проверь имя и фамилию",
        )
    check(
        isinstance(data["phone"], str) and re.fullmatch(r"\+?\d{10,15}", data["phone"]),
        "Введи телефон с кодом страны без пробелов",
    )
    shops = data["shops"]
    check(
        isinstance(shops, dict)
        and set(shops) == set(w.u["shops"])
        and all(
            isinstance(v, str) and 0 < len(v.strip()) <= 80 for v in shops.values()
        ),
        "Нужны названия подключённых магазинов",
    )
    profile = {k: data[k].strip() for k in ("name", "surname", "phone")}
    old = w.db.execute("SELECT password FROM users WHERE id=?", (w.me,)).fetchone()[0]
    new = old
    if w.u["temporary"]:
        new = password_hash(data["password"])
        check(not matches(data["password"], old), "Задай новый пароль")
    w.db.execute(
        "UPDATE users SET password=?,temporary=0,expires=NULL,profile=?,shops=?,consent=? WHERE id=?",
        (new, dump(profile), dump(shops), rev, w.me),
    )
    w.db.execute("DELETE FROM sessions WHERE uid=?", (w.me,))
    audit(w.db, w.me, w.now, "setup", w.me, {"consent": rev})
    return session(w.db, w.me, w.now)


def temporary(w):
    temp = secrets.token_urlsafe(15)
    w.secret = temp
    return password_hash(temp)


@action
def invite(
    w: Work,
    login: Text,
    role: Role,
    shops: dict[Market, str],
    name: Note = "",
    surname: Note = "",
    phone: Note = "",
):
    require(w.lead)
    login = login_name(login)
    check(
        (role != "seller" or shops)
        and (role not in FACTORY or not shops)
        and all(len(s) <= 80 for s in shops.values()),
        "Проверь площадки и роль",
    )
    check(max(len(name), len(surname)) <= 60 and len(phone) <= 16)
    conflict(
        not w.db.execute("SELECT 1 FROM users WHERE login=?", (login,)).fetchone(),
        "Логин уже занят",
    )
    ident = uid()
    w.db.execute(
        "INSERT INTO users(id,login,password,role,profile,shops,expires) VALUES (?,?,?,?,?,?,?)",
        (
            ident,
            login,
            temporary(w),
            role,
            dump(dict(name=name, surname=surname, phone=phone)),
            dump(shops),
            w.now + TEMP,
        ),
    )
    w.details = dict(role=role, markets=list(shops))
    return ident


@action
def access(w: Work, target: Id, enabled: bool, flags: list[Flag]):
    require(w.lead and target in w.people and w.me != target)
    p = w.people[target]
    check(not flags or p["role"] in TRADERS)
    w.db.execute(
        "UPDATE users SET enabled=?,flags=? WHERE id=?",
        (enabled, dump(sorted(set(flags))), target),
    )
    if not enabled:
        w.db.execute("DELETE FROM sessions WHERE uid=?", (target,))
    w.details = dict(enabled=enabled, flags=flags, previous=p["flags"])
    return target


@action
def reset(w: Work, target: Id):
    require(w.lead and w.me != target)
    p = w.member(target)
    w.db.execute(
        "UPDATE users SET password=?,temporary=1,expires=? WHERE id=?",
        (temporary(w), w.now + TEMP, target),
    )
    w.db.execute("DELETE FROM sessions WHERE uid=?", (target,))
    w.db.execute("DELETE FROM failures WHERE subject=?", (digest(p["login"]),))
    return target


@action
def revoke_sessions(w: Work):
    w.db.execute("DELETE FROM sessions WHERE uid=?", (w.me,))
    return w.me


@action
def share(w: Work, kind: Literal["stock", "free"], everyone: bool, viewers: list[Id]):
    require(w.trader)
    for v in viewers:
        w.member(v, TRADERS)
    obj = next(
        (
            x
            for x in w.of("grant").values()
            if x["owner"] == w.me and x["scope"] == kind
        ),
        None,
    )
    if obj is None:
        obj = w.get("grant", w.new("grant", owner=w.me, scope=kind))
    obj.update(everyone=everyone, viewers=sorted(set(viewers)))
    w.details = dict(scope=kind, everyone=everyone, viewers=viewers)
    return obj["id"]


def shared(w, owner, scope):
    return (
        w.trader
        and w.people[owner]["enabled"]
        and any(
            g["owner"] == owner
            and g["scope"] == scope
            and (g["everyone"] or w.me in g["viewers"])
            for g in w.of("grant").values()
        )
    )


def room_allowed(w, r):
    return w.lead or (
        w.trader
        and r["market"] in w.u["shops"]
        and (not r["members"] or w.me in r["members"])
    )


@action
def room(w: Work, market: Market, title: Text, members: list[Id]):
    w.shop(w.me, market)
    for key in members:
        w.shop(key, market)
    return w.new(
        "room",
        market=market,
        title=title,
        members=sorted(set([w.me, *members])) if members else [],
    )


@action
def post(w: Work, channel: str, body: Note):
    check(body)
    if channel in MARKETS:
        require(w.lead or channel in w.u["shops"])
    else:
        r = w.get("room", channel)
        require(room_allowed(w, r) and not (w.lead and r["members"]))
    return w.new("message", channel=channel, author=w.me, body=body)


@action
def feedback(w: Work, body: Note, target: Id | None = None):
    check(body)
    if target:
        require(w.lead)
        w.member(target)
    return w.new("feedback", author=w.me, target=target or w.me, body=body)
