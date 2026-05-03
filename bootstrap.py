"""
bootstrap.py — v2.0
Configura Snipe-IT y NetBox desde cero para el mini datacenter simulado.

Snipe-IT crea en orden (respetando dependencias):
  1.  Empresa
  2.  Departamentos
  3.  Ubicaciones (jerarquía: país → ciudad → sede → zonas)
  4.  Status Labels
  5.  Categorías (asset, accessory, component, consumable, license)
  6.  Manufacturers con URLs de soporte
  7.  Suppliers (proveedores bolivianos)
  8.  Depreciaciones (Decreto Supremo 24051 Bolivia)
  9.  Custom Fields técnicos
  10. Fieldsets
  11. Modelos de activos base

NetBox crea: sites, roles, manufacturers, device types, platforms.

Idempotente: se puede correr N veces sin duplicar datos.
"""

import logging
from sync import netbox as nb
from sync import snipeit as sn
import store

logger = logging.getLogger("bootstrap")


# ══════════════════════════════════════════════════════════════
# ENTRADA PRINCIPAL
# ══════════════════════════════════════════════════════════════

def run_bootstrap() -> dict:
    store.add_log("info", "system", "🚀 Iniciando bootstrap completo...")
    result = {
        "snipeit": {}, "netbox": {}, "errors": [],
        # sub-claves Snipe-IT
        "company": None, "departments": [], "locations": [],
        "status_labels": [], "categories": [], "manufacturers": [],
        "suppliers": [], "depreciations": [], "custom_fields": [],
        "fieldsets": [], "models": [],
    }
    ctx = {}  # IDs compartidos entre pasos

    # ── Snipe-IT ──────────────────────────────────────────────
    _sn_company(result, ctx)
    _sn_departments(result, ctx)
    _sn_locations(result, ctx)
    _sn_status_labels(result, ctx)
    _sn_categories(result, ctx)
    _sn_manufacturers(result, ctx)
    _sn_suppliers(result, ctx)
    _sn_depreciations(result, ctx)
    _sn_custom_fields(result, ctx)
    _sn_fieldsets(result, ctx)
    _sn_models(result, ctx)

    # ── NetBox ────────────────────────────────────────────────
    _nb_bootstrap(result)

    if result["errors"]:
        store.add_log("warning", "system",
            f"⚠️ Bootstrap finalizado con {len(result['errors'])} advertencias.")
    else:
        store.add_log("success", "system",
            "✅ Bootstrap completo. Ambos sistemas listos para el datacenter.")

    return result


# ══════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════

def _existing_sn(endpoint: str, rows_key: str, name_key: str) -> dict:
    data = sn._get(endpoint, {"limit": 500})
    return {item[name_key]: item["id"] for item in (data or {}).get(rows_key, []) if item.get(name_key)}


def _existing_nb(endpoint: str, name_key: str) -> dict:
    data = nb._get(endpoint, {"limit": 500})
    return {item[name_key]: item["id"] for item in (data or {}).get("results", []) if item.get(name_key)}


def _err(result: dict, msg: str):
    result["errors"].append(msg)
    store.add_log("error", "snipeit", f"❌ {msg}")


def _create_sn(endpoint, name, payload, existing, result, key, emoji="✅") -> int | None:
    """Crea un recurso en Snipe-IT si no existe. Devuelve el ID."""
    if name in existing:
        return existing[name]
    r = sn._post(endpoint, payload)
    if r and r.get("status") == "success":
        rid = r.get("payload", {}).get("id")
    elif r and r.get("id"):
        rid = r["id"]
    else:
        _err(result, f"No se pudo crear '{name}' en {endpoint}: {r}")
        return None
    if rid:
        existing[name] = rid
        result.setdefault(key, [])
        if isinstance(result[key], list):
            result[key].append(name)
        store.add_log("success", "snipeit", f"{emoji} {name}")
    return rid


# ══════════════════════════════════════════════════════════════
# 1. EMPRESA
# ══════════════════════════════════════════════════════════════

def _sn_company(result, ctx):
    store.add_log("info", "snipeit", "🏢 Empresa...")
    name     = "Datacenter Lab UMSA"
    existing = _existing_sn("companies", "rows", "name")
    rid      = _create_sn("companies", name, {"name": name},
                          existing, result, "company", "🏢")
    ctx["company_id"] = rid


# ══════════════════════════════════════════════════════════════
# 2. DEPARTAMENTOS
# ══════════════════════════════════════════════════════════════

def _sn_departments(result, ctx):
    store.add_log("info", "snipeit", "🏛️ Departamentos...")
    depts    = ["Infraestructura TI","Redes y Comunicaciones","Sistemas y Desarrollo",
                "Soporte Técnico","Seguridad Informática","Administración",
                "Docencia","Investigación"]
    existing = _existing_sn("departments", "rows", "name")
    ctx["dept_ids"] = {}
    for name in depts:
        payload = {"name": name}
        if ctx.get("company_id"):
            payload["company_id"] = ctx["company_id"]
        rid = _create_sn("departments", name, payload, existing, result, "departments", "🏛️")
        if rid:
            ctx["dept_ids"][name] = rid


# ══════════════════════════════════════════════════════════════
# 3. UBICACIONES
# ══════════════════════════════════════════════════════════════

def _sn_locations(result, ctx):
    store.add_log("info", "snipeit", "📍 Ubicaciones...")
    existing = _existing_sn("locations", "rows", "name")

    locs = [
        ("Bolivia",              {"name":"Bolivia","country":"BO"},                          "🌎"),
        ("La Paz",               {"name":"La Paz","country":"BO","state":"La Paz"},           "🏙️"),
        ("UMSA - Sede Central",  {"name":"UMSA - Sede Central","address":"Av. Villazón, La Paz"}, "🏫"),
        ("Datacenter Principal", {"name":"Datacenter Principal","notes":"Sala principal"},    "🏢"),
        ("Rack Zone A",          {"name":"Rack Zone A","notes":"Zona de racks A — servidores"},"📦"),
        ("Rack Zone B",          {"name":"Rack Zone B","notes":"Zona de racks B — almacenamiento"},"📦"),
        ("Sala de Redes",        {"name":"Sala de Redes","notes":"Patch panels y switches"},  "🔌"),
        ("Sala de UPS",          {"name":"Sala de UPS","notes":"Sistemas de alimentación"},   "⚡"),
        ("Laboratorio de Pruebas",{"name":"Laboratorio de Pruebas","notes":"Equipos de QA"}, "🔬"),
        ("Depósito TI",          {"name":"Depósito TI","notes":"Equipos en stock"},           "📦"),
        ("Oficina TI",           {"name":"Oficina TI","notes":"Equipos del personal"},        "💼"),
    ]
    ctx["loc_ids"] = {}
    for name, payload, emoji in locs:
        rid = _create_sn("locations", name, payload, existing, result, "locations", emoji)
        if rid:
            ctx["loc_ids"][name] = rid


# ══════════════════════════════════════════════════════════════
# 4. STATUS LABELS
# ══════════════════════════════════════════════════════════════

def _sn_status_labels(result, ctx):
    store.add_log("info", "snipeit", "🏷️ Status labels...")
    labels = [
        ("Disponible",          "deployable"),
        ("En Uso",              "deployable"),
        ("En Mantenimiento",    "pending"),
        ("En Reparación",       "pending"),
        ("En Tránsito",         "pending"),
        ("Por Dar de Baja",     "pending"),
        ("Dado de Baja",        "archived"),
        ("Robado / Extraviado", "undeployable"),
        ("Obsoleto",            "undeployable"),
        ("Préstamo Temporal",   "deployable"),
        ("Stock / Reserva",     "deployable"),
    ]
    existing = _existing_sn("statuslabels", "rows", "name")
    ctx["status_ids"] = {k: v for k, v in existing.items()}
    for name, stype in labels:
        rid = _create_sn("statuslabels", name,
                         {"name": name, "type": stype},
                         existing, result, "status_labels", "🏷️")
        if rid:
            ctx["status_ids"][name] = rid


# ══════════════════════════════════════════════════════════════
# 5. CATEGORÍAS
# ══════════════════════════════════════════════════════════════

def _sn_categories(result, ctx):
    store.add_log("info", "snipeit", "📁 Categorías...")
    cats = [
        # Assets
        ("Servidores","asset"),("Equipos Windows","asset"),("Equipos Linux","asset"),
        ("Laptops","asset"),("Dispositivos de Red","asset"),("Equipos","asset"),
        ("Impresoras","asset"),("Equipos de Virtualización","asset"),
        ("Equipos de Almacenamiento","asset"),("UPS y PDU","asset"),
        # Accesorios
        ("Accesorios - Teclados","accessory"),("Accesorios - Mouse","accessory"),
        ("Accesorios - Monitores","accessory"),("Accesorios - Hubs USB","accessory"),
        ("Accesorios - Cámaras Web","accessory"),("Accesorios - Audio","accessory"),
        ("Accesorios - Almacenamiento USB","accessory"),
        ("Accesorios - Bluetooth","accessory"),("Accesorios - Adaptadores WiFi","accessory"),
        ("Accesorios - Smartphones","accessory"),("Accesorios - Gamepads","accessory"),
        ("Accesorios - Dongles","accessory"),("Accesorios","accessory"),
        # Componentes
        ("Componentes - RAM","component"),("Componentes - Almacenamiento","component"),
        ("Componentes - GPU","component"),("Componentes - Red","component"),
        ("Componentes","component"),
        # Consumibles
        ("Consumibles - Baterías","consumable"),("Consumibles - Tóner","consumable"),
        ("Consumibles - Cartuchos","consumable"),("Consumibles","consumable"),
        # Licencias
        ("Software","license"),("Licencias - Sistema Operativo","license"),
        ("Licencias - Productividad","license"),("Licencias - Seguridad","license"),
        ("Licencias - Desarrollo","license"),("Licencias - Diseño","license"),
        ("Licencias - Virtualización","license"),
    ]
    existing = _existing_sn("categories", "rows", "name")
    ctx["cat_ids"] = {k: v for k, v in existing.items()}
    for name, cat_type in cats:
        rid = _create_sn("categories", name,
                         {"name": name, "category_type": cat_type},
                         existing, result, "categories", "📁")
        if rid:
            ctx["cat_ids"][name] = rid


# ══════════════════════════════════════════════════════════════
# 6. MANUFACTURERS
# ══════════════════════════════════════════════════════════════

def _sn_manufacturers(result, ctx):
    store.add_log("info", "snipeit", "🏭 Fabricantes...")
    mans = [
        ("Genérico",""),("Dell","https://www.dell.com/support"),
        ("HP","https://support.hp.com"),("Lenovo","https://support.lenovo.com"),
        ("ASRock","https://www.asrock.com/support"),("Apple","https://support.apple.com"),
        ("Asus","https://www.asus.com/support"),("Acer","https://www.acer.com/ac/es/BO/content/support"),
        ("MSI","https://www.msi.com/support"),("Samsung","https://www.samsung.com/us/support"),
        ("Cisco","https://www.cisco.com/c/en/us/support"),("Ubiquiti","https://help.ui.com"),
        ("MikroTik","https://help.mikrotik.com"),("TP-Link","https://www.tp-link.com/en/support"),
        ("D-Link","https://support.dlink.com"),("Logitech","https://support.logi.com"),
        ("Kingston","https://www.kingston.com/support"),("Seagate","https://www.seagate.com/support"),
        ("Western Digital","https://support.wdc.com"),
        ("Intel","https://www.intel.com/content/www/us/en/support.html"),
        ("AMD","https://www.amd.com/en/support"),("NVIDIA","https://www.nvidia.com/en-us/support"),
        ("APC","https://www.apc.com/support"),("Epson","https://epson.com/Support"),
        ("Canon","https://www.usa.canon.com/support"),("Brother","https://support.brother.com"),
        ("Microsoft","https://support.microsoft.com"),("Adobe","https://helpx.adobe.com/support.html"),
        ("VMware","https://www.vmware.com/support"),("Red Hat","https://access.redhat.com/support"),
        ("JetBrains","https://www.jetbrains.com/support"),
    ]
    existing = _existing_sn("manufacturers", "rows", "name")
    ctx["man_ids"] = {k: v for k, v in existing.items()}
    for name, url in mans:
        payload = {"name": name}
        if url:
            payload["support_url"] = url
        rid = _create_sn("manufacturers", name, payload, existing, result, "manufacturers", "🏭")
        if rid:
            ctx["man_ids"][name] = rid


# ══════════════════════════════════════════════════════════════
# 7. SUPPLIERS
# ══════════════════════════════════════════════════════════════

def _sn_suppliers(result, ctx):
    store.add_log("info", "snipeit", "🏪 Proveedores...")
    suppliers = [
        ("Compu Solutions Bolivia","La Paz","Distribuidor hardware general"),
        ("TechBolivia","La Paz","Equipos de red y servidores"),
        ("SoftSystem Bolivia","La Paz","Licencias software Microsoft y Adobe"),
        ("InfoSystems Cochabamba","Cochabamba","Hardware y periféricos"),
        ("Net & Systems SRL","Santa Cruz","Networking Cisco y Ubiquiti"),
        ("Tecnotronic Bolivia","La Paz","Repuestos y componentes"),
        ("CompuCenter Bolivia","El Alto","Hardware y accesorios"),
        ("Proveedor Genérico","La Paz","Proveedor por defecto"),
    ]
    existing = _existing_sn("suppliers", "rows", "name")
    ctx["sup_ids"] = {}
    for name, city, note in suppliers:
        rid = _create_sn("suppliers", name,
                         {"name": name, "city": city, "notes": note, "country": "Bolivia"},
                         existing, result, "suppliers", "🏪")
        if rid:
            ctx["sup_ids"][name] = rid


# ══════════════════════════════════════════════════════════════
# 8. DEPRECIACIONES (DS 24051 Bolivia)
# ══════════════════════════════════════════════════════════════

def _sn_depreciations(result, ctx):
    store.add_log("info", "snipeit", "📉 Depreciaciones (DS 24051)...")
    deps = [
        ("Equipos Informáticos — 5 años (DS 24051)",  60),
        ("Muebles y Enseres — 10 años (DS 24051)",    120),
        ("Maquinaria y Equipo — 8 años (DS 24051)",   96),
        ("Software — 3 años",                          36),
        ("Redes y Cableado — 10 años",                120),
        ("UPS y Baterías — 3 años",                    36),
        ("Impresoras — 5 años",                        60),
        ("Servidores — 5 años",                        60),
    ]
    existing = _existing_sn("depreciations", "rows", "name")
    ctx["dep_ids"] = {}
    for name, months in deps:
        rid = _create_sn("depreciations", name,
                         {"name": name, "months": months},
                         existing, result, "depreciations", "📉")
        if rid:
            ctx["dep_ids"][name] = rid


# ══════════════════════════════════════════════════════════════
# 9. CUSTOM FIELDS
# ══════════════════════════════════════════════════════════════

def _sn_custom_fields(result, ctx):
    store.add_log("info", "snipeit", "🔧 Custom fields...")
    fields = [
        ("CPU",                  "text",    None),
        ("CPU Cores",            "text",    None),
        ("CPU Frecuencia (MHz)", "text",    None),
        ("RAM Total (GB)",       "text",    None),
        ("Disco Principal",      "text",    None),
        ("GPU",                  "text",    None),
        ("BIOS Version",         "text",    None),
        ("Dirección IP",         "text",    r"^((25[0-5]|(2[0-4]|1[0-9]|[1-9]|)[0-9])(\.(?!$)|$)){4}$"),
        ("Dirección MAC",        "text",    None),
        ("VLAN",                 "text",    None),
        ("Puerto Switch",        "text",    None),
        ("Sistema Operativo",    "text",    None),
        ("Versión OS",           "text",    None),
        ("Tipo OS",              "listbox", "Linux\r\nWindows\r\nMac OS\r\nOtro"),
        ("Rack",                 "text",    None),
        ("Rack Unit (U)",        "text",    None),
        ("Zona Datacenter",      "listbox",
            "Rack Zone A\r\nRack Zone B\r\nSala de Redes\r\nSala de UPS\r\nLaboratorio\r\nOficina TI"),
        ("Rol del Equipo",       "listbox",
            "Servidor\r\nEndpoint\r\nSwitch\r\nRouter\r\nFirewall\r\nAccess Point\r\nAlmacenamiento\r\nVirtualización"),
        ("Garantía hasta",       "text",    None),
        ("Número contrato",      "text",    None),
        ("Fuente datos",         "text",    None),
        ("Última sincronización","text",    None),
    ]
    existing_data = sn._get("fields", {"limit": 200})
    existing = {f["name"]: f["id"] for f in (existing_data or {}).get("rows", []) if f.get("name")}
    ctx["field_ids"] = {**existing}

    for name, element, fmt in fields:
        if name in existing:
            ctx["field_ids"][name] = existing[name]
            continue
        payload: dict = {"name": name, "element": element}
        if fmt:
            payload["field_values" if element == "listbox" else "format"] = fmt
        r = sn._post("fields", payload)
        if r and r.get("status") == "success":
            fid = r.get("payload", {}).get("id")
        elif r and r.get("id"):
            fid = r["id"]
        else:
            _err(result, f"No se pudo crear custom field '{name}': {r}")
            continue
        if fid:
            existing[name] = fid
            ctx["field_ids"][name] = fid
            result["custom_fields"].append(name)
            store.add_log("success", "snipeit", f"🔧 Custom field: {name}")


# ══════════════════════════════════════════════════════════════
# 10. FIELDSETS
# ══════════════════════════════════════════════════════════════

def _sn_fieldsets(result, ctx):
    store.add_log("info", "snipeit", "📋 Fieldsets...")
    fids = ctx.get("field_ids", {})

    fieldsets = {
        "PC / Laptop": [
            "CPU","CPU Cores","CPU Frecuencia (MHz)","RAM Total (GB)",
            "Disco Principal","GPU","BIOS Version",
            "Dirección IP","Dirección MAC",
            "Sistema Operativo","Versión OS","Tipo OS",
            "Rol del Equipo","Fuente datos","Última sincronización",
        ],
        "Servidor / Datacenter": [
            "CPU","CPU Cores","CPU Frecuencia (MHz)","RAM Total (GB)",
            "Disco Principal","GPU",
            "Dirección IP","Dirección MAC","VLAN","Puerto Switch",
            "Sistema Operativo","Versión OS","Tipo OS",
            "Rack","Rack Unit (U)","Zona Datacenter","Rol del Equipo",
            "Garantía hasta","Número contrato",
            "Fuente datos","Última sincronización",
        ],
        "Dispositivo de Red": [
            "Dirección IP","Dirección MAC","VLAN",
            "Rol del Equipo","Rack","Zona Datacenter",
            "Garantía hasta","Número contrato",
        ],
    }

    existing_data = sn._get("fieldsets", {"limit": 100})
    existing = {fs["name"]: fs["id"] for fs in (existing_data or {}).get("rows", []) if fs.get("name")}
    ctx["fieldset_ids"] = {**existing}

    for fs_name, field_names in fieldsets.items():
        if fs_name in existing:
            ctx["fieldset_ids"][fs_name] = existing[fs_name]
            continue
        r = sn._post("fieldsets", {"name": fs_name})
        if not r:
            _err(result, f"No se pudo crear fieldset '{fs_name}'")
            continue
        fsid = (r.get("payload") or r).get("id")
        if not fsid:
            continue
        existing[fs_name] = fsid
        ctx["fieldset_ids"][fs_name] = fsid
        result["fieldsets"].append(fs_name)
        store.add_log("success", "snipeit", f"📋 Fieldset: {fs_name}")
        # Asociar campos
        for fname in field_names:
            fid = fids.get(fname)
            if fid:
                sn._post(f"fieldsets/{fsid}/fields", {
                    "field_id": fid, "required": False, "show_in_email": False,
                })


# ══════════════════════════════════════════════════════════════
# 11. MODELOS DE ACTIVOS
# ══════════════════════════════════════════════════════════════

def _sn_models(result, ctx):
    store.add_log("info", "snipeit", "📦 Modelos de activos...")
    cat_ids = ctx.get("cat_ids", {})
    man_ids = ctx.get("man_ids", {})
    dep_ids = ctx.get("dep_ids", {})
    fs_ids  = ctx.get("fieldset_ids", {})

    gen  = man_ids.get("Genérico", 1)
    dell = man_ids.get("Dell", gen)
    hp   = man_ids.get("HP",   gen)
    lnv  = man_ids.get("Lenovo", gen)
    cis  = man_ids.get("Cisco",  gen)
    apc  = man_ids.get("APC",    gen)

    dp   = dep_ids.get("Equipos Informáticos — 5 años (DS 24051)")
    ds   = dep_ids.get("Servidores — 5 años")
    dn   = dep_ids.get("Redes y Cableado — 10 años")
    du   = dep_ids.get("UPS y Baterías — 3 años")
    dpr  = dep_ids.get("Impresoras — 5 años")

    fpc  = fs_ids.get("PC / Laptop")
    fsrv = fs_ids.get("Servidor / Datacenter")
    fnet = fs_ids.get("Dispositivo de Red")

    # (nombre, categoría, man_id, dep_id, fieldset_id)
    models = [
        ("PC Genérica",             "Equipos",                   gen,  dp,  fpc),
        ("Laptop Genérica",         "Laptops",                   gen,  dp,  fpc),
        ("PC Windows Genérica",     "Equipos Windows",           gen,  dp,  fpc),
        ("PC Linux Genérica",       "Equipos Linux",             gen,  dp,  fpc),
        ("Dell OptiPlex",           "Equipos Windows",           dell, dp,  fpc),
        ("Dell Latitude",           "Laptops",                   dell, dp,  fpc),
        ("HP EliteDesk",            "Equipos Windows",           hp,   dp,  fpc),
        ("HP EliteBook",            "Laptops",                   hp,   dp,  fpc),
        ("Lenovo ThinkCentre",      "Equipos Windows",           lnv,  dp,  fpc),
        ("Lenovo ThinkPad",         "Laptops",                   lnv,  dp,  fpc),
        ("Servidor Genérico",       "Servidores",                gen,  ds,  fsrv),
        ("Dell PowerEdge",          "Servidores",                dell, ds,  fsrv),
        ("HP ProLiant",             "Servidores",                hp,   ds,  fsrv),
        ("Servidor Virtualización", "Equipos de Virtualización", gen,  ds,  fsrv),
        ("Switch Genérico",         "Dispositivos de Red",       gen,  dn,  fnet),
        ("Router Genérico",         "Dispositivos de Red",       gen,  dn,  fnet),
        ("Cisco Catalyst",          "Dispositivos de Red",       cis,  dn,  fnet),
        ("Cisco ISR",               "Dispositivos de Red",       cis,  dn,  fnet),
        ("UPS Genérico",            "UPS y PDU",                 gen,  du,  None),
        ("APC Smart-UPS",           "UPS y PDU",                 apc,  du,  None),
        ("Impresora Genérica",      "Impresoras",                gen,  dpr, None),
    ]

    existing = _existing_sn("models", "rows", "name")
    for mname, cat_name, man_id, dep_id, fsid in models:
        if mname in existing:
            continue
        cat_id = cat_ids.get(cat_name)
        if not cat_id:
            _err(result, f"Categoría '{cat_name}' no encontrada para modelo '{mname}'")
            continue
        payload: dict = {
            "name":            mname,
            "category_id":     cat_id,
            "manufacturer_id": man_id or gen,
        }
        if dep_id: payload["depreciation_id"] = dep_id
        if fsid:   payload["fieldset_id"]     = fsid
        r = sn._post("models", payload)
        if r and r.get("status") == "success":
            existing[mname] = r.get("payload", {}).get("id")
            result["models"].append(mname)
            store.add_log("success", "snipeit", f"📦 Modelo: {mname}")
        else:
            _err(result, f"No se pudo crear modelo '{mname}': {r}")

    result["snipeit"] = {
        "models":        result["models"],
        "categories":    result["categories"],
        "manufacturers": result["manufacturers"],
    }
    store.add_log("success", "snipeit", f"✅ Snipe-IT bootstrap completo.")


# ══════════════════════════════════════════════════════════════
# NETBOX BOOTSTRAP (sin cambios respecto al original)
# ══════════════════════════════════════════════════════════════

def _nb_bootstrap(result: dict):
    store.add_log("info", "netbox", "🔧 Configurando NetBox...")
    created = {"sites":[], "roles":[], "manufacturers":[], "device_types":[], "platforms":[]}

    sites = [("Sede Principal","sede-principal"),("Descubiertos","descubiertos"),("Datacenter","datacenter")]
    existing_sites = _existing_nb("dcim/sites/", "name")
    for name, slug in sites:
        if name in existing_sites: continue
        r = nb._post("dcim/sites/", {"name":name,"slug":slug,"status":"active"})
        if r and r.get("id"):
            created["sites"].append(name)
            store.add_log("success","netbox",f"📍 Site: {name}")
        else:
            result["errors"].append(f"Site '{name}': {r}")

    roles = [
        ("Servidor","servidor","4CAF50"),("Endpoint","endpoint","2196F3"),
        ("Switch","switch","FF9800"),("Router","router","9C27B0"),
        ("Firewall","firewall","F44336"),("Access Point","access-point","00BCD4"),
        ("Impresora","impresora","795548"),("Sin clasificar","sin-clasificar","9E9E9E"),
    ]
    existing_roles = _existing_nb("dcim/device-roles/", "name")
    for name, slug, color in roles:
        if name in existing_roles: continue
        r = nb._post("dcim/device-roles/", {"name":name,"slug":slug,"color":color})
        if r and r.get("id"):
            created["roles"].append(name)
            store.add_log("success","netbox",f"🎭 Rol: {name}")

    mans = [
        ("Genérico","generico"),("Dell","dell"),("HP","hp"),("Lenovo","lenovo"),
        ("ASRock","asrock"),("Cisco","cisco"),("Ubiquiti","ubiquiti"),
        ("MikroTik","mikrotik"),("TP-Link","tp-link"),("Apple","apple"),
    ]
    existing_mans = _existing_nb("dcim/manufacturers/", "name")
    for name, slug in mans:
        if name in existing_mans: continue
        r = nb._post("dcim/manufacturers/", {"name":name,"slug":slug})
        if r and r.get("id"):
            created["manufacturers"].append(name)
            store.add_log("success","netbox",f"🏭 Manufacturer NB: {name}")

    mans_data = nb._get("dcim/manufacturers/", {"limit": 100})
    man_map   = {m["name"]: m["id"] for m in (mans_data.get("results") or [])}
    gen_id    = man_map.get("Genérico") or man_map.get("generico")

    types = [
        ("PC Genérica","pc-generica","Genérico"),("Laptop Genérica","laptop-generica","Genérico"),
        ("Servidor Genérico","servidor-generico","Genérico"),
        ("Switch Genérico","switch-generico","Genérico"),
        ("Router Genérico","router-generico","Genérico"),
        ("PC Windows","pc-windows","Genérico"),("PC Linux","pc-linux","Genérico"),
    ]
    existing_types = _existing_nb("dcim/device-types/", "model")
    for model, slug, man_name in types:
        if model in existing_types: continue
        man_id = man_map.get(man_name) or gen_id
        if not man_id: continue
        r = nb._post("dcim/device-types/", {"model":model,"slug":slug,"manufacturer":man_id})
        if r and r.get("id"):
            created["device_types"].append(model)
            store.add_log("success","netbox",f"🖥️ Device type: {model}")

    platforms = [
        ("Windows 10","windows-10"),("Windows 11","windows-11"),
        ("Windows Server 2019","windows-server-2019"),
        ("Ubuntu","ubuntu"),("Debian","debian"),("Fedora","fedora"),
        ("CentOS","centos"),("Linux","linux"),
    ]
    existing_plat = _existing_nb("dcim/platforms/", "name")
    for name, slug in platforms:
        if name in existing_plat: continue
        r = nb._post("dcim/platforms/", {"name":name,"slug":slug})
        if r and r.get("id"):
            created["platforms"].append(name)
            store.add_log("success","netbox",f"💿 Platform: {name}")

    result["netbox"] = created
    store.add_log("success","netbox",
        f"✅ NetBox: {len(created['sites'])} sites, "
        f"{len(created['roles'])} roles, "
        f"{len(created['device_types'])} device types.")