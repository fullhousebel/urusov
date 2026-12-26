import io
import json
import os
import re
import sqlite3
import time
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
    shipping,  # noqa: F401 - register shipment actions
    views,
)
from .core import (
    ACTIONS,
    Problem,
    audit,
    check,
    conflict,
    dump,
    require,
    transaction,
)
from .stock import intake_allowed, verify_lots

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
            "media/forest-reference.jpg",
            "media/fine-grain.svg",
            "media/ozon-mark.png",
            "media/wb-mark.png",
            "manifest.webmanifest",
            "media/header-reference.webp",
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


async def files(request):
    path = request.path_params["path"]
    if path in ("", "maket/operations"):
        return RedirectResponse("/maket/operations/")
    if path == "maket/operations/":
        path += "index.html"
    if path not in ASSETS or not (ROOT / path).is_file():
        return Response(status_code=404)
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
    fingerprint = auth.digest(dump([op, args]))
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
    verify_lots(w)
    w.save(op, key, nonce, fingerprint)
    result = dict(id=key)
    if hasattr(w, "secret"):
        result["temporary"] = w.secret
    return result


def process(request, op, raw, secure):
    cookie = "__Host-urusov" if secure else "local_urusov"
    token = request.cookies.get(cookie, "")
    write = request.method == "POST"
    photo = op.startswith("photo/")
    args = body(raw) if write and not photo else {}
    nonce = request.headers.get("idempotency-key", "")

    def signed(key):
        response = JSONResponse({"ok": True})
        response.set_cookie(
            cookie,
            key,
            max_age=auth.TTL if key else 0,
            secure=secure,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return response

    with transaction(write) as db:
        now = int(time.time())
        if write and op == "login":
            key = auth.authenticate(
                db, args, request.client.host if request.client else "local", now
            )
            if not key:
                return JSONResponse(
                    {"error": "Проверь логин и пароль или срок приглашения"}, 401
                )
            db.execute("DELETE FROM sessions WHERE digest=?", (auth.digest(token),))
            return signed(key)
        w = auth.current(db, token, now)
        if write and op == "logout":
            db.execute("DELETE FROM sessions WHERE digest=?", (auth.digest(token),))
            audit(db, w.me, now, "logout")
            return signed("")
        if not write and op == "state":
            return JSONResponse(views.snapshot(w))
        if write and op == "setup":
            require(auth.setup_needed(w))
            return signed(auth.setup(w, args))
        require(not auth.setup_needed(w), "Сначала заверши настройку")
        if photo:
            ident = op.split("/", 1)[1]
            if write:
                require(w.lead)
                batch = w.get("batch", ident)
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
    origin = os.environ["URUSOV_ORIGIN"]
    secure = origin.startswith("https://")
    require(secure or origin.startswith(("http://127.0.0.1:", "http://localhost:")))
    require(request.headers.get("host") == urlsplit(origin).netloc)
    raw = bytearray()
    if request.method == "POST":
        require(
            request.headers.get("origin") == origin
            and request.headers.get("x-urusov") == "1",
            "Обнови страницу",
        )
        photo = op.startswith("photo/")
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


app = Starlette(
    routes=[
        Route("/api/{op:path}", api, methods=["GET", "POST"]),
        Route("/{path:path}", files),
    ],
    exception_handlers={Problem: problem, sqlite3.OperationalError: busy},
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


app.add_middleware(Headers)
