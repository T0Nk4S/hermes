"""
discovery/scanner.py
Escanea un rango IP, detecta hosts activos y extrae sus specs via SSH.
Soporta Windows (WMI via SSH) y Linux (comandos estándar).
"""
import ipaddress
import socket
import subprocess
import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger("scanner")

SSH_USER     = os.getenv("DISCOVERY_SSH_USER", "")
SSH_PASSWORD = os.getenv("DISCOVERY_SSH_PASSWORD", "")
SSH_KEY_PATH = os.getenv("DISCOVERY_SSH_KEY", "")
SSH_PORT     = int(os.getenv("DISCOVERY_SSH_PORT", "22"))
SCAN_TIMEOUT = int(os.getenv("DISCOVERY_TIMEOUT", "3"))
MAX_WORKERS  = int(os.getenv("DISCOVERY_WORKERS", "20"))


# ══════════════════════════════════════════════════════════════
# PING — detecta hosts activos
# ══════════════════════════════════════════════════════════════
def ping(ip: str) -> bool:
    """Ping rápido para saber si el host responde."""
    try:
        result = subprocess.run(
            ["ping", "-c", "1", "-W", str(SCAN_TIMEOUT), str(ip)],
            capture_output=True, timeout=SCAN_TIMEOUT + 1
        )
        return result.returncode == 0
    except Exception:
        return False


def is_port_open(ip: str, port: int = 22) -> bool:
    """Verifica si el puerto SSH está abierto."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(SCAN_TIMEOUT)
        result = s.connect_ex((str(ip), port))
        s.close()
        return result == 0
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════
# ESCANEO DE RANGO
# ══════════════════════════════════════════════════════════════
def scan_range(cidr: str) -> list[dict]:
    """
    Escanea un rango CIDR (ej: 192.168.1.0/24).
    Devuelve lista de hosts activos con IP y hostname.
    """
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError as e:
        logger.error(f"Rango CIDR inválido '{cidr}': {e}")
        return []

    hosts = list(network.hosts())
    logger.info(f"Escaneando {len(hosts)} IPs en {cidr}...")

    active = []

    def check_host(ip):
        ip_str = str(ip)
        if ping(ip_str):
            hostname = _resolve_hostname(ip_str)
            ssh_open = is_port_open(ip_str, SSH_PORT)
            return {"ip": ip_str, "hostname": hostname, "ssh_available": ssh_open}
        return None

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {ex.submit(check_host, ip): ip for ip in hosts}
        for future in as_completed(futures):
            result = future.result()
            if result:
                active.append(result)
                logger.info(f"Host activo: {result['ip']} ({result['hostname']})")

    logger.info(f"Escaneo completo: {len(active)} hosts activos de {len(hosts)}")
    return active


def _resolve_hostname(ip: str) -> str:
    try:
        return socket.gethostbyaddr(ip)[0]
    except Exception:
        return ip


# ══════════════════════════════════════════════════════════════
# EXTRACCIÓN DE SPECS VIA SSH
# ══════════════════════════════════════════════════════════════
def extract_specs(ip: str, hostname: str) -> dict | None:
    """
    Se conecta via SSH y extrae specs del host.
    Detecta automáticamente si es Linux o Windows.
    """
    if not SSH_USER:
        logger.warning(f"Sin credenciales SSH configuradas, omitiendo {ip}")
        return None

    try:
        import paramiko
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        connect_kwargs = {
            "hostname": ip,
            "port": SSH_PORT,
            "username": SSH_USER,
            "timeout": 10,
        }
        if SSH_KEY_PATH and os.path.exists(SSH_KEY_PATH):
            connect_kwargs["key_filename"] = SSH_KEY_PATH
        elif SSH_PASSWORD:
            connect_kwargs["password"] = SSH_PASSWORD
        else:
            logger.warning(f"Sin método de autenticación SSH para {ip}")
            return None

        client.connect(**connect_kwargs)

        # Detectar OS
        os_type = _detect_os(client)
        if os_type == "linux":
            specs = _extract_linux(client, ip, hostname)
        elif os_type == "windows":
            specs = _extract_windows(client, ip, hostname)
        else:
            specs = _basic_info(ip, hostname)

        client.close()
        return specs

    except ImportError:
        logger.error("paramiko no instalado. Agrega 'paramiko' a requirements.txt")
        return None
    except Exception as e:
        logger.error(f"SSH falló en {ip}: {e}")
        return _basic_info(ip, hostname)


def _run(client, cmd: str) -> str:
    """Ejecuta un comando SSH y devuelve stdout limpio."""
    try:
        _, stdout, _ = client.exec_command(cmd, timeout=8)
        return stdout.read().decode().strip()
    except Exception:
        return ""


def _detect_os(client) -> str:
    result = _run(client, "uname -s 2>/dev/null || echo windows")
    if "Linux" in result or "Darwin" in result:
        return "linux"
    if "windows" in result.lower():
        return "windows"
    return "unknown"


def _extract_linux(client, ip: str, hostname: str) -> dict:
    """Extrae specs de un host Linux."""
    cpu_model  = _run(client, "grep 'model name' /proc/cpuinfo | head -1 | cut -d: -f2")
    cpu_cores  = _run(client, "nproc")
    ram_kb     = _run(client, "grep MemTotal /proc/meminfo | awk '{print $2}'")
    disk_info  = _run(client, "df -h / | tail -1 | awk '{print $2}'")
    os_name    = _run(client, "cat /etc/os-release | grep PRETTY_NAME | cut -d= -f2 | tr -d '\"'")
    mac_addr   = _run(client, "cat /sys/class/net/$(ip route show default | awk '/default/ {print $5}')/address 2>/dev/null")
    serial     = _run(client, "sudo dmidecode -s system-serial-number 2>/dev/null || echo ''")
    model      = _run(client, "sudo dmidecode -s system-product-name 2>/dev/null || echo 'PC Linux'")
    manuf      = _run(client, "sudo dmidecode -s system-manufacturer 2>/dev/null || echo ''")

    ram_gb = round(int(ram_kb) / 1024 / 1024, 1) if ram_kb.isdigit() else "?"

    return {
        "ip": ip,
        "hostname": hostname.split(".")[0],
        "os": os_name or "Linux",
        "os_type": "linux",
        "cpu": cpu_model.strip() or "Desconocido",
        "cpu_cores": cpu_cores or "?",
        "ram_gb": ram_gb,
        "disk": disk_info or "?",
        "mac": mac_addr or "",
        "serial": serial or "",
        "model": model or "PC Linux",
        "manufacturer": manuf or "",
        "source": "ssh_linux",
    }


def _extract_windows(client, ip: str, hostname: str) -> dict:
    """Extrae specs de un host Windows via SSH + PowerShell."""
    cpu    = _run(client, 'powershell -Command "Get-CimInstance Win32_Processor | Select-Object -ExpandProperty Name"')
    cores  = _run(client, 'powershell -Command "(Get-CimInstance Win32_Processor).NumberOfCores"')
    ram    = _run(client, 'powershell -Command "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)"')
    disk   = _run(client, 'powershell -Command "[math]::Round((Get-Disk 0).Size/1GB))"')
    os_ver = _run(client, 'powershell -Command "(Get-CimInstance Win32_OperatingSystem).Caption"')
    serial = _run(client, 'powershell -Command "(Get-CimInstance Win32_BIOS).SerialNumber"')
    model  = _run(client, 'powershell -Command "(Get-CimInstance Win32_ComputerSystem).Model"')
    manuf  = _run(client, 'powershell -Command "(Get-CimInstance Win32_ComputerSystem).Manufacturer"')
    mac    = _run(client, 'powershell -Command "(Get-NetAdapter | Where-Object {$_.Status -eq \'Up\'} | Select-Object -First 1).MacAddress"')

    return {
        "ip": ip,
        "hostname": hostname.split(".")[0],
        "os": os_ver or "Windows",
        "os_type": "windows",
        "cpu": cpu or "Desconocido",
        "cpu_cores": cores or "?",
        "ram_gb": ram or "?",
        "disk": f"{disk} GB" if disk else "?",
        "mac": mac or "",
        "serial": serial or "",
        "model": model or "PC Windows",
        "manufacturer": manuf or "",
        "source": "ssh_windows",
    }


def _basic_info(ip: str, hostname: str) -> dict:
    """Info mínima cuando SSH no está disponible."""
    return {
        "ip": ip,
        "hostname": hostname.split(".")[0],
        "os": "Desconocido",
        "os_type": "unknown",
        "cpu": "Desconocido",
        "cpu_cores": "?",
        "ram_gb": "?",
        "disk": "?",
        "mac": "",
        "serial": "",
        "model": "PC",
        "manufacturer": "",
        "source": "ping_only",
    }