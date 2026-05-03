"""
discovery/injector.py
Inyecta hosts en Snipe-IT y NetBox.

Consolida:
  · inject_host()      → asset base Snipe-IT + NetBox  (original)
  · _inject_full()     → componentes, accesorios, consumibles (antes full_injector.py)
  · _do_licenses()     → licencias OS + apps comerciales (antes license_injector.py)
"""

import logging
import re
from sync import netbox as nb
from sync import snipeit as sn
import store

logger = logging.getLogger("injector")


# ══════════════════════════════════════════════════════════════
# HELPERS GENERALES
# ══════════════════════════════════════════════════════════════

def _clean_slug(text: str, max_len: int = 50) -> str:
    text = text.lower().strip()
    for a, b in [("á","a"),("é","e"),("í","i"),("ó","o"),("ú","u"),("ñ","n")]:
        text = text.replace(a, b)
    text = re.sub(r"[^a-z0-9-]", "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text[:max_len] or "generic"


def _clean_model_name(name: str) -> str:
    if not name or not name.strip():
        return "PC Generica"
    name = name.strip()
    if len(name) < 3 or name.replace("-","").replace("_","").isdigit():
        return "PC Generica"
    return name[:100]


# ══════════════════════════════════════════════════════════════
# CACHÉ DE IDs
# ══════════════════════════════════════════════════════════════

_snipe_status_id : int | None = None
_bootstrap_done  : bool       = False

_CAT_MAP: dict[str, int] = {
    "Equipos Windows": 2, "Equipos Linux": 3,
    "Equipos": 4,         "Dispositivos de Red": 5,
}
_MAN_MAP: dict[str, int] = {
    "genérico": 1, "generic": 1,
    "dell": 2, "hp": 3, "lenovo": 4, "asrock": 5,
}
_comp_cat_cache : dict[str, int] = {}
_acc_cat_cache  : dict[str, int] = {}
_cons_cat_cache : dict[str, int] = {}
_lic_man_cache  : dict[str, int] = {}
_admin_user_id  : int | None     = None   # ID del admin para checkout de accesorios


# ══════════════════════════════════════════════════════════════
# BOOTSTRAP MÍNIMO
# ══════════════════════════════════════════════════════════════

def _bootstrap_snipeit():
    global _bootstrap_done
    if _bootstrap_done:
        return

    cats = sn._get("categories", {"limit": 100})
    existing_cats = {c["name"]: c["id"] for c in (cats.get("rows") or [])}
    for name, cat_type in [
        ("Equipos Windows","asset"), ("Equipos Linux","asset"),
        ("Equipos","asset"),         ("Dispositivos de Red","asset"),
    ]:
        if name not in existing_cats:
            r = sn._post("categories", {"name": name, "category_type": cat_type})
            if r and r.get("status") == "success":
                _CAT_MAP[name] = r["payload"]["id"]
        else:
            _CAT_MAP[name] = existing_cats[name]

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
    logger.info("Bootstrap mínimo Snipe-IT completado.")


def _get_cat_id(os_name: str) -> int:
    _bootstrap_snipeit()
    os_lower = os_name.lower()
    if "windows" in os_lower: return _CAT_MAP.get("Equipos Windows", 4)
    if "linux"   in os_lower: return _CAT_MAP.get("Equipos Linux",   4)
    return _CAT_MAP.get("Equipos", 4)


def _get_man_id(manuf: str) -> int:
    _bootstrap_snipeit()
    key = (manuf or "").lower().strip()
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
    for s in rows:
        if s.get("type") == "deployable" or s.get("status_meta") == "deployable":
            _snipe_status_id = s["id"]
            return _snipe_status_id
    preferred = ["ready to deploy", "listo", "disponible", "deployable", "activo"]
    for s in rows:
        if any(p in s.get("name","").lower() for p in preferred):
            _snipe_status_id = s["id"]
            return _snipe_status_id
    if rows:
        _snipe_status_id = rows[0]["id"]
        return _snipe_status_id
    return 2


def _get_admin_user_id() -> int | None:
    """Busca el usuario admin en Snipe-IT y cachea su ID."""
    global _admin_user_id
    if _admin_user_id:
        return _admin_user_id

    # Intentar por username "admin" primero
    for username in ("admin", "snipeit", "hermes"):
        data = sn._get("users", {"search": username, "limit": 10})
        for row in (data or {}).get("rows", []):
            if row.get("username", "").lower() == username:
                _admin_user_id = row["id"]
                logger.info(f"Admin user encontrado: {username} → ID {_admin_user_id}")
                return _admin_user_id

    # Fallback: primer usuario activo que exista
    data = sn._get("users", {"limit": 5})
    rows = (data or {}).get("rows", [])
    if rows:
        _admin_user_id = rows[0]["id"]
        logger.warning(f"Usando primer usuario disponible: ID {_admin_user_id}")
        return _admin_user_id

    logger.error("No se encontró ningún usuario en Snipe-IT para checkout de accesorios")
    return None


# ══════════════════════════════════════════════════════════════
# ENTRADA PRINCIPAL
# ══════════════════════════════════════════════════════════════

def inject_host(specs: dict) -> dict:
    """
    Pipeline completo:
      1. Asset base en Snipe-IT + device en NetBox
      2. Componentes, accesorios, consumibles y licencias en Snipe-IT
    """
    name = specs.get("hostname", specs.get("ip", "desconocido"))
    ip   = specs.get("ip", "")
    result = {"hostname": name, "ip": ip, "netbox": None, "snipeit": None}
    store.add_log("info", "system", f"💻 Procesando host: {name} ({ip})")

    # Separar campos del agente v2 antes de pasar el payload al injector base
    extra = {
        "components":  specs.pop("components",  []),
        "peripherals": specs.pop("peripherals", []),
        "monitors":    specs.pop("monitors",    []),
        "printers":    specs.pop("printers",    []),
        "software":    specs.pop("software",    []),
        "licenses":    specs.pop("licenses",    []),
        "os_license":  specs.pop("os_license",  None),
        "consumables": specs.pop("consumables", []),
        "network":     specs.pop("network",     {}),
    }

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

    asset_id = (result.get("snipeit") or {}).get("id")
    if asset_id and any(v for v in extra.values() if v):
        try:
            _inject_full(extra, asset_id, name)
        except Exception as e:
            store.add_log("error", "snipeit",
                f"❌ Error en inyección completa para {name}: {e}")
            logger.exception(f"_inject_full falló para {name}")

    specs.update(extra)
    return result


# ══════════════════════════════════════════════════════════════
# ASSET BASE SNIPE-IT
# ══════════════════════════════════════════════════════════════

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

    _bootstrap_snipeit()
    cat_id   = _get_cat_id(os_name)
    manuf_id = _get_man_id(manuf)

    model_obj = sn.get_model_by_name(model_name)
    if not model_obj:
        r = sn._post("models", {
            "name": model_name, "category_id": cat_id, "manufacturer_id": manuf_id,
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
    asset_tag = f"HRM-{ip.replace('.','')}" if ip else f"HRM-{name[:10].upper()}"
    notes     = f"OS: {os_name} | CPU: {cpu} | RAM: {ram} GB | Disco: {disk} | IP: {ip}"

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
        if r and r.get("status") == "success":
            asset_id = r.get("payload", {}).get("id") or r.get("id")
            store.add_log("success", "snipeit", f"✅ Asset creado: {name}")
            store.increment("netbox_to_snipe")
            return {"action": "created", "id": asset_id}
        store.add_log("error", "snipeit", f"❌ create falló para {name}: {r}")
        return None


# ══════════════════════════════════════════════════════════════
# NETBOX  (sin cambios respecto al original)
# ══════════════════════════════════════════════════════════════

def _get_or_create_manufacturer(name: str) -> int:
    data = sn._get("manufacturers", {"search": name, "limit": 10})
    if data and data.get("rows"):
        for m in data["rows"]:
            if m.get("name","").lower() == name.lower():
                return m["id"]
    r = sn._post("manufacturers", {"name": name})
    if r and r.get("status") == "success":
        return r.get("payload",{}).get("id", 1)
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
        site = nb.create_site({"name":"Descubiertos","slug":"descubiertos","status":"active"})
    site_id = site.get("id") if site else None
    if not site_id:
        store.add_log("error","netbox",f"No se pudo obtener site para {name}")
        return None

    role    = nb.get_or_create_device_role("Endpoint")
    role_id = role.get("id") if role else None
    nb_manuf = _get_or_create_nb_manufacturer(manuf or "Genérico")
    manuf_id = nb_manuf.get("id") if nb_manuf else None

    clean_model = _clean_model_name(model_name)
    dt = nb.get_device_type_by_model(clean_model)
    if not dt:
        r = nb._post("dcim/device-types/", {
            "model": clean_model, "slug": _clean_slug(clean_model),
            "manufacturer": manuf_id,
        })
        if r and r.get("id"):
            dt = r
        else:
            store.add_log("warning","netbox",
                f"Device type '{clean_model}' falló, usando genérico para {name}")
            dt = nb.get_device_type_by_model("PC Generica")
            if not dt:
                dt = nb._post("dcim/device-types/", {
                    "model":"PC Generica","slug":"pc-generica","manufacturer":manuf_id,
                })
    dt_id = dt.get("id") if dt else None
    if not dt_id:
        store.add_log("error","netbox",
            f"No se pudo obtener device_type para {name}, omitiendo NetBox")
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
            store.add_log("success","netbox",f"🔄 Device actualizado: {name}")
            store.increment("snipe_to_netbox")
            return {"action":"updated","id":r["id"]}
    else:
        r = nb.create_device(payload)
        if r and r.get("id"):
            if ip: _assign_ip_netbox(ip, r["id"])
            store.add_log("success","netbox",f"✅ Device creado: {name}")
            store.increment("snipe_to_netbox")
            return {"action":"created","id":r["id"]}

    store.add_log("error","netbox",f"❌ Falló crear device {name}: {r}")
    return None


def _get_or_create_nb_manufacturer(name: str) -> dict:
    if not name or not name.strip():
        name = "Genérico"
    name = name.strip()[:100]
    data = nb._get("dcim/manufacturers/", {"name": name})
    if data and data.get("results"):
        return data["results"][0]
    r = nb._post("dcim/manufacturers/", {"name": name, "slug": _clean_slug(name)})
    return r or {}


def _get_or_create_nb_platform(os_name: str):
    if not os_name:
        return None
    name = os_name.strip()[:100]
    slug = _clean_slug(name)
    if not slug:
        return None
    data = nb._get("dcim/platforms/", {"slug": slug})
    if data and data.get("results"):
        return data["results"][0]["id"]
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
            "address": address, "status": "active",
            "description": "Descubierto por Hermes",
        })


# ══════════════════════════════════════════════════════════════
# INYECCIÓN COMPLETA
# ══════════════════════════════════════════════════════════════

def _inject_full(extra: dict, asset_id: int, hostname: str):
    _do_components (extra.get("components",  []), asset_id)
    _do_accessories(extra.get("peripherals", []), asset_id)
    _do_accessories(extra.get("monitors",    []), asset_id)
    _do_printers   (extra.get("printers",    []), asset_id)
    _do_consumables(extra.get("consumables", []), asset_id)
    _do_licenses(
        asset_id   = asset_id,
        hostname   = hostname,
        licenses   = extra.get("licenses",   []),
        os_license = extra.get("os_license", None),
    )
    store.add_log("success", "snipeit",
        f"✅ Inyección completa finalizada para {hostname}")


# ── Mapas de categorías ───────────────────────────────────────

_COMP_CAT = {
    "ram_module": "Componentes - RAM",
    "storage":    "Componentes - Almacenamiento",
    "gpu":        "Componentes - GPU",
    "nic":        "Componentes - Red",
}
_ACC_CAT = {
    "keyboard":   "Accesorios - Teclados",
    "mouse":      "Accesorios - Mouse",
    "monitor":    "Accesorios - Monitores",
    "hub":        "Accesorios - Hubs USB",
    "webcam":     "Accesorios - Cámaras Web",
    "audio":      "Accesorios - Audio",
    "storage":    "Accesorios - Almacenamiento USB",
    "bluetooth":  "Accesorios - Bluetooth",
    "wifi":       "Accesorios - Adaptadores WiFi",
    "dongle":     "Accesorios - Dongles",
    "gamepad":    "Accesorios - Gamepads",
    "smartphone": "Accesorios - Smartphones",
    "printer":    "Impresoras",
    "peripheral": "Accesorios",
}
_CONS_CAT = {
    "battery": "Consumibles - Baterías",
    "toner":   "Consumibles - Tóner",
    "ink":     "Consumibles - Cartuchos",
}


def _get_or_create_cat(name: str, cat_type: str, cache: dict) -> int:
    if name in cache:
        return cache[name]
    data = sn._get("categories", {"search": name, "limit": 10})
    for row in (data or {}).get("rows", []):
        if row.get("name") == name:
            cache[name] = row["id"]
            return row["id"]
    r = sn._post("categories", {"name": name, "category_type": cat_type})
    if r and r.get("status") == "success":
        cid = r["payload"]["id"]
        cache[name] = cid
        return cid
    return 1


# ── Componentes ───────────────────────────────────────────────

def _do_components(components: list, asset_id: int):
    for comp in components:
        name   = comp.get("name", "").strip()
        serial = comp.get("serial", "").strip()
        if not name:
            continue
        cat_id = _get_or_create_cat(
            _COMP_CAT.get(comp.get("type",""), "Componentes"),
            "component", _comp_cat_cache
        )
        notes = _comp_notes(comp)
        existing = _find_in("components", name, serial)
        if not existing:
            payload = {"name": name, "category_id": cat_id, "qty": 1, "notes": notes}
            if serial:
                payload["serial"] = serial
            r = sn._post("components", payload)
            if not (r and r.get("status") == "success"):
                store.add_log("error","snipeit",f"❌ No se pudo crear componente '{name}': {r}")
                continue
            comp_id = r.get("payload",{}).get("id")
            if not comp_id:
                continue
            store.add_log("success","snipeit",f"🔩 Componente creado: {name}")
        else:
            comp_id = existing["id"]

        sn._post(f"components/{comp_id}/checkout", {
            "asset_id": asset_id, "assigned_qty": 1,
            "note": "Auto-asignado por Hermes Agent",
        })


def _comp_notes(comp: dict) -> str:
    t, parts = comp.get("type",""), []
    fields = {
        "ram_module": [("ram_type","Tipo"),("speed","Velocidad"),("slot","Slot"),("manufacturer","Fab")],
        "storage":    [("disk_type","Tipo"),("interface","Interface"),("model","Modelo"),("size","Tamaño")],
        "gpu":        [("vram_mb","VRAM MB"),("driver_version","Driver")],
        "nic":        [("mac","MAC"),("speed","Velocidad"),("model","Modelo")],
    }
    for key, label in fields.get(t, []):
        if comp.get(key): parts.append(f"{label}: {comp[key]}")
    return " | ".join(parts)


# ── Accesorios ────────────────────────────────────────────────

def _do_accessories(items: list, asset_id: int):
    user_id = _get_admin_user_id()

    for item in items:
        item_type = item.get("type","")
        category  = "monitor" if item_type == "monitor" else item.get("category", item_type)
        name      = item.get("name","").strip()
        if not name:
            continue

        cat_id = _get_or_create_cat(
            _ACC_CAT.get(category, "Accesorios"), "accessory", _acc_cat_cache
        )
        notes = " | ".join(filter(None, [
            f"Fab: {item['manufacturer']}" if item.get("manufacturer") else "",
            f"Res: {item['resolution']}"   if item.get("resolution")   else "",
            f"S/N: {item['serial']}"       if item.get("serial")       else "",
            f"Modelo: {item['model']}"     if item.get("model")        else "",
            f"Asset vinculado: {asset_id}",
        ]))

        existing = _find_in("accessories", name)
        if existing:
            acc_id = existing["id"]
        else:
            r = sn._post("accessories", {
                "name": name, "category_id": cat_id, "qty": 1, "notes": notes
            })
            if not (r and r.get("status") == "success"):
                store.add_log("error","snipeit",f"❌ No se pudo crear accesorio '{name}': {r}")
                continue
            acc_id = r.get("payload", {}).get("id")
            if not acc_id:
                continue
            store.add_log("success","snipeit",f"🖱️ Accesorio creado: {name}")

        # Checkout al admin — vincula el accesorio al equipo vía usuario
        if user_id:
            _checkout_accessory(acc_id, user_id, asset_id, name)


def _checkout_accessory(acc_id: int, user_id: int, asset_id: int, name: str):
    """
    Hace checkout del accesorio al usuario admin.
    Snipe-IT no permite checkout de accesorio directo a asset,
    pero al hacerlo al admin y registrar el asset_id en notes
    queda trazable en la UI.
    """
    # Verificar si ya está en checkout
    data = sn._get(f"accessories/{acc_id}/checkedout", {"limit": 50})
    for row in (data or {}).get("rows", []):
        if (row.get("assigned_to") or {}).get("id") == user_id:
            logger.debug(f"  Accesorio '{name}' ya está en checkout")
            return

    r = sn._post(f"accessories/{acc_id}/checkout", {
        "assigned_to":   user_id,
        "checkout_to_type": "user",
        "note": f"Vinculado al asset ID {asset_id} — auto-checkout por Hermes Agent",
    })
    if r and r.get("status") == "success":
        store.add_log("success", "snipeit",
            f"🔗 Accesorio '{name}' vinculado → asset {asset_id}")
    else:
        logger.debug(f"  Checkout accesorio '{name}': {r}")


# ── Impresoras ────────────────────────────────────────────────

def _do_printers(printers: list, asset_id: int):
    user_id = _get_admin_user_id()

    for p in printers:
        name = p.get("name","").strip()
        if not name:
            continue
        cat_id = _get_or_create_cat("Impresoras", "accessory", _acc_cat_cache)
        notes  = " | ".join(filter(None, [
            f"Driver: {p['driver']}" if p.get("driver") else "",
            f"Puerto: {p['port']}"   if p.get("port")   else "",
            f"Estado: {p['status']}" if p.get("status") else "",
            f"Asset vinculado: {asset_id}",
        ]))

        existing = _find_in("accessories", name)
        if existing:
            acc_id = existing["id"]
        else:
            r = sn._post("accessories", {
                "name": name, "category_id": cat_id, "qty": 1, "notes": notes
            })
            if not (r and r.get("status") == "success"):
                continue
            acc_id = r.get("payload", {}).get("id")
            if not acc_id:
                continue
            store.add_log("success","snipeit",f"🖨️ Impresora registrada: {name}")

        if user_id:
            _checkout_accessory(acc_id, user_id, asset_id, name)


# ── Consumibles ───────────────────────────────────────────────

def _do_consumables(consumables: list, asset_id: int):
    for item in consumables:
        name     = item.get("name","").strip()
        category = item.get("category","consumable")
        if not name:
            continue
        cat_id = _get_or_create_cat(
            _CONS_CAT.get(category, "Consumibles"), "consumable", _cons_cat_cache
        )
        notes = " | ".join(filter(None, [
            f"Carga: {item['charge_pct']}"  if item.get("charge_pct")   else "",
            f"Salud: {item['health']}"      if item.get("health")        else "",
            f"Estado: {item['status']}"     if item.get("status")       else "",
            f"Tech: {item['technology']}"   if item.get("technology")   else "",
            f"Fab: {item['manufacturer']}"  if item.get("manufacturer") else "",
        ]))
        data = sn._get("consumables", {"search": name, "limit": 10})
        existing = next(
            (r for r in (data or {}).get("rows",[]) if r.get("name") == name), None
        )
        if existing:
            sn._patch(f"consumables/{existing['id']}", {"notes": notes})
        else:
            r = sn._post("consumables", {
                "name": name, "category_id": cat_id, "qty": 1, "notes": notes
            })
            if r and r.get("status") == "success":
                store.add_log("success","snipeit",f"🔋 Consumible registrado: {name}")
            else:
                store.add_log("error","snipeit",f"❌ No se pudo crear consumible '{name}': {r}")


# ── Licencias  (absorbe license_injector.py) ──────────────────

_PUBLISHER_NORM = {
    "microsoft":"Microsoft", "adobe":"Adobe",    "jetbrains":"JetBrains",
    "vmware":"VMware",       "oracle":"Oracle",   "autodesk":"Autodesk",
    "canonical":"Canonical", "red hat":"Red Hat", "fedora":"Fedora Project",
}


def _normalize_publisher(publisher: str) -> str:
    if not publisher:
        return "Desconocido"
    pl = publisher.lower()
    for key, val in _PUBLISHER_NORM.items():
        if key in pl:
            return val
    return publisher.strip()[:100]


def _get_or_create_lic_manufacturer(publisher: str) -> int:
    name = _normalize_publisher(publisher)
    if name in _lic_man_cache:
        return _lic_man_cache[name]
    data = sn._get("manufacturers", {"search": name, "limit": 10})
    for row in (data or {}).get("rows",[]):
        if row.get("name","").lower() == name.lower():
            _lic_man_cache[name] = row["id"]
            return row["id"]
    r = sn._post("manufacturers", {"name": name})
    if r and r.get("status") == "success":
        mid = r["payload"]["id"]
        _lic_man_cache[name] = mid
        return mid
    return 1


def _get_or_create_license_category() -> int:
    data = sn._get("categories", {"limit": 100})
    for cat in (data.get("rows") or []):
        if cat.get("category_type") == "license" and "software" in cat.get("name","").lower():
            return cat["id"]
        if cat.get("name") == "Software":
            return cat["id"]
    r = sn._post("categories", {"name":"Software","category_type":"license"})
    if r and r.get("status") == "success":
        return r["payload"]["id"]
    return 1


def _do_licenses(asset_id: int, hostname: str, licenses: list, os_license: dict | None):
    all_lics: list[dict] = []
    if os_license:
        all_lics.append({**os_license, "is_os": True})
    for lic in (licenses or []):
        all_lics.append({**lic, "is_os": False})
    if not all_lics:
        return

    lic_cat_id = _get_or_create_license_category()

    for lic in all_lics:
        name      = lic.get("name","").strip()
        version   = lic.get("version","").strip()
        publisher = lic.get("publisher","")
        is_os     = lic.get("is_os", False)
        if not name:
            continue

        full_name = f"{name} {version}".strip() if version else name
        full_name = full_name[:100]
        man_id    = _get_or_create_lic_manufacturer(publisher)

        existing = _find_license(full_name)
        if existing:
            lic_id     = existing["id"]
            seats      = existing.get("seats", 1) or 1
            seats_used = (existing.get("seats_used") or {}).get("count", 0) or 0
            if seats_used >= seats:
                sn._patch(f"licenses/{lic_id}", {"seats": seats + 10})
        else:
            payload = {
                "name":            full_name,
                "seats":           10,
                "category_id":     lic_cat_id,
                "manufacturer_id": man_id,
                "notes": (
                    f"Detectado por Hermes en: {hostname} | "
                    f"{'[OS]' if is_os else '[Software]'}"
                    + (f" | Key: ...{lic['partial_key']}" if lic.get("partial_key") else "")
                ),
            }
            if version:
                payload["serial"] = f"AUTO-{name[:20].upper()}-{version[:10]}"
            r = sn._post("licenses", payload)
            if not (r and r.get("status") == "success"):
                store.add_log("error","snipeit",
                    f"❌ No se pudo crear licencia '{full_name}': {r}")
                continue
            lic_id = r["payload"]["id"]
            store.add_log("success","snipeit",f"🔑 Licencia creada: {full_name}")

        _assign_license(lic_id, asset_id, full_name)


def _assign_license(license_id: int, asset_id: int, name: str):
    seats_data = sn._get(f"licenses/{license_id}/seats", {"limit": 100})
    rows = (seats_data or {}).get("rows", [])
    for seat in rows:
        if (seat.get("assigned_asset") or {}).get("id") == asset_id:
            return  # ya asignada
    for seat in rows:
        if not seat.get("assigned_asset") and not seat.get("assigned_to"):
            seat_id = seat.get("id")
            if seat_id:
                r = sn._patch(f"licenses/{license_id}/seats/{seat_id}", {
                    "assigned_to": None, "asset_id": asset_id,
                })
                if r and r.get("status") == "success":
                    store.add_log("success","snipeit",
                        f"🔗 Licencia '{name}' asignada al asset {asset_id}")
                return
    store.add_log("warning","snipeit",
        f"⚠️ Sin asiento libre para '{name}' (asset {asset_id})")


# ── Helper de búsqueda genérico ───────────────────────────────

def _find_in(endpoint: str, name: str, serial: str = "") -> dict | None:
    data = sn._get(endpoint, {"search": name, "limit": 20})
    for row in (data or {}).get("rows", []):
        if row.get("name") == name:
            if not serial or row.get("serial","") == serial:
                return row
    return None


def _find_license(name: str) -> dict | None:
    data = sn._get("licenses", {"search": name, "limit": 20})
    for row in (data or {}).get("rows", []):
        if row.get("name","").lower() == name.lower():
            return row
    return None