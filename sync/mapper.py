"""
mapper.py
Traduce objetos de NetBox → Snipe-IT y viceversa.
"""


# ── NetBox Device → Snipe-IT Asset ────────────────────────────
def netbox_device_to_snipeit_asset(device: dict, model_id: int, location_id: int = None) -> dict:
    payload = {
        "name": device.get("name", "Sin nombre"),
        "model_id": model_id,
        "status": _map_nb_status_to_snipe(device.get("status", {}).get("value", "active")),
        "serial": device.get("serial", ""),
        "notes": f"Sincronizado desde NetBox. ID NetBox: {device.get('id')}",
    }
    if location_id:
        payload["location_id"] = location_id
    return payload


def _map_nb_status_to_snipe(nb_status: str) -> str:
    mapping = {
        "active": "Ready to Deploy",
        "planned": "Pending",
        "staged": "Pending",
        "failed": "Undeployable",
        "inventory": "Archived",
        "decommissioning": "Archived",
        "offline": "Undeployable",
    }
    return mapping.get(nb_status, "Ready to Deploy")


# ── Snipe-IT Asset → NetBox Device ────────────────────────────
def snipeit_asset_to_netbox_device(asset: dict, device_type_id: int, role_id: int, site_id: int) -> dict:
    return {
        "name": asset.get("name", "Sin nombre"),
        "device_type": device_type_id,
        "role": role_id,
        "site": site_id,
        "serial": asset.get("serial", ""),
        "status": _map_snipe_status_to_nb(asset.get("status_label", {}).get("status_meta", "deployable")),
        "comments": f"Sincronizado desde Snipe-IT. ID Snipe-IT: {asset.get('id')}",
    }


def _map_snipe_status_to_nb(snipe_meta: str) -> str:
    mapping = {
        "deployable": "active",
        "deployed": "active",
        "undeployable": "failed",
        "archived": "decommissioning",
        "requestable": "staged",
    }
    return mapping.get(snipe_meta, "active")


# ── NetBox Site → Snipe-IT Location ───────────────────────────
def netbox_site_to_snipeit_location(site: dict) -> dict:
    return {
        "name": site.get("name", "Sin nombre"),
        "address": site.get("physical_address", ""),
        "city": site.get("name", ""),
        "country": "BO",
    }


# ── Snipe-IT Location → NetBox Site ───────────────────────────
def snipeit_location_to_netbox_site(location: dict) -> dict:
    name = location.get("name", "Sin nombre")
    return {
        "name": name,
        "slug": name.lower().replace(" ", "-").replace("_", "-"),
        "physical_address": location.get("address", ""),
        "status": "active",
    }