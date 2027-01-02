import hashlib
import re
import secrets
import time
import unicodedata
from typing import Literal

from . import shop_names
from .contracts import Market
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
Flag = Literal["distribute", "demand", "cost"]
TTL = 12 * 3600
TEMP = 48 * 3600


def digest(value):
    return hashlib.sha256(
        value if isinstance(value, bytes) else value.encode()
    ).hexdigest()


# Activation governs personal sign-in only. Existing SQLite states and
# one-time credential transitions stay compatible with legacy readers.
INVITED, RECOVERY, ACTIVATING, RESETTING = 1, 2, 3, 4
ACTIVE = 0


def login_name(value, *, legacy=False):
    check(isinstance(value, str))
    name = unicodedata.normalize("NFC", value)
    folded = name.casefold()
    check(
        (3 if legacy else 6) <= len(name) <= 48
        and len(folded) <= 48
        and all(
            c in "0123456789._-"
            or (
                c.isalpha()
                and unicodedata.name(c, "").startswith(("CYRILLIC ", "LATIN "))
            )
            for c in name + folded
        ),
        "Логин от 6 до 48 знаков. Кириллица, латиница, цифры, точка, дефис или подчёркивание",
    )
    return folded


def password_hash(password, salt=None):
    check(
        isinstance(password, str) and 6 <= len(password) <= 128,
        "Пароль от 6 до 128 символов",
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
    check(
        isinstance(password, str) and len(password.strip()) >= 12,
        "Первичный пароль от 12 символов",
    )
    ident = uid()
    now = int(time.time())
    db.execute(
        "INSERT INTO users(id,login,password,role,profile,shops,expires) VALUES(?,?,?,'lead',?,'{}',?)",
        (
            ident,
            login_name(login),
            password_hash(password),
            dump({}),
            now + TEMP,
        ),
    )
    audit(db, ident, now, "bootstrap", ident)


def reissue_owner(db, password):
    # Local console only, never reset an activated leader.
    row = db.execute("SELECT id,temporary FROM users WHERE role='lead'").fetchone()
    require(
        row and row["temporary"] in (INVITED, ACTIVATING),
        "Нет незавершённой активации руководителя",
    )
    check(len(password.strip()) >= 12, "Первичный пароль от 12 символов")
    now = int(time.time())
    db.execute(
        "UPDATE users SET password=?,temporary=?,expires=? WHERE id=?",
        (password_hash(password), INVITED, now + TEMP, row["id"]),
    )
    db.execute("DELETE FROM sessions WHERE uid=?", (row["id"],))
    audit(db, row["id"], now, "reissue_owner")


def session(db, ident, now):
    token = secrets.token_urlsafe(36)
    db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), ident, now + TTL))
    return token


def verify(db, row, login, password, ip, now):
    # Both login and in-session reauthentication must commit failed attempts.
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
    valid = matches(
        password if len(password) >= 6 else "invalid-passphrase",
        row["password"] if row else "00" * 16 + ":" + "00" * 64,
    )
    if not (
        valid
        and len(password) >= 6
        and row
        and row["enabled"]
        and row["temporary"] in (ACTIVE, INVITED, RECOVERY)
        and (not row["expires"] or row["expires"] > now)
    ):
        db.executemany(
            "INSERT INTO failures VALUES(?,?)",
            [(digest(login), now), ("ip" + digest(ip), now)],
        )
        return False
    db.execute("DELETE FROM failures WHERE subject=?", (digest(login),))
    return True


def authenticate(db, data, ip, now):
    check(set(data) == {"login", "password"})
    login = login_name(data["login"], legacy=True)
    row = db.execute("SELECT * FROM users WHERE login=?", (login,)).fetchone()
    if not verify(db, row, login, data["password"], ip, now):
        return None
    if row["temporary"]:
        # Old releases used temporary=1 for both invitations and resets.
        previous = db.execute(
            "SELECT 1 FROM journal WHERE uid=? AND action='setup' LIMIT 1", (row["id"],)
        ).fetchone()
        state = RESETTING if row["temporary"] == RECOVERY or previous else ACTIVATING
        db.execute("UPDATE users SET temporary=? WHERE id=?", (state, row["id"]))
        db.execute("DELETE FROM sessions WHERE uid=?", (row["id"],))
    audit(db, row["id"], now, "login")
    return session(db, row["id"], now)


def current(db, token, now):
    row = db.execute(
        """SELECT id,temporary FROM sessions JOIN users ON users.id=sessions.uid
  WHERE digest=? AND sessions.expires>? AND enabled AND (users.expires IS NULL OR users.expires>?)""",
        (digest(token), now, now),
    ).fetchone()
    require(
        row and row["temporary"] in (ACTIVE, ACTIVATING, RESETTING),
        "Войди в кабинет",
        401,
    )
    return Work(db, row[0], now)


def setup_needed(w):
    return w.u["temporary"] != ACTIVE


def personal_login(w, value):
    login = login_name(value)
    if setup_needed(w):
        check(
            login != login_name(w.u["login"], legacy=True),
            "Укажи личный логин вместо временного",
        )
    else:
        check(value != w.u["login"], "Укажи новый логин")
    conflict(
        not w.db.execute(
            "SELECT 1 FROM users WHERE login=? AND id<>?", (login, w.me)
        ).fetchone(),
        "Логин уже занят",
    )
    return login


def personal_password(w, data):
    password = data["password"]
    check(
        isinstance(password, str)
        and re.fullmatch(r"[!-~]{6,128}", password) is not None,
        "Пароль: 6–128 знаков, только латинские буквы, цифры и спецсимволы без пробелов",
    )
    check(password == data["repeat"], "Пароли не совпадают")
    old = w.db.execute("SELECT password FROM users WHERE id=?", (w.me,)).fetchone()[0]
    check(not matches(password, old), "Задай другой пароль")
    return password_hash(password)


def rotate(w, action):
    w.db.execute("DELETE FROM sessions WHERE uid=?", (w.me,))
    audit(w.db, w.me, w.now, action, w.me)
    return session(w.db, w.me, w.now)


def contact(data):
    fields = ("name", "surname", "phone", "patronymic", "email")
    check(all(isinstance(data.get(k, ""), str) for k in fields))
    profile = {k: data.get(k, "").strip() for k in fields}
    for key in ("name", "surname", "patronymic"):
        v = profile[key]
        if key == "patronymic" and not v:
            continue
        check(
            1 <= len(v) <= 60 and v[0].isalpha() and v.isprintable(),
            "Проверь имя, фамилию и отчество",
        )
    phone = re.sub(r"[ ()-]", "", profile["phone"])
    check(re.fullmatch(r"\+?[0-9]{10,15}", phone), "Введи телефон с кодом страны")
    profile["phone"] = phone
    email = profile["email"]
    check(
        not email
        or (
            len(email) <= 254
            and re.fullmatch(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+", email)
        ),
        "Проверь email",
    )
    return profile


def setup(w, data):
    if w.u["temporary"] == RESETTING:
        check(set(data) == {"password", "repeat"})
        w.db.execute(
            "UPDATE users SET password=?,temporary=0,expires=NULL WHERE id=?",
            (personal_password(w, data), w.me),
        )
        return rotate(w, "password_recovered")
    require(w.u["temporary"] == ACTIVATING)
    required = {"login", "name", "surname", "phone", "password", "repeat"}
    check(required <= data.keys() <= required | {"patronymic", "email"})
    login = personal_login(w, data["login"])
    profile = dict(w.u["profile"])
    profile.update(contact(data))
    profile["loginDisplay"] = data["login"]
    w.db.execute(
        "UPDATE users SET login=?,password=?,temporary=0,expires=NULL,profile=? WHERE id=?",
        (login, personal_password(w, data), dump(profile), w.me),
    )
    return rotate(w, "setup")


def credentials(w, data, ip):
    check(
        set(data)
        in ({"currentPassword", "login"}, {"currentPassword", "password", "repeat"})
    )
    row = w.db.execute("SELECT * FROM users WHERE id=?", (w.me,)).fetchone()
    if not verify(w.db, row, row["login"], data["currentPassword"], ip, w.now):
        return None
    if "login" in data:
        w.db.execute(
            "UPDATE users SET login=?,profile=json_set(profile,'$.loginDisplay',?) WHERE id=?",
            (personal_login(w, data["login"]), data["login"], w.me),
        )
        return rotate(w, "login_changed")
    w.db.execute(
        "UPDATE users SET password=? WHERE id=?", (personal_password(w, data), w.me)
    )
    return rotate(w, "password_changed")


def temporary(w, login):
    w.secret = secrets.token_urlsafe(18)
    w.issued_login = login
    return password_hash(w.secret)


@action
def invite(
    w: Work,
    role: Role,
    markets: list[Market],
    storeIds: dict[Market, str] | None = None,
    identity: dict[str, str] | None = None,
    storeNames: dict[Market, Text] | None = None,
):
    require(w.lead)
    check(
        (role != "seller" or markets)
        and (role not in FACTORY or not markets)
        and len(set(markets)) == len(markets),
        "Проверь площадки и роль",
    )
    profile = {}
    if identity is not None or storeNames is not None:
        check(
            role in TRADERS
            and identity
            and identity.keys() <= {"surname", "name", "patronymic", "phone"}
        )
        check(
            storeNames
            and set(storeNames) == set(markets)
            and all(v.isprintable() for v in storeNames.values())
        )
        profile = contact(identity)
    while True:
        login = "u-" + secrets.token_hex(6)
        if not w.db.execute("SELECT 1 FROM users WHERE login=?", (login,)).fetchone():
            break
    ident = uid()
    w.db.execute(
        "INSERT INTO users(id,login,password,role,profile,shops,expires) VALUES (?,?,?,?,?,?,?)",
        (
            ident,
            login,
            temporary(w, login),
            role,
            dump(profile),
            dump(storeNames or dict.fromkeys(markets, "")),
            w.now + TEMP,
        ),
    )
    for market, seller in (storeIds or {}).items():
        check(market in markets, "Отметь площадку для каждого магазина")
        shop_names.bind(w.db, ident, market, seller)
    w.details = dict(role=role, markets=markets)
    return ident


def revision(person, bindings):
    return digest(
        dump(
            [
                person["id"],
                person["enabled"],
                person["flags"],
                person["profile"],
                person["shops"],
                bindings,
            ]
        )
    )


@action
def cabinet_settings(
    w: Work,
    target: Id,
    expected: Text,
    level: Literal["seller", "Plus", "Pro", "Ultra"],
    title: str,
    storeIds: dict[Market, str],
):
    require(w.lead and w.includes(target))
    seller = w.member(target, TRADERS)
    links = dict(
        w.db.execute("SELECT market,seller FROM shop_bindings WHERE uid=?", (target,))
    )
    conflict(
        revision(seller, links) == expected,
        "Настройки изменились. Открой кабинет заново",
    )
    title = title.strip()
    check(len(title) <= 48 and title.isprintable(), "Проверь звание")
    for market, identity in storeIds.items():
        w.shop(target, market)
        shop_names.bind(w.db, target, market, identity)
    flags = set(seller["flags"]) - {"distribute"}
    if level == "Plus":
        flags.add("distribute")
    w.db.execute(
        """UPDATE users SET flags=?,profile=json_set(profile,'$.level',?,'$.title',?) WHERE id=?""",
        (dump(sorted(flags)), level, title, target),
    )
    w.details = dict(level=level, linked=sorted(storeIds.keys() - links.keys()))
    return target


@action
def access(
    w: Work, target: Id, enabled: bool, flags: list[Flag], expected: Text | None = None
):
    require(w.lead and target in w.people and w.me != target)
    p = w.people[target]
    check(not flags or p["role"] in TRADERS)
    if expected is not None:
        links = dict(
            w.db.execute(
                "SELECT market,seller FROM shop_bindings WHERE uid=?", (target,)
            )
        )
        conflict(expected == revision(p, links))
    if ("distribute" in flags) != ("distribute" in p["flags"]):
        w.db.execute(
            "UPDATE users SET profile=json_remove(profile,'$.level') WHERE id=?",
            (target,),
        )
    w.db.execute(
        "UPDATE users SET enabled=?,flags=? WHERE id=?",
        (enabled, dump(sorted(set(flags))), target),
    )
    if not enabled:
        w.db.execute("DELETE FROM sessions WHERE uid=?", (target,))
    w.details = dict(enabled=enabled, flags=flags, previous=p["flags"])
    return target


def replace_temporary(db, ident, login, hashed, state, expires):
    """Call only after a role-specific authorization, inside the writer transaction."""
    db.execute(
        "UPDATE users SET password=?,temporary=?,expires=? WHERE id=?",
        (hashed, state, expires, ident),
    )
    db.execute("DELETE FROM sessions WHERE uid=?", (ident,))
    db.execute(
        "DELETE FROM failures WHERE subject=?",
        (digest(login_name(login, legacy=True)),),
    )


@action
def reset(w: Work, target: Id):
    require(w.lead and w.me != target)
    p = w.member(target)
    replace_temporary(
        w.db,
        target,
        p["login"],
        temporary(w, p["login"]),
        INVITED if p["temporary"] in (INVITED, ACTIVATING) else RECOVERY,
        w.now + TEMP,
    )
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
    if w.cabinet:
        return r["market"] in w.people[w.cabinet]["shops"] and (
            not r["members"] or w.cabinet in r["members"]
        )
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
        require((w.lead and not w.cabinet) or channel in w.people[w.subject]["shops"])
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
