"""Tests for site-watcher — the website change detection micro-SaaS."""

import json
import hashlib
import pytest
from unittest import mock

from app import app as flask_app, _hash_text, _fetch_text, _watches, WatchResult


@pytest.fixture(autouse=True)
def clear_watches():
    """Clear the in-memory watch store between tests."""
    _watches.clear()


@pytest.fixture
def client():
    """Flask test client."""
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as c:
        yield c


# ── _hash_text ────────────────────────────────────────────────────────────────

class TestHashText:
    """_hash_text — SHA-256 hashing for content comparison."""

    def test_produces_hex_string(self):
        h = _hash_text("hello world")
        assert len(h) == 64
        assert all(c in "0123456789abcdef" for c in h)

    def test_different_text_different_hash(self):
        assert _hash_text("aaa") != _hash_text("bbb")

    def test_same_text_same_hash(self):
        assert _hash_text("hello") == _hash_text("hello")

    def test_empty_string_hashes(self):
        h = _hash_text("")
        assert len(h) == 64
        assert h == hashlib.sha256(b"").hexdigest()


# ── WatchResult dataclass ─────────────────────────────────────────────────────

class TestWatchResult:
    """WatchResult — default values and change detection."""

    def test_defaults(self):
        r = WatchResult(url="https://x.com")
        assert r.url == "https://x.com"
        assert r.changed is False
        assert r.previous_hash == ""
        assert r.current_hash == ""
        assert r.diff_summary == ""

    def test_change_detected(self):
        r = WatchResult(
            url="https://x.com",
            changed=True,
            previous_hash="aaa",
            current_hash="bbb",
            diff_summary="+3 lines added, -1 lines removed",
        )
        assert r.changed is True
        assert "+3 lines added" in r.diff_summary


# ── Flask API: health ─────────────────────────────────────────────────────────

class TestHealthEndpoint:
    """GET /api/health."""

    def test_returns_ok(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = json.loads(resp.data)
        assert data["status"] == "ok"
        assert "watches" in data

    def test_watches_count_zero_initially(self, client):
        resp = client.get("/api/health")
        data = json.loads(resp.data)
        assert data["watches"] == 0


# ── Flask API: watch CRUD ─────────────────────────────────────────────────────

class TestWatchCRUD:
    """Create, list, check, delete watches."""

    @mock.patch("app._fetch_text", return_value=("page content here", ""))
    def test_add_watch(self, mock_fetch, client):
        """POST /api/watch creates a new watch."""
        resp = client.post("/api/watch", json={"url": "https://example.com"})
        assert resp.status_code == 200
        data = json.loads(resp.data)
        assert "id" in data
        assert data["url"] == "https://example.com"
        assert data["error"] == ""
        assert data["change_count"] == 0

    @mock.patch("app._fetch_text", return_value=("content", ""))
    def test_add_watch_with_custom_name(self, mock_fetch, client):
        """Custom name is stored."""
        resp = client.post("/api/watch", json={
            "url": "https://example.com",
            "name": "My Blog",
        })
        data = json.loads(resp.data)
        assert data["name"] == "My Blog"

    @mock.patch("app._fetch_text", return_value=("content", ""))
    def test_add_watch_name_defaults_to_url(self, mock_fetch, client):
        """When no name given, the URL is used."""
        resp = client.post("/api/watch", json={"url": "https://example.com"})
        data = json.loads(resp.data)
        assert data["name"] == "https://example.com"

    def test_add_watch_missing_url(self, client):
        """Missing URL returns 400."""
        resp = client.post("/api/watch", json={})
        assert resp.status_code == 400

    def test_add_watch_empty_url(self, client):
        """Empty URL string returns 400."""
        resp = client.post("/api/watch", json={"url": ""})
        assert resp.status_code == 400

    def test_add_watch_adds_https(self, client):
        """URL without scheme gets https:// prepended in the stored record."""
        with mock.patch("app._fetch_text", return_value=("content", "")):
            resp = client.post("/api/watch", json={"url": "example.com"})
            data = json.loads(resp.data)
            assert data["url"].startswith("https://")

    @mock.patch("app._fetch_text", return_value=("content", ""))
    def test_list_watches(self, mock_fetch, client):
        """GET /api/watches returns all watches."""
        client.post("/api/watch", json={"url": "https://a.com"})
        client.post("/api/watch", json={"url": "https://b.com"})
        resp = client.get("/api/watches")
        data = json.loads(resp.data)
        assert len(data) == 2

    @mock.patch("app._fetch_text", return_value=("content", ""))
    def test_delete_watch(self, mock_fetch, client):
        """DELETE /api/watches/<id> removes a watch."""
        resp = client.post("/api/watch", json={"url": "https://x.com"})
        watch_id = json.loads(resp.data)["id"]
        del_resp = client.delete(f"/api/watches/{watch_id}")
        assert del_resp.status_code == 200
        assert json.loads(del_resp.data)["deleted"] is True
        # Verify it's gone
        list_resp = client.get("/api/watches")
        assert len(json.loads(list_resp.data)) == 0

    def test_delete_nonexistent_watch(self, client):
        """Deleting a nonexistent watch returns 404."""
        resp = client.delete("/api/watches/nonexistent")
        assert resp.status_code == 404

    @mock.patch("app._fetch_text", return_value=("content", ""))
    def test_watch_id_is_stable(self, mock_fetch, client):
        """Same URL produces the same watch ID."""
        r1 = client.post("/api/watch", json={"url": "https://example.com"})
        id1 = json.loads(r1.data)["id"]
        r2 = client.post("/api/watch", json={"url": "https://example.com"})
        id2 = json.loads(r2.data)["id"]
        assert id1 == id2  # MD5 hash of URL


# ── Check endpoint ────────────────────────────────────────────────────────────

class TestCheckEndpoint:
    """POST /api/check — detect changes."""

    @mock.patch("app._fetch_text", return_value=("initial content", ""))
    def test_no_change_on_same_content(self, mock_fetch, client):
        """Checking with unchanged content reports no change."""
        client.post("/api/watch", json={"url": "https://x.com"})
        watches = json.loads(client.get("/api/watches").data)
        watch_id = watches[0]["id"]

        resp = client.post("/api/check", json={"id": watch_id})
        data = json.loads(resp.data)
        assert data["changed"] is False

    def test_check_nonexistent_watch(self, client):
        """Checking a nonexistent watch returns 404."""
        resp = client.post("/api/check", json={"id": "does-not-exist"})
        assert resp.status_code == 404

    def test_check_missing_id(self, client):
        """No id in request returns 404."""
        resp = client.post("/api/check", json={})
        assert resp.status_code == 404

    @mock.patch("app._fetch_text")
    def test_change_detected(self, mock_fetch, client):
        """When content changes, check reports it."""
        mock_fetch.side_effect = [
            ("initial content here", ""),   # add_watch
            ("content has CHANGED now", ""),  # check
        ]
        client.post("/api/watch", json={"url": "https://x.com"})
        watches = json.loads(client.get("/api/watches").data)
        watch_id = watches[0]["id"]

        resp = client.post("/api/check", json={"id": watch_id})
        data = json.loads(resp.data)
        assert data["changed"] is True

    @mock.patch("app._fetch_text")
    def test_change_increments_counter(self, mock_fetch, client):
        """Each change increments the change_count."""
        mock_fetch.side_effect = [
            ("v1", ""),   # add
            ("v2", ""),   # check 1 — changed
            ("v3", ""),   # check 2 — changed
        ]
        client.post("/api/watch", json={"url": "https://x.com"})
        watches = json.loads(client.get("/api/watches").data)
        watch_id = watches[0]["id"]

        client.post("/api/check", json={"id": watch_id})
        client.post("/api/check", json={"id": watch_id})

        watches = json.loads(client.get("/api/watches").data)
        assert watches[0]["change_count"] == 2

    @mock.patch("app._fetch_text", return_value=("", "Connection refused"))
    def test_fetch_error_propagates(self, mock_fetch, client):
        """When fetching fails, the error is returned."""
        client.post("/api/watch", json={"url": "https://x.com"})
        watches = json.loads(client.get("/api/watches").data)
        watch_id = watches[0]["id"]

        resp = client.post("/api/check", json={"id": watch_id})
        data = json.loads(resp.data)
        assert "error" in data


# ── Index page ────────────────────────────────────────────────────────────────

class TestIndexPage:
    """GET / serves the HTML UI."""

    def test_returns_html(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert b"<html" in resp.data.lower() or b"<!doctype" in resp.data.lower()

    def test_contains_watch_form(self, client):
        resp = client.get("/")
        assert b"watch-form" in resp.data or b"Watch" in resp.data
