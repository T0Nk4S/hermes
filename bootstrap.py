"""
bootstrap.py
Crea los datos base necesarios en Snipe-IT y NetBox para que
Hermes pueda inyectar assets sin errores.
Se llama desde la UI con el botón "Inicializar Sistemas".
"""
import logging
from sync import netbox as nb
from sync import snipeit as sn
import store

logger = logging.getLogger("bootstrap")


def run_bootstrap() -> dict:
    """Ejecuta el bootstrap completo en ambos sistemas."""
    store.add_log("info", "system", "🚀 Iniciando bootstrap de sistemas...")
    result = {"snipeit": {}, "netbox": {}, "errors": []}

    _bootstrap_snipeit(result)
    _bootstrap_netbox(result)

    if result["errors"]:
        store.add_log("warning", "system", f"⚠️ Bootstrap finalizado con {len(result['errors'])} advertencias.")
    else:
        store.add_log("success", "system", "✅ Bootstrap completado. Ambos sistemas listos.")

    return result


# ══════════════════════════════════════════════════════════════
# SNIPE-IT BOOTSTRAP
# ══════════════════════════════════════════════════════════════
def _bootstrap_snipeit(result: dict):
    store.add_log("info", "snipeit", "🔧 Configurando Snipe-IT...")
    created = {"categories": [], "manufacturers": [], "models": []}

    # ── Categorías ────────────────────────────────────────────
    cats_needed = [
        ("Equipos Windows",    "asset"),
        ("Equipos Linux",      "asset"),
        ("Equipos",            "asset"),
        ("Dispositivos de Red","asset"),
        ("Servidores",         "asset"),
        ("Impresoras",         "asset"),
        ("Accesorios",         "accessory"),
    ]
    existing_cats = _get_snipe_existing("categories", "rows", "name")

    for name, cat_type in cats_needed:
        if name in existing_cats:
            continue
        r = sn._post("categories", {"name": name, "category_type": cat_type})
        if r and r.get("status") == "success":
            created["categories"].append(name)
            store.add_log("success", "snipeit", f"📁 Categoría creada: {name}")
        else:
            msg = f"No se pudo crear categoría '{name}': {r}"
            result["errors"].append(msg)
            store.add_log("error", "snipeit", f"❌ {msg}")

    # ── Manufacturers ─────────────────────────────────────────
    mans_needed = [
        "Genérico", "Dell", "HP", "Lenovo", "ASRock",
        "Apple", "Asus", "Acer", "MSI", "Cisco",
        "Ubiquiti", "MikroTik", "TP-Link", "Samsung", "Logitech",
    ]
    existing_mans = _get_snipe_existing("manufacturers", "rows", "name")

    for name in mans_needed:
        if name in existing_mans:
            continue
        r = sn._post("manufacturers", {"name": name})
        if r and r.get("status") == "success":
            created["manufacturers"].append(name)
            store.add_log("success", "snipeit", f"🏭 Manufacturer creado: {name}")
        else:
            msg = f"No se pudo crear manufacturer '{name}': {r}"
            result["errors"].append(msg)
            store.add_log("error", "snipeit", f"❌ {msg}")

    # ── Modelos base ──────────────────────────────────────────
    # Re-leer categorías y manufacturers con IDs actualizados
    cats_data  = sn._get("categories",    {"limit": 100})
    mans_data  = sn._get("manufacturers", {"limit": 100})
    cat_map    = {c["name"]: c["id"] for c in (cats_data.get("rows")  or [])}
    man_map    = {m["name"]: m["id"] for m in (mans_data.get("rows") or [])}

    models_needed = [
        ("PC Genérica",          "Equipos",             "Genérico"),
        ("Laptop Genérica",      "Equipos",             "Genérico"),
        ("Servidor Genérico",    "Servidores",          "Genérico"),
        ("Switch Genérico",      "Dispositivos de Red", "Genérico"),
        ("Router Genérico",      "Dispositivos de Red", "Genérico"),
        ("Impresora Genérica",   "Impresoras",          "Genérico"),
        ("PC Windows",           "Equipos Windows",     "Genérico"),
        ("PC Linux",             "Equipos Linux",       "Genérico"),
    ]
    existing_models = _get_snipe_existing("models", "rows", "name")

    for model_name, cat_name, man_name in models_needed:
        if model_name in existing_models:
            continue
        cat_id = cat_map.get(cat_name)
        man_id = man_map.get(man_name)
        if not cat_id or not man_id:
            msg = f"Falta cat/man para modelo '{model_name}'"
            result["errors"].append(msg)
            continue
        r = sn._post("models", {
            "name":            model_name,
            "category_id":     cat_id,
            "manufacturer_id": man_id,
        })
        if r and r.get("status") == "success":
            created["models"].append(model_name)
            store.add_log("success", "snipeit", f"📦 Modelo creado: {model_name}")
        else:
            msg = f"No se pudo crear modelo '{model_name}': {r}"
            result["errors"].append(msg)
            store.add_log("error", "snipeit", f"❌ {msg}")

    result["snipeit"] = {
        "categories_created":    created["categories"],
        "manufacturers_created": created["manufacturers"],
        "models_created":        created["models"],
    }
    store.add_log("success", "snipeit",
        f"✅ Snipe-IT: {len(created['categories'])} categorías, "
        f"{len(created['manufacturers'])} manufacturers, "
        f"{len(created['models'])} modelos creados."
    )


# ══════════════════════════════════════════════════════════════
# NETBOX BOOTSTRAP
# ══════════════════════════════════════════════════════════════
def _bootstrap_netbox(result: dict):
    store.add_log("info", "netbox", "🔧 Configurando NetBox...")
    created = {"sites": [], "roles": [], "manufacturers": [], "device_types": [], "platforms": []}

    # ── Sites ─────────────────────────────────────────────────
    sites_needed = [
        ("Sede Principal", "sede-principal"),
        ("Descubiertos",   "descubiertos"),
        ("Datacenter",     "datacenter"),
    ]
    existing_sites = _get_netbox_existing("dcim/sites/", "name")

    for name, slug in sites_needed:
        if name in existing_sites:
            continue
        r = nb._post("dcim/sites/", {"name": name, "slug": slug, "status": "active"})
        if r and r.get("id"):
            created["sites"].append(name)
            store.add_log("success", "netbox", f"📍 Site creado: {name}")
        else:
            msg = f"No se pudo crear site '{name}': {r}"
            result["errors"].append(msg)
            store.add_log("error", "netbox", f"❌ {msg}")

    # ── Device Roles ──────────────────────────────────────────
    roles_needed = [
        ("Servidor",      "servidor",      "4CAF50"),
        ("Endpoint",      "endpoint",      "2196F3"),
        ("Switch",        "switch",        "FF9800"),
        ("Router",        "router",        "9C27B0"),
        ("Firewall",      "firewall",      "F44336"),
        ("Access Point",  "access-point",  "00BCD4"),
        ("Impresora",     "impresora",     "795548"),
        ("Sin clasificar","sin-clasificar","9E9E9E"),
    ]
    existing_roles = _get_netbox_existing("dcim/device-roles/", "name")

    for name, slug, color in roles_needed:
        if name in existing_roles:
            continue
        r = nb._post("dcim/device-roles/", {"name": name, "slug": slug, "color": color})
        if r and r.get("id"):
            created["roles"].append(name)
            store.add_log("success", "netbox", f"🎭 Rol creado: {name}")
        else:
            msg = f"No se pudo crear rol '{name}': {r}"
            result["errors"].append(msg)

    # ── Manufacturers ─────────────────────────────────────────
    mans_needed = [
        ("Genérico",  "generico"),
        ("Dell",      "dell"),
        ("HP",        "hp"),
        ("Lenovo",    "lenovo"),
        ("ASRock",    "asrock"),
        ("Cisco",     "cisco"),
        ("Ubiquiti",  "ubiquiti"),
        ("MikroTik",  "mikrotik"),
        ("TP-Link",   "tp-link"),
        ("Apple",     "apple"),
    ]
    existing_mans = _get_netbox_existing("dcim/manufacturers/", "name")

    for name, slug in mans_needed:
        if name in existing_mans:
            continue
        r = nb._post("dcim/manufacturers/", {"name": name, "slug": slug})
        if r and r.get("id"):
            created["manufacturers"].append(name)
            store.add_log("success", "netbox", f"🏭 Manufacturer creado: {name}")
        else:
            msg = f"No se pudo crear manufacturer '{name}': {r}"
            result["errors"].append(msg)

    # ── Device Types ──────────────────────────────────────────
    mans_data = nb._get("dcim/manufacturers/", {"limit": 100})
    man_map   = {m["name"]: m["id"] for m in (mans_data.get("results") or [])}
    gen_id    = man_map.get("Genérico") or man_map.get("generico")

    types_needed = [
        ("PC Genérica",       "pc-generica",       "Genérico"),
        ("Laptop Genérica",   "laptop-generica",   "Genérico"),
        ("Servidor Genérico", "servidor-generico", "Genérico"),
        ("Switch Genérico",   "switch-generico",   "Genérico"),
        ("Router Genérico",   "router-generico",   "Genérico"),
        ("PC Windows",        "pc-windows",        "Genérico"),
        ("PC Linux",          "pc-linux",          "Genérico"),
    ]
    existing_types = _get_netbox_existing("dcim/device-types/", "model")

    for model, slug, man_name in types_needed:
        if model in existing_types:
            continue
        man_id = man_map.get(man_name) or gen_id
        if not man_id:
            continue
        r = nb._post("dcim/device-types/", {
            "model":        model,
            "slug":         slug,
            "manufacturer": man_id,
        })
        if r and r.get("id"):
            created["device_types"].append(model)
            store.add_log("success", "netbox", f"🖥️ Device type creado: {model}")
        else:
            msg = f"No se pudo crear device type '{model}': {r}"
            result["errors"].append(msg)

    # ── Platforms (OS) ────────────────────────────────────────
    platforms_needed = [
        ("Windows 10",  "windows-10"),
        ("Windows 11",  "windows-11"),
        ("Windows Server 2019", "windows-server-2019"),
        ("Ubuntu",      "ubuntu"),
        ("Debian",      "debian"),
        ("Fedora",      "fedora"),
        ("CentOS",      "centos"),
        ("Linux",       "linux"),
    ]
    existing_plat = _get_netbox_existing("dcim/platforms/", "name")

    for name, slug in platforms_needed:
        if name in existing_plat:
            continue
        r = nb._post("dcim/platforms/", {"name": name, "slug": slug})
        if r and r.get("id"):
            created["platforms"].append(name)
            store.add_log("success", "netbox", f"💿 Platform creada: {name}")

    result["netbox"] = {
        "sites_created":        created["sites"],
        "roles_created":        created["roles"],
        "manufacturers_created":created["manufacturers"],
        "device_types_created": created["device_types"],
        "platforms_created":    created["platforms"],
    }
    store.add_log("success", "netbox",
        f"✅ NetBox: {len(created['sites'])} sites, "
        f"{len(created['roles'])} roles, "
        f"{len(created['manufacturers'])} manufacturers, "
        f"{len(created['device_types'])} device types creados."
    )


# ══════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════
def _get_snipe_existing(endpoint: str, rows_key: str, name_key: str) -> set:
    data = sn._get(endpoint, {"limit": 200})
    return {item[name_key] for item in (data.get(rows_key) or [])}


def _get_netbox_existing(endpoint: str, name_key: str) -> set:
    data = nb._get(endpoint, {"limit": 200})
    return {item[name_key] for item in (data.get("results") or [])}
