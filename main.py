"""
main.py — FastAPI: API REST, health checks, webhooks, discovery y federation.
"""
from fastapi import FastAPI, BackgroundTasks, Request, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional
import requests
import os
import logging
import uvicorn

import store
import engine
from bootstrap import run_bootstrap
from discovery import scanner, injector
from federation import peer as federation

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s - %(message)s")
logger = logging.getLogger("hermes")

app = FastAPI(title="Hermes API", version="2.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

NETBOX_URL       = os.getenv("NETBOX_URL",       "http://netbox:8080")
SNIPEIT_URL      = os.getenv("SNIPEIT_URL",      "http://snipeit:80")
NETBOX_TOKEN     = os.getenv("NETBOX_TOKEN",     "")
SNIPEIT_TOKEN    = os.getenv("SNIPEIT_TOKEN",    "")
AGENT_TOKEN      = os.getenv("AGENT_TOKEN",      "hermes-agent-secret")
FEDERATION_TOKEN = os.getenv("FEDERATION_TOKEN", "hermes-federation-secret")


# ══════════════════════════════════════════════════════════════
# AUTH HELPERS
# ══════════════════════════════════════════════════════════════
def _check_agent_token(token: str):
    if token != AGENT_TOKEN:
        raise HTTPException(status_code=401, detail="Token de agente inválido")

def _check_federation_token(token: str):
    if token != FEDERATION_TOKEN:
        raise HTTPException(status_code=401, detail="Token de federación inválido")


# ══════════════════════════════════════════════════════════════
# HEALTH
# ══════════════════════════════════════════════════════════════
@app.get("/health")
def health():
    return {"status": "ok", "service": "hermes", "version": "2.0.0"}


@app.get("/api/health/netbox")
def health_netbox():
    try:
        r = requests.get(
            f"{NETBOX_URL}/api/dcim/sites/?limit=1",
            headers={"Authorization": f"Token {NETBOX_TOKEN}"},
            timeout=4,
        )
        return {"ok": r.status_code == 200, "status_code": r.status_code}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.get("/api/health/snipeit")
def health_snipeit():
    try:
        r = requests.get(
            f"{SNIPEIT_URL}/api/v1/locations?limit=1",
            headers={
                "Authorization": f"Bearer {SNIPEIT_TOKEN}",
                "Accept": "application/json",
            },
            timeout=4,
        )
        return {"ok": r.status_code == 200, "status_code": r.status_code}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# LOGS
# ══════════════════════════════════════════════════════════════
@app.get("/api/logs")
def get_logs(limit: int = 40):
    return store.get_logs(limit)


# ══════════════════════════════════════════════════════════════
# BOOTSTRAP — Inicializa datos base en ambos sistemas
# ══════════════════════════════════════════════════════════════
@app.post("/api/bootstrap")
def trigger_bootstrap(background_tasks: BackgroundTasks):
    """Crea categorías, manufacturers, modelos, sites y roles base."""
    background_tasks.add_task(run_bootstrap)
    store.add_log("info", "system", "🚀 Bootstrap iniciado desde la UI.")
    return {"status": "started"}


# ══════════════════════════════════════════════════════════════
# SYNC
# ══════════════════════════════════════════════════════════════
@app.post("/api/sync/full")
def trigger_full_sync(background_tasks: BackgroundTasks):
    background_tasks.add_task(engine.full_sync)
    store.add_log("info", "system", "Sincronización manual iniciada.")
    return {"status": "started"}


# ══════════════════════════════════════════════════════════════
# WEBHOOKS
# ══════════════════════════════════════════════════════════════
@app.post("/webhook/netbox")
async def webhook_netbox(request: Request, background_tasks: BackgroundTasks):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSON inválido")
    event = body.get("event", "unknown")
    background_tasks.add_task(engine.handle_netbox_webhook, event, body)
    return {"received": True}


@app.post("/webhook/snipeit")
async def webhook_snipeit(request: Request, background_tasks: BackgroundTasks):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSON inválido")
    event = body.get("action_type", body.get("event", "unknown"))
    background_tasks.add_task(engine.handle_snipeit_webhook, event, body)
    return {"received": True}


# ══════════════════════════════════════════════════════════════
# DISCOVERY — Escaneo de red
# ══════════════════════════════════════════════════════════════
@app.post("/api/discovery/scan")
async def scan_network(request: Request, background_tasks: BackgroundTasks):
    """
    Escanea un rango IP y descubre hosts activos.
    Body: {"cidr": "192.168.1.0/24", "inject": true}
    """
    body   = await request.json()
    cidr   = body.get("cidr", os.getenv("SCAN_RANGE", "192.168.1.0/24"))
    inject = body.get("inject", True)
    background_tasks.add_task(_run_scan, cidr, inject)
    store.add_log("info", "system", f"🔍 Escaneo iniciado: {cidr}")
    return {"status": "started", "cidr": cidr}


def _run_scan(cidr: str, inject: bool):
    hosts = scanner.scan_range(cidr)
    store.add_log("info", "system", f"🔍 {len(hosts)} hosts activos encontrados en {cidr}")
    if not inject:
        return
    for host in hosts:
        specs = scanner.extract_specs(host["ip"], host["hostname"]) if host.get("ssh_available") else {
            "ip": host["ip"], "hostname": host["hostname"],
            "os": "Desconocido", "os_type": "unknown",
            "cpu": "", "cpu_cores": "?", "ram_gb": "?",
            "disk": "", "mac": "", "serial": "",
            "model": "PC", "manufacturer": "", "source": "ping_only",
        }
        if specs:
            injector.inject_host(specs)


@app.get("/api/discovery/scan-status")
def scan_status():
    logs = store.get_logs(20)
    return {"recent_discovery_logs": [
        l for l in logs
        if any(k in l["msg"].lower() for k in ["escaneo", "host", "descubierto"])
    ]}


# ══════════════════════════════════════════════════════════════
# AGENT — Registro de agentes
# ══════════════════════════════════════════════════════════════
@app.post("/api/agent/register")
async def agent_register(
    request: Request,
    background_tasks: BackgroundTasks,
    x_agent_token: Optional[str] = Header(None),
):
    """Endpoint que llaman los agentes instalados en cada PC."""
    _check_agent_token(x_agent_token or "")
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSON inválido")

    hostname   = data.get("hostname", data.get("ip", "desconocido"))
    software   = data.pop("software",   [])
    os_license = data.pop("os_license", None)

    store.add_log("info", "system", f"📡 Agente registrado: {hostname} ({len(software)} programas detectados)")
    background_tasks.add_task(_process_agent, data, software, os_license)
    return {"status": "accepted", "hostname": hostname}


def _process_agent(specs: dict, software: list, os_license: dict | None):
    """Inyecta el host y luego procesa sus licencias."""
    from license_injector import inject_licenses

    # 1. Crear/actualizar el activo
    result = injector.inject_host(specs)

    # 2. Si se creó/encontró el activo en Snipe-IT, procesar licencias
    snipe_result = result.get("snipeit")
    if snipe_result and snipe_result.get("id"):
        asset_id = snipe_result["id"]
        all_sw   = software or []
        if os_license:
            inject_licenses(asset_id, all_sw, os_license)
        elif all_sw:
            inject_licenses(asset_id, all_sw)
    else:
        store.add_log("warning", "system",
            f"No se pudo obtener asset_id para {specs.get('hostname','?')}, omitiendo licencias")


# ══════════════════════════════════════════════════════════════
# FEDERATION — Comunicación entre instancias de Hermes
# ══════════════════════════════════════════════════════════════
@app.get("/api/federation/peers")
def list_peers():
    return federation.get_peers()


@app.post("/api/federation/peers")
async def add_peer(request: Request):
    body  = await request.json()
    name  = body.get("name")
    url   = body.get("url")
    token = body.get("token", FEDERATION_TOKEN)
    if not name or not url:
        raise HTTPException(status_code=400, detail="Se requiere name y url")
    peer = federation.register_peer(name, url, token)
    store.add_log("info", "system", f"🤝 Peer registrado: {name} @ {url}")
    return peer


@app.delete("/api/federation/peers/{name}")
def delete_peer(name: str):
    federation.remove_peer(name)
    return {"status": "removed", "name": name}


@app.post("/api/federation/sync/{peer_name}")
def sync_peer(peer_name: str, background_tasks: BackgroundTasks):
    from sync.snipeit import get_assets
    local_assets = get_assets(limit=500)
    background_tasks.add_task(federation.sync_with_peer, peer_name, local_assets)
    store.add_log("info", "system", f"🤝 Sync iniciado con peer: {peer_name}")
    return {"status": "started", "peer": peer_name}


@app.post("/api/federation/sync-all")
def sync_all_peers(background_tasks: BackgroundTasks):
    peers = federation.get_peers()
    if not peers:
        return {"status": "no_peers", "message": "No hay peers registrados"}
    from sync.snipeit import get_assets
    local_assets = get_assets(limit=500)
    for p in peers:
        background_tasks.add_task(federation.sync_with_peer, p["name"], local_assets)
    store.add_log("info", "system", f"🤝 Sync iniciado con {len(peers)} peers")
    return {"status": "started", "peers": [p["name"] for p in peers]}


@app.post("/api/federation/receive")
async def federation_receive(
    request: Request,
    background_tasks: BackgroundTasks,
    x_federation_token: Optional[str] = Header(None),
):
    _check_federation_token(x_federation_token or "")
    body   = await request.json()
    sender = body.get("sender", "desconocido")
    assets = body.get("assets", [])
    store.add_log("info", "system", f"📥 {len(assets)} assets recibidos de {sender}")
    for asset in assets:
        background_tasks.add_task(injector.inject_host, asset)
    return {"status": "accepted", "count": len(assets)}


@app.get("/api/federation/export")
def federation_export(x_federation_token: Optional[str] = Header(None)):
    _check_federation_token(x_federation_token or "")
    from sync.snipeit import get_assets
    assets = get_assets(limit=500)
    return {"assets": assets, "count": len(assets)}


@app.post("/api/federation/check-peers")
def check_peers():
    return {"peers": federation.check_all_peers()}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")