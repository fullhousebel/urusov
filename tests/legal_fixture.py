"""Synthetic documents, used only inside disposable tests."""

from server import documents


def bundle():
    return dict(
        approved=True,
        documents={
            k: dict(
                title="Проверка " + k,
                body="Только для изолированного теста.\n<em>Текст</em> " + k,
                version=1,
            )
            for k in documents.KINDS
        },
    )


def choice(doc, status):
    return dict(revision=doc["revision"], status=status)


def accept(client):
    docs = client.get("/api/agreements").json()
    response = client.post(
        "/api/agreements",
        json={k: choice(docs[k], s) for k, s in documents.REQUIRED.items()},
    )
    assert response.status_code == 200, response.text
