"""Minimal website change monitor — Flask API with content diffing."""

import hashlib
import json
import time
from dataclasses import dataclass, field
from flask import Flask, request, jsonify, render_template

import httpx
from bs4 import BeautifulSoup

app = Flask(__name__)

# In-memory store (SQLite in production)
_watches: dict[str, dict] = {}


@dataclass
class WatchResult:
    url: str
    changed: bool = False
    previous_hash: str = ""
    current_hash: str = ""
    previous_text: str = ""
    current_text: str = ""
    diff_summary: str = ""
    checked_at: float = 0.0


def _fetch_text(url: str, timeout: int = 10) -> tuple[str, str]:
    """Fetch a URL and return (text_content, error_text)."""
    try:
        resp = httpx.get(url, timeout=timeout, follow_redirects=True,
                         headers={"User-Agent": "SiteWatcherBot/1.0"})
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "noscript"]):
            tag.decompose()
        main = soup.find("main") or soup.find("article") or soup.body
        text = main.get_text(separator="\n", strip=True) if main else ""
        return text, ""
    except Exception as e:
        return "", str(e)


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@app.route("/")
def index():
    watches = list(_watches.values())
    return render_template("index.html", watches=watches)


@app.route("/api/watch", methods=["POST"])
def add_watch():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    name = (data.get("name") or url).strip()[:100]

    if not url:
        return jsonify({"error": "URL is required"}), 400
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    watch_id = hashlib.md5(url.encode()).hexdigest()[:12]
    text, error = _fetch_text(url)

    _watches[watch_id] = {
        "id": watch_id,
        "name": name,
        "url": url,
        "hash": _hash_text(text),
        "text_snapshot": text[:2000],
        "error": error,
        "last_checked": time.time(),
        "change_count": 0,
    }
    return jsonify(_watches[watch_id])


@app.route("/api/check", methods=["POST"])
def check_watch():
    data = request.get_json(silent=True) or {}
    watch_id = (data.get("id") or "").strip()

    if not watch_id or watch_id not in _watches:
        return jsonify({"error": "Watch not found"}), 404

    w = _watches[watch_id]
    text, error = _fetch_text(w["url"])
    current_hash = _hash_text(text)

    result = WatchResult(
        url=w["url"],
        previous_hash=w["hash"],
        current_hash=current_hash,
        previous_text=w.get("text_snapshot", ""),
        current_text=text[:2000],
        checked_at=time.time(),
    )

    if error:
        return jsonify({"error": error, "url": w["url"]})

    if current_hash != w["hash"]:
        result.changed = True
        w["change_count"] += 1
        w["hash"] = current_hash
        w["text_snapshot"] = text[:2000]
        w["last_checked"] = time.time()
        # Simple diff: count different lines
        old_lines = set(result.previous_text.split("\n"))
        new_lines = set(result.current_text.split("\n"))
        added = new_lines - old_lines
        removed = old_lines - new_lines
        parts = []
        if added:
            parts.append(f"+{len(added)} lines added")
        if removed:
            parts.append(f"-{len(removed)} lines removed")
        result.diff_summary = ", ".join(parts) if parts else "content changed"
    else:
        w["last_checked"] = time.time()

    return jsonify({
        "url": result.url,
        "changed": result.changed,
        "diff_summary": result.diff_summary,
        "checked_at": result.checked_at,
        "change_count": w["change_count"],
    })


@app.route("/api/watches", methods=["GET"])
def list_watches():
    return jsonify(list(_watches.values()))


@app.route("/api/watches/<watch_id>", methods=["DELETE"])
def delete_watch(watch_id):
    if watch_id in _watches:
        del _watches[watch_id]
        return jsonify({"deleted": True})
    return jsonify({"error": "Not found"}), 404


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "watches": len(_watches)})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8082, debug=True)
