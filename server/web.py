import hashlib
import io
import json
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from . import accounts as auth
from . import (
    documents,
    maintenance,
    migrations,
    shipping,  # noqa: F401 - register shipment actions
    views,
)
from .core import (
    ACTIONS,
    Problem,
    audit,
    check,
    conflict,
    connect,
    dump,
    require,
    require_open,
    transaction,
)
from .stock import intake_allowed, verify_changes

ROOT = Path(__file__).resolve().parents[1]
ASSETS = {
    "assets/fonts/GolosText.woff2",
    "maket/base.css",
    "maket/palette.css",
    "maket/colors/themes.css",
    "maket/test/mobile.css",
    "maket/icons.js",
    "maket/media/mark.webp",
    "maket/media/sklad.webp",
    *(
        "maket/photo-review/" + n + ".webp"
        for n in ("warehouse", "fbs-m025", "fbo-delivery")
    ),
    *(
        "maket/operations/" + p
        for p in (
            "media/emblem.png",
            "media/app-192.png",
            "media/app-512.png",
            "media/maskable-512.png",
            "media/touch-180.png",
            "manifest.webmanifest",
            "sw.js",
            "install.js",
            "views/documents.js",
            "media/header-reference.webp",
            "media/forest-reference.jpg",
            "media/ozon-mark.png",
            "media/wb-mark.png",
            "media/fine-grain.svg",
            "index.html",
            "theme.css",
            "operations.css",
            "forms.css",
            "ui.js",
            "views/account.js",
            "views/dashboard.js",
            "views/intake.js",
            "views/warehouse.js",
            "views/shipping.js",
            "views/finance.js",
            "views/chats.js",
        )
    ),
}


def build_id():
    h = hashlib.sha256()
    for path in sorted(ASSETS):
        h.update(path.encode())
        h.update(hashlib.sha256((ROOT / path).read_bytes()).digest())
    return h.hexdigest()


BUILD = build_id()


def mirror_build(generation):
    return hashlib.sha256((BUILD + generation).encode()).hexdigest()


def entry_metadata(mirror):
    generation, captured = mirror.info()
    return mirror_build(generation), f' data-mirror="{captured}"'.encode()


async def files(request):
    path = request.path_params["path"]
    if path in ("", "maket/operations"):
        return RedirectResponse("/maket/operations/")
    if path == "maket/operations/":
        path += "index.html"
    if path not in ASSETS or not (ROOT / path).is_file():
        return Response(status_code=404)
    if path.endswith("/index.html"):
        mirror = request.app.state.mirror
        build, marker = (
            await run_in_threadpool(entry_metadata, mirror) if mirror else (BUILD, b"")
        )
        return Response(
            (ROOT / path)
            .read_bytes()
            .replace(b"__BUILD__", build.encode())
            .replace(b" data-operations>", marker + b" data-operations>"),
            media_type="text/html",
        )
    if path.endswith(".webmanifest"):
        return FileResponse(ROOT / path, media_type="application/manifest+json")
    return FileResponse(ROOT / path)


def image(raw):
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
            check(im.width * im.height <= 20000000, "Слишком большое фото")
            im.thumbnail((1800, 1800))
            dst = io.BytesIO()
            ImageOps.exif_transpose(im).convert("RGB").save(dst, "JPEG", quality=86)
            return dst.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise Problem("Нужна фотография JPEG, PNG или WebP", 422)


def body(raw):
    try:
        data = json.loads(raw)
        check(isinstance(data, dict))
        dump(data).encode()
        return data
    except (ValueError, RecursionError):
        raise Problem("Проверь формат запроса", 400)


def command(w, op, args, nonce):
    require(op in ACTIONS)
    check(re.fullmatch(r"[a-zA-Z0-9_-]{20,80}", nonce) and "w" not in args)
    if w.cabinet:
        require(
            op
            in {
                "intake",
                "advance",
                "request_goods",
                "offer",
                "decide",
                "recall",
                "give_back",
                "allocate",
                "shipment",
                "progress",
                "returned",
                "discount",
                "tariff",
                "payment",
                "confirm",
                "post",
                "cabinet_settings",
                "preview_fbs_price",
                "apply_fbs_price",
                "size_group",
            }
        )
    fingerprint = auth.digest(dump([op, args, w.cabinet] if w.cabinet else [op, args]))
    old = w.db.execute(
        "SELECT fingerprint FROM journal WHERE uid=? AND nonce=?", (w.me, nonce)
    ).fetchone()
    if old:
        conflict(old[0] == fingerprint, "Номер операции уже использован")
        return dict(repeated=True)
    try:
        key = ACTIONS[op](w, **args)
    except ValidationError as e:
        names = ", ".join(
            str(x["loc"][0]) for x in e.errors(include_input=False) if x["loc"]
        )
        raise Problem("Проверь поля формы " + names[:100], 422)
    if op == "preview_fbs_price":
        # No journal entry or nonce reservation for a read-only preview.
        return key
    verify_changes(w)
    w.save(op, key, nonce, fingerprint)
    result = dict(id=key)
    if hasattr(w, "secret"):
        result.update(temporary=w.secret, login=w.issued_login)
    return result


def process(request, op, raw, secure):
    mirror = request.app.state.mirror
    cookie = (
        "__Host-urusov-mirror"
        if mirror
        else ("__Host-urusov" if secure else "local_urusov")
    )
    ttl = auth.TTL
    token = request.cookies.get(cookie, "")
    write = request.method == "POST"
    photo = op.startswith("photo/")
    args = body(raw) if write and not photo and op != "avatar" else {}
    nonce = request.headers.get("idempotency-key", "")

    def signed(key):
        if key and mirror:
            db.execute(
                "UPDATE sessions SET expires=? WHERE digest=?",
                (now + ttl, auth.digest(key)),
            )
        response = JSONResponse({"ok": True})
        response.set_cookie(
            cookie,
            key,
            max_age=ttl if key else 0,
            secure=secure,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return response

    with mirror.transaction(write) if mirror else transaction(write) as db:
        now = int(time.time())
        if mirror:
            info = mirror.metadata(db)
            current_build = request.headers.get("x-urusov-build") == mirror_build(
                info["generation"]
            )
            if write:
                conflict(current_build, "Снимок обновлён. Перезагрузи страницу")
            ttl = mirror.session_ttl(info, now)
        if not write and op == "documents":
            return JSONResponse(documents.current(db, text=True))
        if write and op == "login":
            key = (
                mirror.login(db, args, now)
                if mirror
                else auth.authenticate(
                    db, args, request.client.host if request.client else "local", now
                )
            )
            if not key:
                return JSONResponse(
                    {
                        "error": (
                            "Проверь одноразовый код и его срок"
                            if mirror
                            else "Проверь логин, пароль и срок действия временных данных"
                        )
                    },
                    401,
                )
            db.execute("DELETE FROM sessions WHERE digest=?", (auth.digest(token),))
            return signed(key)
        w = auth.current(db, token, now)
        # A tab can outlive a session change in another tab. Never submit its
        # stale form under a different actor, even if both users have access.
        actor = request.headers.get("x-urusov-actor")
        if actor:
            conflict(actor == w.me, "Аккаунт изменился. Обнови страницу")
        cabinet = request.headers.get("x-urusov-shop", "")
        if cabinet and op != "state":
            w.select_cabinet(cabinet)
            require(op in ACTIONS or photo or op == "market-clock")
        if mirror:
            require(
                w.lead and w.me == info["lead"] and not auth.setup_needed(w),
                "Войди в зеркало",
                401,
            )
            if op == "state":
                conflict(current_build, "Снимок обновлён. Перезагрузи страницу")
            require(
                op not in ("invite", "reset", "access", "setup", "cabinet_settings"),
                "Управление доступом в зеркале закрыто",
            )
        if write and op == "logout":
            db.execute("DELETE FROM sessions WHERE digest=?", (auth.digest(token),))
            audit(db, w.me, now, "logout")
            return signed("")
        if op == "agreements":
            if write:
                documents.record(w, args)
                return JSONResponse({"ok": True})
            return JSONResponse(documents.current(db, w.me, text=True))
        docs = documents.current(db, w.me)
        if not documents.ready(docs):
            if not write and op == "state":
                return JSONResponse(
                    dict(
                        pending=documents.current(db, w.me, text=True, first_login=True)
                    )
                )
            raise Problem("Подтверди актуальные документы", 428)
        if auth.setup_needed(w):
            if not write and op == "state":
                return JSONResponse(
                    dict(
                        setup=True,
                        recovery=w.u["temporary"] == auth.RESETTING,
                        me=dict(
                            id=w.me,
                            login=w.u["login"],
                            profile=(
                                w.u["profile"]
                                if w.u["temporary"] == auth.ACTIVATING
                                else {}
                            ),
                        ),
                    )
                )
            require(write and op == "setup", "Сначала заверши активацию")
            return signed(auth.setup(w, args))
        if not write and op == "market-clock":
            return JSONResponse(views.market_status(w, clock=True))
        portrait = docs["portrait"]["status"] == "granted"
        if not write and op == "state":
            headers = request.headers
            cursor = headers.get("x-urusov-after", "")
            result = views.snapshot(
                w,
                legacy=headers.get("x-urusov-shipments") != "1",
                screen=headers.get("x-urusov-view", ""),
                market=headers.get("x-urusov-market", ""),
                scope=headers.get("x-urusov-shop", ""),
                cursor=cursor,
            )
            if cursor:
                conflict("history" in result)
                return JSONResponse(
                    dict(history=result["history"], nextPage=result["nextPage"])
                )
            result.update(
                portrait=portrait,
                avatar=bool(
                    portrait
                    and db.execute(
                        "SELECT 1 FROM avatars WHERE uid=?", (w.me,)
                    ).fetchone()
                ),
            )
            return JSONResponse(result)
        if write and op == "credentials":
            key = auth.credentials(
                w, args, request.client.host if request.client else "local"
            )
            if not key:
                return JSONResponse({"error": "Проверь текущий пароль"}, 403)
            return signed(key)
        if op == "avatar":
            revision = request.headers.get("x-urusov-portrait-consent")
            if write and revision is not None:
                check(raw, "Выбери фотографию")
                documents.record(
                    w,
                    {"portrait": {"revision": revision, "status": "granted"}},
                    adding_photo=True,
                )
            else:
                require(portrait, "Сначала разреши использование фото в профиле")
            if write:
                if raw:
                    w.db.execute(
                        "INSERT OR REPLACE INTO avatars VALUES(?,?)", (w.me, image(raw))
                    )
                else:
                    w.db.execute("DELETE FROM avatars WHERE uid=?", (w.me,))
                return JSONResponse({"ok": True})
            row = w.db.execute(
                "SELECT data FROM avatars WHERE uid=?", (w.me,)
            ).fetchone()
            require(row, "Нет фотографии", 404)
            return Response(row[0], media_type="image/jpeg")
        if photo:
            ident = op.split("/", 1)[1]
            if write:
                require(w.lead)
                batch = w.get("batch", ident)
                require(w.includes(batch["owner"]))
                conflict(
                    batch["state"] == "transit" and len(batch["photos"]) < 8,
                    "Прикрепи до 8 фотографий до подтверждения",
                )
                key = auth.digest(raw)[:24]
                fingerprint = auth.digest(op + key)
                key = fingerprint[:24]
                if key not in batch["photos"]:
                    db.execute(
                        "INSERT INTO photos VALUES(?,?,?)", (key, ident, image(raw))
                    )
                    batch["photos"].append(key)
                    w.save("photo", ident, None, None)
                return JSONResponse({"id": key})
            row = db.execute("SELECT batch FROM photos WHERE id=?", (ident,)).fetchone()
            require(row and intake_allowed(w, w.get("batch", row[0])))
            return Response(
                db.execute("SELECT data FROM photos WHERE id=?", (ident,)).fetchone()[
                    0
                ],
                media_type="image/jpeg",
            )
        if write:
            return JSONResponse(command(w, op, args, nonce))
        if op.startswith("colleague/"):
            return JSONResponse(views.colleague(w, op.split("/", 1)[1]))
        if op == "demand":
            q = request.query_params
            return JSONResponse(
                views.demand(
                    w, q.get("start", ""), q.get("end", ""), q.get("market", "")
                )
            )
        raise Problem("Нет страницы", 404)


async def api(request):
    op = request.path_params["op"]
    mirror = request.app.state.mirror
    origin = mirror.origin if mirror else os.environ["URUSOV_ORIGIN"]
    secure = origin.startswith("https://")
    require(secure or origin.startswith(("http://127.0.0.1:", "http://localhost:")))
    require(request.headers.get("host") == urlsplit(origin).netloc)
    if not mirror:
        if request.method == "GET" and op == "release-check":
            result = await run_in_threadpool(
                maintenance.answer,
                request.headers.get("x-urusov-challenge", ""),
                request.headers.get("x-urusov-proof", ""),
            )
            return JSONResponse(result)
        require_open()
    if request.method == "GET" and op == "build":
        build, _ = (
            await run_in_threadpool(entry_metadata, mirror) if mirror else (BUILD, b"")
        )
        return JSONResponse(dict(build=build))
    raw = bytearray()
    if request.method == "POST":
        require(
            request.headers.get("origin") == origin
            and request.headers.get("x-urusov") == "1",
            "Обнови страницу",
        )
        if not mirror and op != "logout":
            conflict(
                request.headers.get("x-urusov-build", BUILD) == BUILD,
                "Доступно обновление. Перезагрузи страницу",
            )
        photo = op.startswith("photo/") or op == "avatar"
        require(
            photo
            or request.headers.get("content-type", "").split(";")[0]
            == "application/json"
        )
        async for part in request.stream():
            raw.extend(part)
            require(
                len(raw) <= (8 * 1024 * 1024 if photo else 64000),
                "Слишком большой файл или запрос",
                413,
            )
    return await run_in_threadpool(process, request, op, bytes(raw), secure)


async def problem(request, e):
    return JSONResponse(dict(error=e.msg), e.status)


async def busy(request, e):
    return JSONResponse(
        dict(error="База недоступна. Обнови данные перед повтором"), 503
    )


class Headers:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def secure_send(message):
            if message["type"] == "http.response.start":
                message["headers"].extend(
                    [
                        (b"cache-control", b"no-store"),
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'",
                        ),
                    ]
                )
            await send(message)

        await self.app(scope, receive, secure_send)


def make_app(mirror=None):
    @asynccontextmanager
    async def lifespan(app):
        if mirror is None:
            with closing(connect()) as db:
                migrations.validate(db, full=True)
        yield

    app = Starlette(
        lifespan=lifespan,
        routes=[
            Route("/api/{op:path}", api, methods=["GET", "POST"]),
            Route("/{path:path}", files),
        ],
        exception_handlers={Problem: problem, sqlite3.OperationalError: busy},
    )
    app.state.mirror = mirror
    app.add_middleware(Headers)
    return app


app = make_app()
