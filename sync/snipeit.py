import requests
import os
import logging

logger = logging.getLogger("snipeit_client")

SNIPEIT_URL = os.getenv("SNIPEIT_URL", "http://snipeit:80")
SNIPEIT_TOKEN = os.getenv("SNIPEIT_TOKEN", "")

HEADERS = {
    "Authorization": f"Bearer {SNIPEIT_TOKEN}",
    "Content-Type": "application/json",
    "Accept": "application/json",
}


def _get(path, params=None):
    try:
        r = requests.get(f"{SNIPEIT_URL}/api/v1/{path}", headers=HEADERS, params=params, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.error(f"[SnipeIT GET] {path} → {e}")
        return None


def _post(path, data):
    try:
        r = requests.post(f"{SNIPEIT_URL}/api/v1/{path}", headers=HEADERS, json=data, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.error(f"[SnipeIT POST] {path} → {e}")
        return None


def _patch(path, data):
    try:
        r = requests.patch(f"{SNIPEIT_URL}/api/v1/{path}", headers=HEADERS, json=data, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.error(f"[SnipeIT PATCH] {path} → {e}")
        return None


# ── Assets ────────────────────────────────────────────────────
def get_assets(limit=500):
    data = _get("hardware", {"limit": limit})
    return data.get("rows", []) if data else []


def get_asset_by_name(name):
    data = _get("hardware", {"search": name, "limit": 10})
    if data and data.get("rows"):
        for a in data["rows"]:
            if a.get("name") == name:
                return a
    return None


def create_asset(payload):
    return _post("hardware", payload)


def update_asset(asset_id, payload):
    return _patch(f"hardware/{asset_id}", payload)


# ── Locations ─────────────────────────────────────────────────
def get_locations(limit=500):
    data = _get("locations", {"limit": limit})
    return data.get("rows", []) if data else []


def get_location_by_name(name):
    data = _get("locations", {"search": name, "limit": 10})
    if data and data.get("rows"):
        for loc in data["rows"]:
            if loc.get("name") == name:
                return loc
    return None


def create_location(payload):
    return _post("locations", payload)


# ── Users ─────────────────────────────────────────────────────
def get_users(limit=500):
    data = _get("users", {"limit": limit})
    return data.get("rows", []) if data else []


def get_user_by_username(username):
    data = _get("users", {"search": username, "limit": 10})
    if data and data.get("rows"):
        for u in data["rows"]:
            if u.get("username") == username:
                return u
    return None


def create_user(payload):
    return _post("users", payload)


# ── Models (asset models) ─────────────────────────────────────
def get_models(limit=500):
    data = _get("models", {"limit": limit})
    return data.get("rows", []) if data else []


def get_model_by_name(name):
    data = _get("models", {"search": name, "limit": 10})
    if data and data.get("rows"):
        for m in data["rows"]:
            if m.get("name") == name:
                return m
    return None


def get_or_create_model(name, category_id=1, manufacturer_id=1):
    existing = get_model_by_name(name)
    if existing:
        return existing
    return _post("models", {
        "name": name,
        "category_id": category_id,
        "manufacturer_id": manufacturer_id,
    })


# ── Categories ────────────────────────────────────────────────
def get_categories(limit=500):
    data = _get("categories", {"limit": limit})
    return data.get("rows", []) if data else []


def get_or_create_category(name, category_type="asset"):
    data = _get("categories", {"search": name, "limit": 10})
    if data and data.get("rows"):
        for c in data["rows"]:
            if c.get("name") == name:
                return c
    return _post("categories", {"name": name, "category_type": category_type})