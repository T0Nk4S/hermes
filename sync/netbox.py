import requests
import os
import logging

logger = logging.getLogger("netbox_client")

NETBOX_URL = os.getenv("NETBOX_URL", "http://netbox:8080")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "")

HEADERS = {
    "Authorization": f"Token {NETBOX_TOKEN}",
    "Content-Type": "application/json",
    "Accept": "application/json",
}


def _get(path, params=None):
    try:
        r = requests.get(f"{NETBOX_URL}/api/{path}", headers=HEADERS, params=params, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.error(f"[NetBox GET] {path} → {e}")
        return None


def _post(path, data):
    try:
        r = requests.post(f"{NETBOX_URL}/api/{path}", headers=HEADERS, json=data, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.error(f"[NetBox POST] {path} → {e}")
        return None


def _patch(path, data):
    try:
        r = requests.patch(f"{NETBOX_URL}/api/{path}", headers=HEADERS, json=data, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.error(f"[NetBox PATCH] {path} → {e}")
        return None


# ── Dispositivos ──────────────────────────────────────────────
def get_devices(limit=1000):
    data = _get("dcim/devices/", {"limit": limit})
    return data.get("results", []) if data else []


def get_device_by_name(name):
    data = _get("dcim/devices/", {"name": name})
    if data and data.get("results"):
        return data["results"][0]
    return None


def create_device(payload):
    return _post("dcim/devices/", payload)


def update_device(device_id, payload):
    return _patch(f"dcim/devices/{device_id}/", payload)


# ── IPs ───────────────────────────────────────────────────────
def get_ip_addresses(limit=1000):
    data = _get("ipam/ip-addresses/", {"limit": limit})
    return data.get("results", []) if data else []


def create_ip_address(payload):
    return _post("ipam/ip-addresses/", payload)


# ── Ubicaciones / Sites ───────────────────────────────────────
def get_sites(limit=1000):
    data = _get("dcim/sites/", {"limit": limit})
    return data.get("results", []) if data else []


def get_site_by_name(name):
    data = _get("dcim/sites/", {"name": name})
    if data and data.get("results"):
        return data["results"][0]
    return None


def create_site(payload):
    return _post("dcim/sites/", payload)


# ── Device Types ──────────────────────────────────────────────
def get_device_types(limit=1000):
    data = _get("dcim/device-types/", {"limit": limit})
    return data.get("results", []) if data else []


def get_device_type_by_model(model):
    data = _get("dcim/device-types/", {"model": model})
    if data and data.get("results"):
        return data["results"][0]
    return None


# ── Roles ─────────────────────────────────────────────────────
def get_device_roles(limit=1000):
    data = _get("dcim/device-roles/", {"limit": limit})
    return data.get("results", []) if data else []


def get_or_create_device_role(name):
    data = _get("dcim/device-roles/", {"name": name})
    if data and data.get("results"):
        return data["results"][0]
    return _post("dcim/device-roles/", {"name": name, "slug": name.lower().replace(" ", "-"), "color": "0072c6"})