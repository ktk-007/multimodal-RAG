import json

import pytest

from .conftest import wait_job


@pytest.fixture(scope="module")
def fake_llm(monkeypatch_module):
    from app import llm

    calls = []

    def fake_stream(messages, images=None):
        calls.append({"messages": messages, "images": images})
        yield "Revenue grew 24% to $5.2M [1]. "
        yield "See the regional table [99] and chart."

    monkeypatch_module.setattr(llm, "chat_stream", fake_stream)
    return calls


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


@pytest.fixture(scope="module")
def ingested(client, sample_pdf):
    with open(sample_pdf, "rb") as f:
        r = client.post("/api/ingest/files", files=[("files", ("acme_report.pdf", f, "application/pdf"))])
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["jobs"][0]["job_id"])
    assert job["status"] == "done", job
    return job


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["dev_mode"] is False


def test_auth_required(client):
    r = client.get("/api/documents", headers={"X-API-Key": "wrong"})
    assert r.status_code == 401


def test_pdf_extracts_all_modalities(client, ingested):
    docs = client.get("/api/documents").json()
    assert len(docs) == 1
    counts = docs[0]["counts"]
    assert counts.get("text", 0) >= 1
    assert counts.get("table", 0) >= 1, counts
    assert counts.get("image", 0) >= 2, counts  # raster photo + vector chart
    assert counts.get("link", 0) >= 1, counts
    items = client.get(f"/api/documents/{docs[0]['id']}/items").json()
    table = next(i for i in items if i["kind"] == "table")
    assert "Europe" in table["content"] and "<table>" in table["content"]
    link = next(i for i in items if i["kind"] == "link")
    assert link["content"] == "https://example.com/investors"
    imgs = [i for i in items if i["kind"] == "image"]
    assert all(client.get(i["asset_url"]).status_code == 200 for i in imgs)
    assert any("Figure 1" in i["text"] for i in imgs)


def test_page_preview(client, ingested):
    doc = client.get("/api/documents").json()[0]
    r = client.get(f"/api/documents/{doc['id']}/pages/1.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"


def test_search_returns_mixed_types(client, ingested):
    r = client.post("/api/search", json={"query": "revenue by region table Europe Americas"})
    kinds = {s["kind"] for s in r.json()["sources"]}
    assert "table" in kinds and "text" in kinds


def test_chat_stream_with_citations(client, ingested, fake_llm):
    with client.stream("POST", "/api/chat", json={"question": "How much did revenue grow?"}) as r:
        assert r.status_code == 200
        events = [json.loads(line[5:]) for line in r.iter_lines() if line.startswith("data:")]
    types = [e["type"] for e in events]
    assert types[0] == "sources" and types[-1] == "done"
    assert "".join(e["text"] for e in events if e["type"] == "token").startswith("Revenue grew")
    assert events[-1]["cited"] == [1]  # [99] is not a real source and is dropped
    prompt = fake_llm[-1]["messages"][-1]["content"]
    assert "[1]" in prompt and "Question: How much did revenue grow?" in prompt


def test_chat_non_stream(client, ingested, fake_llm):
    r = client.post("/api/chat", json={"question": "revenue growth", "stream": False})
    body = r.json()
    assert body["answer"] and body["sources"] and body["cited"] == [1]


def test_collections_and_public_key(client, ingested, fake_llm):
    r = client.post("/api/collections", json={"name": "acme-site", "allowed_origins": ["https://acme.example"]})
    assert r.status_code == 201
    pk = r.json()["public_key"]
    # public key cannot ingest
    r = client.post("/api/ingest/url", json={"url": "https://example.com"}, headers={"X-API-Key": pk})
    assert r.status_code == 403
    # wrong origin is rejected
    r = client.post("/api/search", json={"query": "revenue"}, headers={"X-API-Key": pk, "Origin": "https://evil.example"})
    assert r.status_code == 403
    # right origin works, but only sees its own (empty) collection
    r = client.post("/api/search", json={"query": "revenue", "collection": "default"},
                    headers={"X-API-Key": pk, "Origin": "https://acme.example"})
    assert r.status_code == 200 and r.json()["sources"] == []
    # CORS preflight from the allowed origin
    r = client.options("/api/chat", headers={"Origin": "https://acme.example", "Access-Control-Request-Method": "POST"})
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == "https://acme.example"
    cfg = client.get("/api/config", headers={"X-API-Key": pk, "Origin": "https://acme.example"}).json()
    assert cfg["collection"] == "acme-site" and cfg["admin"] is False


def test_ssrf_blocked(client):
    r = client.post("/api/ingest/url", json={"url": "http://127.0.0.1:11434/api/tags"})
    assert r.status_code == 400


def test_widget_served(client):
    r = client.get("/widget.js")
    assert r.status_code == 200 and "data-key" in r.text


def test_delete_document(client, ingested):
    doc = client.get("/api/documents").json()[0]
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 200
    assert client.get("/api/documents").json() == []
