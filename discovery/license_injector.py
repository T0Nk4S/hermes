"""
license_injector.py
Recibe lista de software detectado por el agente y los
registra como licencias en Snipe-IT, asociándolas al activo.
"""
import logging
from sync import snipeit as sn
import store

logger = logging.getLogger("license_injector")


def inject_licenses(asset_id: int, software_list: list[dict], os_license: dict = None) -> dict:
    """
    Crea/actualiza licencias en Snipe-IT y las asigna al activo.

    Args:
        asset_id:      ID del activo en Snipe-IT
        software_list: Lista de software detectado por el agente
        os_license:    Info del OS como licencia

    Returns:
        Resumen de lo que se creó/actualizó
    """
    result = {"created": [], "updated": [], "assigned": [], "errors": []}

    all_software = list(software_list)
    if os_license:
        all_software.insert(0, os_license)

    store.add_log("info", "snipeit",
        f"🔑 Procesando {len(all_software)} licencias para asset ID {asset_id}")

    # Obtener categoría de licencias
    lic_cat_id = _get_or_create_license_category()

    for sw in all_software:
        try:
            _process_license(sw, asset_id, lic_cat_id, result)
        except Exception as e:
            msg = f"Error procesando licencia '{sw.get('name', '?')}': {e}"
            result["errors"].append(msg)
            store.add_log("error", "snipeit", f"❌ {msg}")
            logger.exception(msg)

    store.add_log("success", "snipeit",
        f"✅ Licencias: {len(result['created'])} creadas, "
        f"{len(result['assigned'])} asignadas, "
        f"{len(result['errors'])} errores."
    )
    return result


def _process_license(sw: dict, asset_id: int, cat_id: int, result: dict):
    """Crea o actualiza una licencia y la asigna al activo."""
    name      = sw.get("name", "").strip()
    version   = sw.get("version", "").strip()
    publisher = sw.get("publisher", "").strip()
    is_os     = sw.get("is_os", False)

    if not name:
        return

    # Nombre completo de la licencia
    lic_name = f"{name} {version}".strip() if version else name
    if len(lic_name) > 100:
        lic_name = lic_name[:100]

    # Manufacturer en Snipe-IT
    manuf_id = _get_or_create_manufacturer(publisher) if publisher else 1

    # Buscar si ya existe la licencia
    existing = _find_license(lic_name)

    if existing:
        lic_id = existing["id"]
        # Incrementar asientos si es necesario
        seats      = existing.get("seats", 1) or 1
        seats_used = existing.get("seats_used", {}).get("count", 0) or 0
        if seats_used >= seats:
            # Agregar más asientos
            new_seats = seats + 10
            sn._patch(f"licenses/{lic_id}", {"seats": new_seats})
            store.add_log("info", "snipeit",
                f"🔑 Asientos incrementados para '{lic_name}': {seats} → {new_seats}")
        result["updated"].append(lic_name)
    else:
        # Crear la licencia
        payload = {
            "name":            lic_name,
            "seats":           10,          # Asientos iniciales
            "category_id":     cat_id,
            "manufacturer_id": manuf_id,
            "notes":           f"Detectado automáticamente por Hermes Agent. "
                               f"{'[OS]' if is_os else '[Software]'}",
        }
        if version:
            payload["serial"] = f"AUTO-{name[:20].upper()}-{version[:10]}"

        r = sn._post("licenses", payload)
        if r and r.get("status") == "success":
            lic_id = r["payload"]["id"]
            store.add_log("success", "snipeit", f"🔑 Licencia creada: {lic_name}")
            result["created"].append(lic_name)
        else:
            store.add_log("error", "snipeit",
                f"❌ No se pudo crear licencia '{lic_name}': {r}")
            result["errors"].append(f"Crear '{lic_name}': {r}")
            return

    # Asignar al activo
    assigned = _assign_license_to_asset(lic_id, asset_id, lic_name)
    if assigned:
        result["assigned"].append(lic_name)


def _assign_license_to_asset(license_id: int, asset_id: int, name: str) -> bool:
    """Asigna una licencia a un activo en Snipe-IT."""
    # Verificar si ya está asignada
    seats_data = sn._get(f"licenses/{license_id}/seats", {"limit": 100})
    if seats_data:
        rows = seats_data.get("rows", [])
        for seat in rows:
            assigned_asset = seat.get("assigned_asset")
            if assigned_asset and assigned_asset.get("id") == asset_id:
                return True  # Ya asignada

    # Buscar un asiento libre
    if seats_data:
        rows = seats_data.get("rows", [])
        for seat in rows:
            if not seat.get("assigned_asset") and not seat.get("assigned_to"):
                seat_id = seat.get("id")
                if seat_id:
                    r = sn._patch(f"licenses/{license_id}/seats/{seat_id}", {
                        "assigned_to": None,
                        "asset_id":    asset_id,
                    })
                    if r and r.get("status") == "success":
                        store.add_log("success", "snipeit",
                            f"🔗 Licencia '{name}' asignada al asset {asset_id}")
                        return True

    store.add_log("warning", "snipeit",
        f"⚠️ No se encontró asiento libre para '{name}' (asset {asset_id})")
    return False


def _find_license(name: str) -> dict | None:
    """Busca una licencia por nombre exacto."""
    data = sn._get("licenses", {"search": name, "limit": 20})
    if data and data.get("rows"):
        for lic in data["rows"]:
            if lic.get("name", "").lower() == name.lower():
                return lic
    return None


def _get_or_create_license_category() -> int:
    """Obtiene o crea la categoría de licencias en Snipe-IT."""
    data = sn._get("categories", {"limit": 100})
    for cat in (data.get("rows") or []):
        if cat.get("category_type") == "license" and "software" in cat.get("name", "").lower():
            return cat["id"]
        if cat.get("name") == "Software":
            return cat["id"]

    # Crear categoría Software de tipo license
    r = sn._post("categories", {
        "name":          "Software",
        "category_type": "license",
    })
    if r and r.get("status") == "success":
        return r["payload"]["id"]
    return 1


def _get_or_create_manufacturer(name: str) -> int:
    """Obtiene o crea un manufacturer en Snipe-IT."""
    if not name or not name.strip():
        return 1
    name = name.strip()[:100]
    data = sn._get("manufacturers", {"search": name, "limit": 10})
    if data and data.get("rows"):
        for m in data["rows"]:
            if m.get("name", "").lower() == name.lower():
                return m["id"]
    r = sn._post("manufacturers", {"name": name})
    if r and r.get("status") == "success":
        return r["payload"]["id"]
    return 1