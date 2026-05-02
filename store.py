"""
store.py
Estado global compartido entre FastAPI y Flask.
"""
from datetime import datetime
from collections import deque
import threading

_lock = threading.Lock()

# Cola circular de los últimos 200 eventos
_logs: deque = deque(maxlen=200)

# Contadores de sincronización
_stats = {
    "total_synced": 0,
    "errors": 0,
    "last_sync": None,
    "netbox_to_snipe": 0,
    "snipe_to_netbox": 0,
    "locations_synced": 0,
    "ips_synced": 0,
}


def add_log(level: str, source: str, message: str):
    with _lock:
        _logs.appendleft({
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "level": level,   # info | success | error | warning
            "source": source, # netbox | snipeit | system
            "msg": message,
        })
        if level == "error":
            _stats["errors"] += 1


def increment(key: str, amount: int = 1):
    with _lock:
        if key in _stats:
            _stats[key] += amount
        _stats["last_sync"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _stats["total_synced"] += amount


def get_logs(limit: int = 50):
    with _lock:
        return list(_logs)[:limit]


def get_stats():
    with _lock:
        return dict(_stats)


def reset_errors():
    with _lock:
        _stats["errors"] = 0