"""
engine.py
Orquesta la sincronización bidireccional NetBox ↔ Snipe-IT.
"""
import logging
from sync import netbox as nb
from sync import snipeit as sn
from sync import mapper
import store

logger = logging.getLogger("engine")


# ══════════════════════════════════════════════════════════════
# SINCRONIZACIÓN COMPLETA
# ══════════════════════════════════════════════════════════════
def full_sync():
    store.add_log("info", "system", "🔄 Iniciando sincronización completa...")
    sync_locations()
    sync_netbox_to_snipeit()
    sync_snipeit_to_netbox()
    store.add_log("success", "system", "✅ Sincronización completa finalizada.")


# ══════════════════════════════════════════════════════════════
# UBICACIONES: NetBox Sites ↔ Snipe-IT Locations
# ══════════════════════════════════════════════════════════════
def sync_locations():
    store.add_log("info", "system", "📍 Sincronizando ubicaciones...")

    # NetBox → Snipe-IT
    sites = nb.get_sites()
    snipe_locations = sn.get_locations()
    snipe_names = {loc["name"] for loc in snipe_locations}

    for site in sites:
        if site["name"] not in snipe_names:
            payload = mapper.netbox_site_to_snipeit_location(site)
            result = sn.create_location(payload)
            if result and result.get("status") == "success":
                store.add_log("success", "netbox", f"📍 Location creada en Snipe-IT: {site['name']}")
                store.increment("locations_synced")
            else:
                store.add_log("error", "netbox", f"❌ Error creando location '{site['name']}' en Snipe-IT")

    # Snipe-IT → NetBox
    nb_sites = nb.get_sites()
    nb_names = {s["name"] for s in nb_sites}
    locations = sn.get_locations()

    for loc in locations:
        if loc["name"] not in nb_names:
            payload = mapper.snipeit_location_to_netbox_site(loc)
            result = nb.create_site(payload)
            if result and result.get("id"):
                store.add_log("success", "snipeit", f"📍 Site creado en NetBox: {loc['name']}")
                store.increment("locations_synced")
            else:
                store.add_log("error", "snipeit", f"❌ Error creando site '{loc['name']}' en NetBox")


# ══════════════════════════════════════════════════════════════
# NETBOX → SNIPE-IT: Dispositivos
# ══════════════════════════════════════════════════════════════
def sync_netbox_to_snipeit():
    store.add_log("info", "netbox", "➡️  NetBox → Snipe-IT: sincronizando dispositivos...")
    devices = nb.get_devices()

    if not devices:
        store.add_log("warning", "netbox", "⚠️  No se encontraron dispositivos en NetBox.")
        return

    # Precarga de locations de Snipe-IT
    snipe_locs = {loc["name"]: loc["id"] for loc in sn.get_locations()}

    for device in devices:
        name = device.get("name", "")
        if not name:
            continue

        # Obtener o crear model en Snipe-IT
        model_name = device.get("device_type", {}).get("model", "Generic")
        category = sn.get_or_create_category("Dispositivos de Red")
        category_id = category.get("id", 1) if category else 1
        model = sn.get_or_create_model(model_name, category_id=category_id)
        model_id = model.get("id") if model else None

        if not model_id:
            store.add_log("error", "netbox", f"❌ No se pudo obtener model_id para '{name}'")
            continue

        # Ubicación
        site_name = device.get("site", {}).get("name", "") if device.get("site") else ""
        location_id = snipe_locs.get(site_name)

        # Verificar si ya existe
        existing = sn.get_asset_by_name(name)
        payload = mapper.netbox_device_to_snipeit_asset(device, model_id, location_id)

        if existing:
            result = sn.update_asset(existing["id"], payload)
            if result and result.get("status") == "success":
                store.add_log("success", "netbox", f"🔄 Asset actualizado en Snipe-IT: {name}")
                store.increment("netbox_to_snipe")
        else:
            result = sn.create_asset(payload)
            if result and result.get("status") == "success":
                store.add_log("success", "netbox", f"✅ Asset creado en Snipe-IT: {name}")
                store.increment("netbox_to_snipe")
            else:
                store.add_log("error", "netbox", f"❌ Error creando asset '{name}' en Snipe-IT: {result}")


# ══════════════════════════════════════════════════════════════
# SNIPE-IT → NETBOX: Assets
# ══════════════════════════════════════════════════════════════
def sync_snipeit_to_netbox():
    store.add_log("info", "snipeit", "⬅️  Snipe-IT → NetBox: sincronizando assets...")
    assets = sn.get_assets()

    if not assets:
        store.add_log("warning", "snipeit", "⚠️  No se encontraron assets en Snipe-IT.")
        return

    # Precarga de sites de NetBox
    nb_sites = {s["name"]: s["id"] for s in nb.get_sites()}
    roles = nb.get_device_roles()
    default_role = roles[0] if roles else nb.get_or_create_device_role("Sin clasificar")
    role_id = default_role["id"] if default_role else None

    # Precarga device types NetBox
    nb_device_types = {dt["model"]: dt["id"] for dt in nb.get_device_types()}

    for asset in assets:
        name = asset.get("name", "")
        if not name:
            continue

        # Device type
        model_name = asset.get("model", {}).get("name", "Generic") if asset.get("model") else "Generic"
        device_type_id = nb_device_types.get(model_name)
        if not device_type_id:
            store.add_log("warning", "snipeit", f"⚠️  Device type '{model_name}' no existe en NetBox, omitiendo '{name}'")
            continue

        # Site
        location_name = asset.get("location", {}).get("name", "") if asset.get("location") else ""
        site_id = nb_sites.get(location_name)
        if not site_id:
            store.add_log("warning", "snipeit", f"⚠️  Site '{location_name}' no existe en NetBox, omitiendo '{name}'")
            continue

        existing = nb.get_device_by_name(name)
        payload = mapper.snipeit_asset_to_netbox_device(asset, device_type_id, role_id, site_id)

        if existing:
            result = nb.update_device(existing["id"], payload)
            if result and result.get("id"):
                store.add_log("success", "snipeit", f"🔄 Device actualizado en NetBox: {name}")
                store.increment("snipe_to_netbox")
        else:
            result = nb.create_device(payload)
            if result and result.get("id"):
                store.add_log("success", "snipeit", f"✅ Device creado en NetBox: {name}")
                store.increment("snipe_to_netbox")
            else:
                store.add_log("error", "snipeit", f"❌ Error creando device '{name}' en NetBox")


# ══════════════════════════════════════════════════════════════
# WEBHOOK HANDLERS
# ══════════════════════════════════════════════════════════════
def handle_netbox_webhook(event: str, data: dict):
    """Procesa eventos de webhook provenientes de NetBox."""
    model = data.get("model", "")
    obj = data.get("data", {})
    name = obj.get("name", "desconocido")

    store.add_log("info", "netbox", f"📨 Webhook NetBox recibido: {event} / {model} / {name}")

    if model == "dcim.device":
        if event in ("created", "updated"):
            _handle_nb_device_upsert(obj)
        elif event == "deleted":
            store.add_log("warning", "netbox", f"🗑️  Device eliminado en NetBox: {name} (no se borra en Snipe-IT automáticamente)")

    elif model == "dcim.site":
        if event in ("created", "updated"):
            existing = sn.get_location_by_name(name)
            payload = mapper.netbox_site_to_snipeit_location(obj)
            if existing:
                sn.update_asset(existing["id"], payload)
                store.add_log("success", "netbox", f"🔄 Location actualizada en Snipe-IT: {name}")
            else:
                sn.create_location(payload)
                store.add_log("success", "netbox", f"✅ Location creada en Snipe-IT: {name}")
            store.increment("locations_synced")


def handle_snipeit_webhook(event: str, data: dict):
    """Procesa eventos de webhook provenientes de Snipe-IT."""
    name = data.get("name", "desconocido")
    store.add_log("info", "snipeit", f"📨 Webhook Snipe-IT recibido: {event} / {name}")

    if "asset" in event.lower() or "hardware" in event.lower():
        if event in ("asset.created", "asset.updated", "hardware.created", "hardware.updated"):
            store.add_log("info", "snipeit", f"🔄 Asset '{name}' actualizado vía webhook")
            store.increment("snipe_to_netbox")
        elif "deleted" in event:
            store.add_log("warning", "snipeit", f"🗑️  Asset eliminado en Snipe-IT: {name}")

    elif "location" in event.lower():
        existing = nb.get_site_by_name(name)
        payload = mapper.snipeit_location_to_netbox_site(data)
        if existing:
            nb.update_device(existing["id"], payload)
        else:
            nb.create_site(payload)
        store.add_log("success", "snipeit", f"📍 Site sincronizado en NetBox: {name}")
        store.increment("locations_synced")