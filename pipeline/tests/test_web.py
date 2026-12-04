"""The chat screen's endpoints, with a fake parser, embedder and chat model."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from companyai.config import Settings
from companyai.index import Index
from companyai.ingest import ingest
from companyai.parsing import HEADING, TEXT, Block
from companyai.web import create_app


class StreamingChat:
    name = "fake-chat"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def reply(self, user: str) -> str:
        if user.startswith("Document:"):
            return "- A lease of Unit 504 (page 1)\n- Licence fee ₹1,85,000 a month (page 1)"
        question = user.rsplit("Question:", 1)[-1]
        if "licence fee" in question:
            return "The licence fee is ₹1,85,000 per month [1]."
        if "paid leaves" in question:
            return "Employees get 24 paid leaves a year [1]."
        return "NOT_FOUND"

    def complete(self, system: str, user: str) -> str:
        self.calls.append(user)
        return "- notes (page 1)"

    def stream(self, system: str, user: str):
        self.calls.append(user)
        for word in self.reply(user).split(" "):
            yield word + " "


def parse(path):
    heading, text = path.read_text(encoding="utf-8").split("\n", 1)
    return [Block(HEADING, heading, 1), Block(TEXT, text, 1 if path.suffix == ".pdf" else None)]


@pytest.fixture
def app_parts(tmp_path, fake_embedder):
    docs = tmp_path / "company-docs"
    (docs / "Leases").mkdir(parents=True)
    (docs / "Leases" / "Tower A lease.pdf").write_text(
        "Licence fee\nThe licence fee is ₹1,85,000 per month.", encoding="utf-8"
    )
    (docs / "Leave policy.docx").write_text("Leave\nEmployees get 24 paid leaves a year.", encoding="utf-8")
    settings = Settings(_env_file=None, company_name="Example Realty").resolved(tmp_path)
    index = Index(settings.index_file)
    ingest(settings.docs_dir, index, fake_embedder, parse=parse)
    chat = StreamingChat()
    yield settings, index, chat
    index.close()


@pytest.fixture
def client(app_parts, fake_embedder):
    settings, index, chat = app_parts
    with TestClient(create_app(settings, index, fake_embedder, chat, warm_up=False, parse=parse)) as c:
        yield c


def events(response) -> list[dict]:
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def ids(client) -> dict[str, int]:
    return {d["path"]: d["id"] for d in client.get("/api/documents").json()}


def test_page_and_info(client):
    assert "Ask the company documents" in client.get("/").text
    assert client.get("/app.js").status_code == 200
    info = client.get("/api/info").json()
    assert info["documents"] == 2 and info["ready"] is True and info["sample"] is False
    assert info["company"] == "Example Realty"


def test_documents_list(client):
    documents = client.get("/api/documents").json()
    assert [(d["path"], d["folder"], d["title"], d["status"]) for d in documents] == [
        ("Leases/Tower A lease.pdf", "Leases", "Licence fee", "ok"),
        ("Leave policy.docx", "", "Leave", "ok"),
    ]
    assert documents[0]["has_summary"] is False


def test_ask_streams_passages_text_and_the_checked_answer(client):
    got = events(client.post("/api/ask", json={"question": "What is the licence fee?"}))
    assert got[0]["type"] == "passages"
    first = got[0]["passages"][0]
    assert first["location"] == "Leases/Tower A lease.pdf, page 1"
    assert first["document_id"] == ids(client)["Leases/Tower A lease.pdf"]
    assert first["page"] == 1 and first["section"] == "Licence fee"
    text = "".join(e["text"] for e in got if e["type"] == "text")
    assert text.startswith("The licence fee is ₹1,85,000")
    final = got[-1]
    assert final["type"] == "answer" and not final["refused"]
    assert final["text"] == "The licence fee is ₹1,85,000 per month [1]."
    assert final["cited"] == [1] and final["id"] == 1


def test_refusal_is_never_shown_as_text(client):
    got = events(client.post("/api/ask", json={"question": "What is the repo rate?"}))
    assert [e for e in got if e["type"] == "text"] == []
    assert got[-1]["refused"] is True
    assert got[-1]["text"] == "I couldn't find this in the documents."


def test_ask_only_one_document(client, app_parts):
    leave = ids(client)["Leave policy.docx"]
    got = events(client.post("/api/ask", json={"question": "What is the licence fee?", "document_id": leave}))
    assert {p["source"] for p in got[0]["passages"]} == {"Leave policy.docx"}
    assert client.post("/api/ask", json={"question": "x", "document_id": 999}).status_code == 404
    assert client.post("/api/ask", json={"question": ""}).status_code == 422


def test_summary_is_made_once_then_reused(client, app_parts):
    _settings, _index, chat = app_parts
    lease = ids(client)["Leases/Tower A lease.pdf"]
    got = events(client.post(f"/api/documents/{lease}/summary"))
    assert got[-1]["type"] == "summary" and got[-1]["cached"] is False
    assert "Licence fee ₹1,85,000" in got[-1]["text"]
    assert "".join(e["text"] for e in got if e["type"] == "text").strip() == got[-1]["text"]
    calls = len(chat.calls)

    again = events(client.post(f"/api/documents/{lease}/summary"))
    assert again == [{"type": "summary", "text": got[-1]["text"], "cached": True}]
    assert len(chat.calls) == calls
    assert client.get("/api/documents").json()[0]["has_summary"] is True

    remade = events(client.post(f"/api/documents/{lease}/summary?refresh=true"))
    assert remade[-1]["cached"] is False and len(chat.calls) == calls + 1


def test_text_view_download_and_original(client):
    lease = ids(client)["Leases/Tower A lease.pdf"]
    text = client.get(f"/api/documents/{lease}/text")
    assert text.text == "# Licence fee\n\n## Licence fee\n\nThe licence fee is ₹1,85,000 per month.\n"
    download = client.get(f"/api/documents/{lease}/text?download=1")
    assert download.headers["content-disposition"] == "attachment; filename*=UTF-8''Tower%20A%20lease.md"
    original = client.get(f"/api/documents/{lease}/file")
    assert original.status_code == 200
    assert original.content.startswith(b"Licence fee")
    assert original.headers["content-disposition"].startswith("inline")
    assert client.get("/api/documents/999/text").status_code == 404


def wait_for_library(client):
    for _ in range(100):
        state = client.get("/api/library").json()
        if not state["running"]:
            return state
        time.sleep(0.05)
    raise AssertionError("the library update did not finish")


def test_upload_adds_a_workbook_to_the_library(client, app_parts):
    settings, _index, _chat = app_parts
    sent = client.post(
        "/api/documents/upload?name=Sales MIS.csv", content=b"Inventory\nUnit 1204 is available."
    )
    assert sent.json() == {"saved": "Uploaded/Sales MIS.csv"}
    state = wait_for_library(client)
    assert state["runs"] >= 1 and state["uploads"] is True and ".xlsx" in state["accept"]
    assert any("Uploaded/Sales MIS.csv" in line for line in state["lines"])
    assert "Uploaded/Sales MIS.csv" in ids(client)
    assert (settings.docs_dir / "Uploaded" / "Sales MIS.csv").is_file()

    # The same file again changes nothing; another file with the same name is kept beside it.
    client.post("/api/documents/upload?name=Sales MIS.csv", content=b"Inventory\nUnit 1204 is available.")
    other = client.post("/api/documents/upload?name=Sales MIS.csv", content=b"Inventory\nUnit 803 is sold.")
    assert other.json() == {"saved": "Uploaded/Sales MIS (2).csv"}
    wait_for_library(client)
    assert sorted(p.name for p in (settings.docs_dir / "Uploaded").iterdir()) == [
        "Sales MIS (2).csv",
        "Sales MIS.csv",
    ]


@pytest.mark.parametrize(
    ("name", "status"),
    [("setup.exe", 400), ("~$lock.xlsx", 400), (".hidden.pdf", 400), ("../../escape.pdf", 200)],
)
def test_upload_refuses_bad_names(client, app_parts, name, status):
    settings, _index, _chat = app_parts
    response = client.post(f"/api/documents/upload?name={name}", content=b"Title\ntext")
    assert response.status_code == status, response.text
    if status == 200:  # only the file name is used: it lands in Uploaded/, never outside
        assert response.json() == {"saved": "Uploaded/escape.pdf"}
        assert (settings.docs_dir / "Uploaded" / "escape.pdf").is_file()
    wait_for_library(client)


def test_upload_is_off_for_the_practice_set(tmp_path, fake_embedder):
    settings = Settings(_env_file=None).resolved(tmp_path).sample()
    index = Index(settings.index_file)
    with TestClient(create_app(settings, index, fake_embedder, StreamingChat(), warm_up=False)) as c:
        assert c.post("/api/documents/upload?name=a.pdf", content=b"x").status_code == 403
        assert c.get("/api/library").json()["uploads"] is False
        assert c.get("/api/info").json()["sample"] is True
    index.close()


def test_feedback_is_logged(client, app_parts):
    settings, _index, _chat = app_parts
    answer_id = events(client.post("/api/ask", json={"question": "How many paid leaves?"}))[-1]["id"]
    assert client.post("/api/feedback", json={"id": answer_id, "rating": -1}).json() == {"ok": True}
    assert client.post("/api/feedback", json={"id": 999, "rating": 1}).status_code == 404
    assert client.post("/api/feedback", json={"id": answer_id, "rating": 5}).status_code == 422
    import sqlite3

    log = sqlite3.connect(settings.index_file.with_name("chat-log.db"))
    row = log.execute(
        "SELECT question, refused, sources, rating FROM log WHERE id = ?", (answer_id,)
    ).fetchone()
    log.close()
    assert row == ("How many paid leaves?", 0, "[1] Leave policy.docx", -1)


def test_models_are_loaded_when_the_app_starts(app_parts, fake_embedder):
    settings, index, chat = app_parts
    loaded = []
    chat.warm_up = lambda: loaded.append("chat")
    with TestClient(create_app(settings, index, fake_embedder, chat, parse=parse)) as c:
        for _ in range(100):
            if c.get("/api/info").json()["ready"]:
                break
            time.sleep(0.02)
        assert c.get("/api/info").json()["ready"] is True
    assert loaded == ["chat"] and fake_embedder.calls[-1] == ["warm up"]
