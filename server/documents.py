"""Approved editions and append-only decisions, in the warehouse transaction."""

import json
import time
from pathlib import Path

from .accounts import digest, setup_needed
from .core import Problem, check, conflict, dump, require

# Neither the browser nor an imported file can downgrade a mandatory document.
REQUIRED = {"terms": "accepted", "privacy": "acknowledged", "personal": "granted"}
# The notice is informational. A future optional cookie permission needs its own
# approved edition and never inherits a legacy "cookies" decision.
KINDS = (*REQUIRED, "cookies", "portrait")
SUPPORTED = (*KINDS, "optional_cookies")


def unique_fields(pairs):
    fields = dict(pairs)
    check(len(fields) == len(pairs), "В пакете документов повторяются поля")
    return fields


def load(path):
    try:
        bundle = json.loads(
            Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_fields
        )
        dump(bundle).encode("utf-8")
    except (ValueError, RecursionError, OSError):
        raise Problem("Проверь файл документов")
    validate(bundle)
    return bundle


def validate(bundle):
    check(
        isinstance(bundle, dict)
        and set(bundle) == {"approved", "documents"}
        and bundle["approved"] is True
        and isinstance(bundle["documents"], dict)
        and set(KINDS) <= bundle["documents"].keys() <= set(SUPPORTED),
        "Нужны все утверждённые документы",
    )
    for kind, doc in bundle["documents"].items():
        check(
            isinstance(doc, dict)
            and set(doc) == {"title", "body", "version"}
            and type(doc["version"]) is int
            and 1 <= doc["version"] <= 999999
            and all(
                isinstance(doc[k], str)
                and doc[k].strip()
                and "\0" not in doc[k]
                and len(doc[k]) <= size
                for k, size in (("title", 160), ("body", 250000))
            ),
            "Проверь редакцию, название и текст " + kind,
        )


def publish(db, bundle):
    validate(bundle)
    now = int(time.time())
    if "optional_cookies" not in bundle["documents"]:
        conflict(
            not db.execute(
                "SELECT 1 FROM editions WHERE kind='optional_cookies'"
            ).fetchone(),
            "Сохрани опубликованную редакцию для необязательных cookies",
        )
    for kind, doc in bundle["documents"].items():
        fingerprint = digest(dump([kind, doc]))
        old = db.execute(
            "SELECT version, fingerprint FROM editions WHERE kind=? ORDER BY version DESC LIMIT 1",
            (kind,),
        ).fetchone()
        if old and old["fingerprint"] == fingerprint:
            continue
        conflict(
            doc["version"] == (old["version"] + 1 if old else 1),
            "Нужен следующий номер редакции для " + kind,
        )
        db.execute(
            "INSERT INTO editions(kind,version,title,body,fingerprint,stamp) VALUES(?,?,?,?,?,?)",
            (kind, doc["version"], doc["title"], doc["body"], fingerprint, now),
        )
        # No re-use of a portrait under revised terms, even after re-consent.
        if kind == "portrait":
            db.execute("DELETE FROM avatars")


def current(db, user=None, *, text=False, first_login=False):
    # Avoid loading legal texts on every warehouse request.
    columns = "e.body," if text else ""
    kinds = (*REQUIRED, "cookies") if first_login else SUPPORTED
    rows = db.execute(
        f"""
        SELECT {columns} e.id, e.kind, e.title, e.version, e.fingerprint,
               d.seq, d.status, d.stamp
        FROM editions e LEFT JOIN decisions d ON d.seq=(
            SELECT MAX(seq) FROM decisions WHERE uid=? AND edition=e.id
        ) WHERE e.kind IN ({",".join("?" for _ in kinds)})
        AND e.version=(SELECT MAX(version) FROM editions WHERE kind=e.kind)
    """,
        (user, *kinds),
    )
    docs = {}
    for row in rows:
        kind = row["kind"]
        item = dict(
            kind=kind,
            title=row["title"],
            version=row["version"],
            required=kind in REQUIRED,
        )
        if text:
            item["body"] = row["body"]
        if user:
            item.update(
                id=row["id"],
                status=row["status"],
                stamp=row["stamp"],
                revision=digest(dump([user, row["fingerprint"], row["seq"]])),
            )
        docs[kind] = item
    return {k: docs[k] for k in kinds if k in docs}


def ready(docs):
    return set(KINDS) <= docs.keys() and all(
        docs[k]["status"] == s for k, s in REQUIRED.items()
    )


def record(w, args, *, adding_photo=False):
    docs = current(w.db, w.me)
    require(set(KINDS) <= docs.keys(), "Документы ещё на утверждении")
    check(0 < len(args) and args.keys() <= docs.keys())
    for kind, change in args.items():
        doc = docs[kind]
        check(isinstance(change, dict) and set(change) == {"revision", "status"})
        conflict(
            change["revision"] == doc["revision"],
            "Редакция или выбор изменились. Обнови страницу",
        )
        status = change["status"]
        before = doc["status"]
        positive = REQUIRED.get(kind, "granted")
        if kind == "cookies":
            # Old optional decisions can only be withdrawn.
            check(before == "granted" and status == "revoked")
        elif before == positive:
            check(kind not in REQUIRED and status == "revoked")
        else:
            check(status in (positive, "declined") and status != before)
            if kind not in REQUIRED:
                require(ready(docs) and not setup_needed(w) and len(args) == 1)
            if kind == "portrait" and status == "granted":
                require(adding_photo, "Разреши использование фото при добавлении")
        w.db.execute(
            "INSERT INTO decisions(uid,edition,status,stamp) VALUES(?,?,?,?)",
            (w.me, doc["id"], status, w.now),
        )
        if kind == "portrait" and status != "granted":
            w.db.execute("DELETE FROM avatars WHERE uid=?", (w.me,))
