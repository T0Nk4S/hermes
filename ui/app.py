"""
ui/app.py — Flask: sirve la UI y proxea al FastAPI interno.
"""
from flask import Flask, render_template, jsonify, request
import requests
import os

app = Flask(__name__)
API_BASE = os.getenv("API_BASE", "http://localhost:8000")


def _get(path):
    try:
        return requests.get(f"{API_BASE}{path}", timeout=5).json()
    except Exception:
        return {}


def _post(path):
    try:
        return requests.post(f"{API_BASE}{path}", timeout=60).json()
    except Exception as e:
        return {"error": str(e)}


# ── Dashboard ─────────────────────────────────────────────────
@app.route("/")
def dashboard():
    return render_template("dashboard.html")


# ── Logs ──────────────────────────────────────────────────────
@app.route("/api/logs")
def proxy_logs():
    limit = request.args.get("limit", 40)
    return jsonify(_get(f"/api/logs?limit={limit}"))


# ── Health ────────────────────────────────────────────────────
@app.route("/api/health/netbox")
def proxy_health_netbox():
    return jsonify(_get("/api/health/netbox"))


@app.route("/api/health/snipeit")
def proxy_health_snipeit():
    return jsonify(_get("/api/health/snipeit"))


# ── Bootstrap ─────────────────────────────────────────────────
@app.route("/bootstrap", methods=["POST"])
def bootstrap():
    """Inicializa categorías, manufacturers, modelos y datos base."""
    return jsonify(_post("/api/bootstrap"))


# ── Sync ──────────────────────────────────────────────────────
@app.route("/sync/full", methods=["POST"])
def sync_full():
    return jsonify(_post("/api/sync/full"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)