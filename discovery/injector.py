"""
discovery/injector.py
"""
import logging
from sync import netbox as nb
from sync import snipeit as sn
import store

logger = logging.getLogger("injector")


def _clean_slug(text: str, max_len: int = 50) -> str:
    """Genera un slug válido para NetBox desde cualquier texto."""
    import re
    text = text.lower().strip()
    text = text.replace("á","a").replace("é","e").replace("í","i").replace("ó","o").replace("ú","u").replace("ñ","n")
    text = re.sub(r"[^a-z0-9-]", "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text[:max_len] or "generic"


def _clean_model_name(name: str) -> str:
    """Limpia el nombre del modelo para que NetBox lo acepte."""
    if not name or not name.strip():
        return "PC Generica"
    name = name.strip()
    # Si el nombre es muy corto o parece un hostname, usar genérico
    if len(name) < 3 or name.replace("-","").replace("_","").isdigit():
        return "PC Generica"
    # Limitar largo
    return name[:100]

_snipe_status_id = None
_bootstrap_done  = False

# Mapeo fijo de categorías base → IDs conocidos en tu instalación
_CAT_MAP = {
    "Equipos Windows":   2,
    "Equipos Linux":     3,
    "Equipos":           4,
    "Dispositivos de Red": 5,
}
_MAN_MAP = {
    "genérico": 1, "generic": 1,
    "dell": 2, "hp": 3, "lenovo": 4, "asrock": 5,
}


def _bootstrap_snipeit():
    """Verifica que existan datos base en Snipe-IT. Solo corre una vez."""
    global _bootstrap_done
    if _bootstrap_done:
        return

    # Categorías Asset requeridas
    cats = sn._get("categories", {"limit": 100})
    existing_cats = {c["name"]: c["id"] for c in (cats.get("rows") or [])}
    for name, cat_type in [
        ("Equipos Windows", "asset"), ("Equipos Linux", "asset"),
        ("Equipos", "asset"), ("Dispositivos de Red", "asset"),
    ]:
        if name not in existing_cats:
            r = sn._post("categories", {"name": name, "category_type": cat_type})
            if r and r.get("status") == "success":
                _CAT_MAP[name] = r["payload"]["id"]
                logger.info(f"Categoría creada: {name} → ID {_CAT_MAP[name]}")
        else:
            _CAT_MAP[name] = existing_cats[name]

    # Manufacturers requeridos
    mans = sn._get("manufacturers", {"limit": 100})
    existing_mans = {m["name"].lower(): m["id"] for m in (mans.get("rows") or [])}
    for name in ["Genérico", "Dell", "HP", "Lenovo", "ASRock"]:
        key = name.lower()
        if key not in existing_mans:
            r = sn._post("manufacturers", {"name": name})
            if r and r.get("status") == "success":
                _MAN_MAP[key] = r["payload"]["id"]
        else:
            _MAN_MAP[key] = existing_mans[key]

    _bootstrap_done = True
    logger.info("Bootstrap Snipe-IT completado.")


def _get_cat_id(os_name: str) -> int:
    _bootstrap_snipeit()
    if "windows" in os_name.lower():
        return _CAT_MAP.get("Equipos Windows", 4)
    if "linux" in os_name.lower():
        return _CAT_MAP.get("Equipos Linux", 4)
    return _CAT_MAP.get("Equipos", 4)


def _get_man_id(manuf: str) -> int:
    _bootstrap_snipeit()
    key = (manuf or "").lower().strip()
    # Buscar coincidencia parcial
    for k, v in _MAN_MAP.items():
        if k in key or key in k:
            return v
    return _MAN_MAP.get("genérico", 1)


def _get_deployable_status_id() -> int:
    global _snipe_status_id
    if _snipe_status_id:
        return _snipe_status_id

    data = sn._get("statuslabels", {"limit": 50})
    rows = data.get("rows", []) if data else []

    # Buscar por status_meta primero
    # La API devuelve el campo como "type", no "status_meta"
    for s in rows:
        if s.get("type") == "deployable" or s.get("status_meta") == "deployable":
            _snipe_status_id = s["id"]
            logger.info(f"Status deployable encontrado: {s['id']} ({s['name']})")
            return _snipe_status_id

    # Buscar por nombre como fallback
    preferred = ["ready to deploy", "listo", "disponible", "deployable", "activo"]
    for s in rows:
        name_lower = s.get("name", "").lower()
        for p in preferred:
            if p in name_lower:
                _snipe_status_id = s["id"]
                logger.info(f"Status seleccionado por nombre: {s['id']} ({s['name']})")
                return _snipe_status_id

    # Último recurso: primer status disponible
    if rows:
        _snipe_status_id = rows[0]["id"]
        logger.warning(f"Usando primer status: {rows[0]['id']} ({rows[0]['name']})")
        return _snipe_status_id

    return 2  # fallback hardcodeado para tu instalación


def inject_host(specs: dict) -> dict:
    name = specs.get("hostname", specs.get("ip", "desconocido"))
    ip   = specs.get("ip", "")

    result = {"hostname": name, "ip": ip, "netbox": None, "snipeit": None}
    store.add_log("info", "system", f"💻 Procesando host: {name} ({ip})")

    try:
        result["snipeit"] = _inject_snipeit(specs)
    except Exception as e:
        store.add_log("error", "snipeit", f"❌ Error inyectando {name} en Snipe-IT: {e}")
        logger.exception(f"inject_snipeit falló para {name}")

    try:
        result["netbox"] = _inject_netbox(specs)
    except Exception as e:
        store.add_log("error", "netbox", f"❌ Error inyectando {name} en NetBox: {e}")
        logger.exception(f"inject_netbox falló para {name}")

    return result


def _inject_snipeit(specs: dict):
    name       = specs.get("hostname", specs.get("ip", "desconocido"))
    ip         = specs.get("ip", "")
    serial     = specs.get("serial", "")
    os_name    = specs.get("os", "")
    model_name = specs.get("model", "PC")
    manuf      = specs.get("manufacturer", "Genérico")
    ram        = specs.get("ram_gb", "?")
    cpu        = specs.get("cpu", "")
    disk       = specs.get("disk", "")

    # Bootstrap garantiza que existan categorías y manufacturers
    _bootstrap_snipeit()
    cat_id   = _get_cat_id(os_name)
    manuf_id = _get_man_id(manuf)

    model_obj = sn.get_model_by_name(model_name)

    if not model_obj:
        r = sn._post("models", {
            "name":            model_name,
            "category_id":     cat_id,
            "manufacturer_id": manuf_id,
        })
        if r and r.get("status") == "success":
            model_obj = r.get("payload", {})
        elif r and r.get("id"):
            model_obj = r
        else:
            store.add_log("error", "snipeit", f"No se pudo crear model '{model_name}': {r}")
            return None

    model_id = model_obj.get("id")
    if not model_id:
        store.add_log("error", "snipeit", f"model_id vacío para '{model_name}'")
        return None

    status_id = _get_deployable_status_id()
    notes     = f"OS: {os_name} | CPU: {cpu} | RAM: {ram} GB | Disco: {disk} | IP: {ip}"

    # asset_tag es obligatorio en Snipe-IT
    asset_tag = f"HRM-{ip.replace('.', '')}" if ip else f"HRM-{name[:10].upper()}"

    payload = {
        "name":      name,
        "model_id":  model_id,
        "serial":    serial or f"AUTO-{ip.replace('.', '-')}",
        "status_id": status_id,
        "asset_tag": asset_tag,
        "notes":     notes,
    }

    logger.info(f"Payload Snipe-IT para {name}: {payload}")

    existing = sn.get_asset_by_name(name)
    if existing:
        r = sn.update_asset(existing["id"], payload)
        if r and r.get("status") == "success":
            store.add_log("success", "snipeit", f"🔄 Asset actualizado: {name}")
            store.increment("netbox_to_snipe")
            return {"action": "updated", "id": existing["id"]}
        store.add_log("error", "snipeit", f"❌ update falló para {name}: {r}")
        return None
    else:
        r = sn.create_asset(payload)
        logger.info(f"Respuesta create_asset {name}: {r}")
        if r and r.get("status") == "success":
            asset_id = r.get("payload", {}).get("id") or r.get("id")
            store.add_log("success", "snipeit", f"✅ Asset creado: {name}")
            store.increment("netbox_to_snipe")
            return {"action": "created", "id": asset_id}
        store.add_log("error", "snipeit", f"❌ create falló para {name}: {r}")
        return None


def _get_or_create_manufacturer(name: str) -> int:
    data = sn._get("manufacturers", {"search": name, "limit": 10})
    if data and data.get("rows"):
        for m in data["rows"]:
            if m.get("name", "").lower() == name.lower():
                return m["id"]
    r = sn._post("manufacturers", {"name": name})
    if r and r.get("status") == "success":
        return r.get("payload", {}).get("id", 1)
    if r and r.get("id"):
        return r["id"]
    return 1


def _inject_netbox(specs: dict):
    name       = specs.get("hostname", specs.get("ip", "desconocido"))
    ip         = specs.get("ip", "")
    serial     = specs.get("serial", "")
    model_name = specs.get("model", "PC")
    manuf      = specs.get("manufacturer", "")
    os_name    = specs.get("os", "")

    site = nb.get_site_by_name("Descubiertos")
    if not site:
        site = nb.create_site({"name": "Descubiertos", "slug": "descubiertos", "status": "active"})
    site_id = site.get("id") if site else None
    if not site_id:
        store.add_log("error", "netbox", f"No se pudo obtener site para {name}")
        return None

    role    = nb.get_or_create_device_role("Endpoint")
    role_id = role.get("id") if role else None

    nb_manuf = _get_or_create_nb_manufacturer(manuf or "Genérico")
    manuf_id = nb_manuf.get("id") if nb_manuf else None

    # Limpiar nombre del modelo antes de enviarlo a NetBox
    clean_model = _clean_model_name(model_name)
    dt = nb.get_device_type_by_model(clean_model)
    if not dt:
        # Intentar con el modelo limpio
        slug = _clean_slug(clean_model)
        r = nb._post("dcim/device-types/", {
            "model":        clean_model,
            "slug":         slug,
            "manufacturer": manuf_id,
        })
        if r and r.get("id"):
            dt = r
        else:
            # Último recurso: usar "PC Generica"
            store.add_log("warning", "netbox", f"Device type '{clean_model}' falló, usando genérico para {name}")
            dt = nb.get_device_type_by_model("PC Generica")
            if not dt:
                dt = nb._post("dcim/device-types/", {
                    "model":        "PC Generica",
                    "slug":         "pc-generica",
                    "manufacturer": manuf_id,
                })
    dt_id = dt.get("id") if dt else None
    if not dt_id:
        store.add_log("error", "netbox", f"No se pudo obtener device_type para {name}, omitiendo NetBox")
        return None

    platform_id = _get_or_create_nb_platform(os_name)
    payload = {
        "name":        name,
        "device_type": dt_id,
        "role":        role_id,
        "site":        site_id,
        "serial":      serial or "",
        "status":      "active",
        "platform":    platform_id,
        "comments":    f"CPU: {specs.get('cpu','')} | RAM: {specs.get('ram_gb','')} GB",
    }

    existing = nb.get_device_by_name(name)
    if existing:
        r = nb.update_device(existing["id"], payload)
        if r and r.get("id"):
            if ip: _assign_ip_netbox(ip, r["id"])
            store.add_log("success", "netbox", f"🔄 Device actualizado: {name}")
            store.increment("snipe_to_netbox")
            return {"action": "updated", "id": r["id"]}
    else:
        r = nb.create_device(payload)
        if r and r.get("id"):
            if ip: _assign_ip_netbox(ip, r["id"])
            store.add_log("success", "netbox", f"✅ Device creado: {name}")
            store.increment("snipe_to_netbox")
            return {"action": "created", "id": r["id"]}

    store.add_log("error", "netbox", f"❌ Falló crear device {name}: {r}")
    return None


def _get_or_create_nb_manufacturer(name: str) -> dict:
    if not name or not name.strip():
        name = "Genérico"
    name = name.strip()[:100]
    data = nb._get("dcim/manufacturers/", {"name": name})
    if data and data.get("results"):
        return data["results"][0]
    slug = _clean_slug(name)
    r = nb._post("dcim/manufacturers/", {"name": name, "slug": slug})
    return r or {}


def _get_or_create_nb_platform(os_name: str):
    if not os_name:
        return None
    # Normalizar nombre largo de OS a algo manejable
    name  = os_name.strip()[:100]
    slug  = _clean_slug(name)
    if not slug:
        return None
    data = nb._get("dcim/platforms/", {"slug": slug})
    if data and data.get("results"):
        return data["results"][0]["id"]
    # Buscar también por nombre
    data2 = nb._get("dcim/platforms/", {"name": name})
    if data2 and data2.get("results"):
        return data2["results"][0]["id"]
    r = nb._post("dcim/platforms/", {"name": name, "slug": slug})
    return r.get("id") if r else None


def _assign_ip_netbox(ip: str, device_id: int):
    address = f"{ip}/32"
    data = nb._get("ipam/ip-addresses/", {"address": address})
    if not (data and data.get("results")):
        nb._post("ipam/ip-addresses/", {
            "address":     address,
            "status":      "active",
            "description": "Descubierto por Hermes",
        })