"""
federation/peer.py
Maneja la comunicación entre instancias de Hermes en la misma red.
Permite registrar peers y sincronizar datos entre ellos.
"""
import requests
import os
import logging
import json
from datetime import datetime

logger = logging.getLogger("federation")

FEDERATION_TOKEN = os.getenv("FEDERATION_TOKEN", "hermes-federation-secret")
MY_NAME          = os.getenv("HERMES_NAME", "hermes-principal")
MY_URL           = os.getenv("HERMES_URL", "http://localhost:8085")

# Peers registrados en memoria: {name: {url, token, last_seen}}
_peers: dict = {}


# ══════════════════════════════════════════════════════════════
# GESTIÓN DE PEERS
# ══════════════════════════════════════════════════════════════
def register_peer(name: str, url: str, token: str) -> dict:
    """Registra una instancia remota de Hermes como peer."""
    _peers[name] = {
        "name":      name,
        "url":       url.rstrip("/"),
        "token":     token,
        "last_seen": None,
        "status":    "unknown",
    }
    logger.info(f"Peer registrado: {name} @ {url}")
    return _peers[name]


def get_peers() -> list:
    return list(_peers.values())


def get_peer(name: str) -> dict | None:
    return _peers.get(name)


def remove_peer(name: str):
    _peers.pop(name, None)


# ══════════════════════════════════════════════════════════════
# HEALTH DE PEERS
# ══════════════════════════════════════════════════════════════
def check_peer_health(name: str) -> bool:
    """Verifica si un peer está activo."""
    peer = _peers.get(name)
    if not peer:
        return False
    try:
        r = requests.get(
            f"{peer['url']}/health",
            headers={"X-Federation-Token": peer["token"]},
            timeout=4,
        )
        alive = r.status_code == 200
        _peers[name]["status"]    = "online" if alive else "offline"
        _peers[name]["last_seen"] = datetime.now().isoformat() if alive else None
        return alive
    except Exception:
        _peers[name]["status"] = "offline"
        return False


def check_all_peers() -> dict:
    return {name: check_peer_health(name) for name in _peers}


# ══════════════════════════════════════════════════════════════
# ENVÍO DE DATOS A PEERS
# ══════════════════════════════════════════════════════════════
def push_assets_to_peer(name: str, assets: list) -> bool:
    """Envía assets/devices a un peer remoto."""
    peer = _peers.get(name)
    if not peer:
        logger.error(f"Peer '{name}' no encontrado")
        return False
    try:
        r = requests.post(
            f"{peer['url']}/api/federation/receive",
            headers={
                "X-Federation-Token": peer["token"],
                "Content-Type": "application/json",
            },
            json={
                "sender":    MY_NAME,
                "sender_url": MY_URL,
                "timestamp": datetime.now().isoformat(),
                "assets":    assets,
            },
            timeout=15,
        )
        if r.status_code == 200:
            logger.info(f"✅ {len(assets)} assets enviados a {name}")
            return True
        else:
            logger.error(f"Error enviando a {name}: {r.status_code} {r.text[:200]}")
            return False
    except Exception as e:
        logger.error(f"Excepción enviando a {name}: {e}")
        return False


def pull_assets_from_peer(name: str) -> list:
    """Solicita los assets de un peer remoto."""
    peer = _peers.get(name)
    if not peer:
        return []
    try:
        r = requests.get(
            f"{peer['url']}/api/federation/export",
            headers={"X-Federation-Token": peer["token"]},
            timeout=10,
        )
        if r.status_code == 200:
            data = r.json()
            assets = data.get("assets", [])
            logger.info(f"📥 {len(assets)} assets recibidos de {name}")
            return assets
        return []
    except Exception as e:
        logger.error(f"Error obteniendo assets de {name}: {e}")
        return []


def sync_with_peer(name: str, local_assets: list) -> dict:
    """
    Sincronización bidireccional con un peer:
    1. Envía assets locales al peer
    2. Recibe assets del peer e importa los nuevos
    """
    from discovery.injector import inject_host
    import store

    result = {"sent": 0, "received": 0, "imported": 0, "errors": 0}

    if not check_peer_health(name):
        store.add_log("error", "system", f"🔴 Peer '{name}' no disponible para sincronizar")
        return result

    store.add_log("info", "system", f"🤝 Iniciando sync con peer: {name}")

    # Enviar locales
    if local_assets:
        ok = push_assets_to_peer(name, local_assets)
        if ok:
            result["sent"] = len(local_assets)
            store.add_log("success", "system", f"📤 {len(local_assets)} assets enviados a {name}")

    # Recibir remotos
    remote_assets = pull_assets_from_peer(name)
    result["received"] = len(remote_assets)

    for asset in remote_assets:
        try:
            inject_host(asset)
            result["imported"] += 1
        except Exception as e:
            result["errors"] += 1
            store.add_log("error", "system", f"❌ Error importando {asset.get('hostname', '?')}: {e}")

    if result["imported"] > 0:
        store.add_log("success", "system", f"📥 {result['imported']} assets importados de {name}")

    return result