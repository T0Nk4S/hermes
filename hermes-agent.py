#!/usr/bin/env python3
"""
hermes-agent.py
Recolecta specs y software instalado de esta PC y los reporta a Hermes.
El token es fijo — debe coincidir con AGENT_TOKEN en hermes.env
"""
import platform
import socket
import json
import sys
import subprocess
import os

# ══════════════════════════════════════════════════════════════
# TOKEN FIJO — debe coincidir con AGENT_TOKEN en hermes.env
# ══════════════════════════════════════════════════════════════
AGENT_TOKEN = "hermes-agent-secret"

try:
    import requests
except ImportError:
    print("Instalando requests...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests", "-q"])
    import requests


# ══════════════════════════════════════════════════════════════
# CONEXIÓN INTERACTIVA
# ══════════════════════════════════════════════════════════════
def ask_connection() -> str:
    print("=" * 47)
    print("  Hermes Agent")
    print("=" * 47)
    print(f"  Este equipo : {socket.gethostname()}")
    print(f"  IP local    : {_get_local_ip()}")
    print(f"  OS          : {platform.system()} {platform.release()}")
    print("=" * 47)
    print()

    ip = input("  IP de Hermes (ej: 10.42.0.1): ").strip()
    if not ip:
        print("IP requerida. Saliendo.")
        sys.exit(1)

    puerto = input("  Puerto [8085]: ").strip() or "8085"

    if not ip.startswith("http://") and not ip.startswith("https://"):
        base = f"http://{ip}:{puerto}"
    else:
        base = f"{ip}:{puerto}"

    print(f"\n  Conectando a: {base}\n")
    return base


# ══════════════════════════════════════════════════════════════
# RECOLECCIÓN DE SPECS
# ══════════════════════════════════════════════════════════════
def collect_specs() -> dict:
    os_type = platform.system().lower()
    if os_type == "linux":
        return _linux_specs()
    elif os_type == "windows":
        return _windows_specs()
    return _basic_specs()


def _basic_specs() -> dict:
    return {
        "hostname":     socket.gethostname(),
        "ip":           _get_local_ip(),
        "os":           platform.platform(),
        "os_type":      platform.system().lower(),
        "cpu":          platform.processor() or "Desconocido",
        "cpu_cores":    str(_cpu_count()),
        "ram_gb":       "?",
        "disk":         "?",
        "mac":          _get_mac(),
        "serial":       "",
        "model":        platform.machine(),
        "manufacturer": "",
        "source":       "agent",
    }


def _linux_specs() -> dict:
    specs = _basic_specs()
    specs["os"]           = _run("cat /etc/os-release 2>/dev/null | grep PRETTY_NAME | cut -d= -f2 | tr -d '\"'") or platform.platform()
    specs["cpu"]          = _run("grep 'model name' /proc/cpuinfo | head -1 | cut -d: -f2").strip() or platform.processor()
    specs["cpu_cores"]    = _run("nproc") or str(_cpu_count())
    specs["model"]        = _run("sudo dmidecode -s system-product-name 2>/dev/null") or "PC Linux"
    specs["manufacturer"] = _run("sudo dmidecode -s system-manufacturer 2>/dev/null") or ""
    specs["serial"]       = _run("sudo dmidecode -s system-serial-number 2>/dev/null") or ""
    specs["source"]       = "agent_linux"
    ram_kb = _run("grep MemTotal /proc/meminfo | awk '{print $2}'")
    if ram_kb and ram_kb.isdigit():
        specs["ram_gb"] = round(int(ram_kb) / 1024 / 1024, 1)
    specs["disk"] = _run("df -h / | tail -1 | awk '{print $2}'") or "?"
    return specs


def _windows_specs() -> dict:
    specs = _basic_specs()
    specs["cpu"]          = _ps("(Get-CimInstance Win32_Processor).Name") or platform.processor()
    specs["cpu_cores"]    = _ps("(Get-CimInstance Win32_Processor).NumberOfCores") or str(_cpu_count())
    specs["os"]           = _ps("(Get-CimInstance Win32_OperatingSystem).Caption") or platform.platform()
    specs["model"]        = _ps("(Get-CimInstance Win32_ComputerSystem).Model") or "PC Windows"
    specs["manufacturer"] = _ps("(Get-CimInstance Win32_ComputerSystem).Manufacturer") or ""
    specs["serial"]       = _ps("(Get-CimInstance Win32_BIOS).SerialNumber") or ""
    specs["source"]       = "agent_windows"
    ram = _ps("[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)")
    specs["ram_gb"] = ram or "?"
    disk = _ps("[math]::Round((Get-Disk 0).Size/1GB)")
    specs["disk"] = f"{disk} GB" if disk else "?"
    return specs


# ══════════════════════════════════════════════════════════════
# DETECCIÓN DE SOFTWARE Y LICENCIAS
# ══════════════════════════════════════════════════════════════
def collect_software() -> tuple[list, dict | None]:
    """
    Detecta software instalado y licencia del OS.
    Devuelve (lista_software, os_license)
    """
    os_type = platform.system().lower()

    if os_type == "windows":
        software  = _windows_software()
        os_lic    = _windows_os_license()
    elif os_type == "linux":
        software  = _linux_software()
        os_lic    = _linux_os_license()
    else:
        software  = []
        os_lic    = None

    return software, os_lic


def _windows_software() -> list[dict]:
    ps_cmd = r"""
    $paths = @(
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    $results = @()
    foreach ($path in $paths) {
        if (Test-Path $path) {
            $results += Get-ItemProperty $path |
                Where-Object { $_.DisplayName -ne $null -and $_.DisplayName -ne '' } |
                Select-Object DisplayName, DisplayVersion, Publisher
        }
    }
    $results | Sort-Object DisplayName -Unique |
        ForEach-Object { "$($_.DisplayName)|$($_.DisplayVersion)|$($_.Publisher)" }
    """
    software = []
    try:
        result = subprocess.run(
            ["powershell", "-Command", ps_cmd],
            capture_output=True, text=True, timeout=30
        )
        for line in result.stdout.strip().splitlines():
            parts = line.split("|")
            if parts and parts[0].strip():
                software.append({
                    "name":      parts[0].strip(),
                    "version":   parts[1].strip() if len(parts) > 1 else "",
                    "publisher": parts[2].strip() if len(parts) > 2 else "",
                })
    except Exception as e:
        print(f"  ⚠️  No se pudo leer software Windows: {e}")
    return _filter_software(software)


def _linux_software() -> list[dict]:
    software = []

    # dpkg (Debian/Ubuntu)
    try:
        r = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}|${Version}|${Maintainer}\n"],
            capture_output=True, text=True, timeout=20
        )
        if r.returncode == 0:
            for line in r.stdout.strip().splitlines():
                parts = line.split("|")
                if parts[0].strip():
                    software.append({
                        "name":      parts[0].strip(),
                        "version":   parts[1].strip() if len(parts) > 1 else "",
                        "publisher": parts[2].strip() if len(parts) > 2 else "",
                    })
            if software:
                return _filter_software(software)
    except FileNotFoundError:
        pass

    # rpm (Fedora/RHEL)
    try:
        r = subprocess.run(
            ["rpm", "-qa", "--queryformat", "%{NAME}|%{VERSION}|%{VENDOR}\n"],
            capture_output=True, text=True, timeout=20
        )
        if r.returncode == 0:
            for line in r.stdout.strip().splitlines():
                parts = line.split("|")
                if parts[0].strip():
                    software.append({
                        "name":      parts[0].strip(),
                        "version":   parts[1].strip() if len(parts) > 1 else "",
                        "publisher": parts[2].strip() if len(parts) > 2 else "",
                    })
    except FileNotFoundError:
        pass

    return _filter_software(software)


def _windows_os_license() -> dict:
    try:
        os_name = _ps("(Get-CimInstance Win32_OperatingSystem).Caption")
        return {
            "name":      os_name or f"Windows {platform.release()}",
            "version":   platform.version(),
            "publisher": "Microsoft",
            "is_os":     True,
        }
    except Exception:
        return {
            "name":      f"Windows {platform.release()}",
            "version":   platform.version(),
            "publisher": "Microsoft",
            "is_os":     True,
        }


def _linux_os_license() -> dict:
    try:
        os_name = ""
        os_ver  = ""
        with open("/etc/os-release") as f:
            for line in f:
                if line.startswith("PRETTY_NAME="):
                    os_name = line.split("=", 1)[1].strip().strip('"')
                elif line.startswith("VERSION_ID="):
                    os_ver = line.split("=", 1)[1].strip().strip('"')
        return {
            "name":      os_name or "Linux",
            "version":   os_ver,
            "publisher": _linux_publisher(os_name),
            "is_os":     True,
        }
    except Exception:
        return {
            "name":      "Linux",
            "version":   platform.release(),
            "publisher": "Open Source",
            "is_os":     True,
        }


def _linux_publisher(os_name: str) -> str:
    mapping = {
        "ubuntu": "Canonical", "debian": "Debian Project",
        "fedora": "Red Hat",   "centos": "Red Hat",
        "arch":   "Arch Linux","mint":   "Linux Mint",
        "opensuse":"SUSE",     "manjaro":"Manjaro",
    }
    for k, v in mapping.items():
        if k in os_name.lower():
            return v
    return "Open Source"


# Software relevante para licencias
_RELEVANT = [
    "microsoft office", "office 365", "microsoft 365", "word", "excel",
    "powerpoint", "outlook", "teams", "visio", "project", "onenote",
    "adobe", "photoshop", "illustrator", "acrobat", "premiere",
    "lightroom", "indesign", "after effects",
    "visual studio", "jetbrains", "pycharm", "intellij", "webstorm",
    "norton", "kaspersky", "avast", "eset", "malwarebytes", "bitdefender",
    "mcafee", "avira", "sophos",
    "autocad", "solidworks", "sketchup", "corel",
    "slack", "zoom", "webex", "anydesk", "teamviewer",
    "vmware", "virtualbox", "7-zip", "winrar",
    "notepad++", "sublime text", "git", "filezilla",
    "chrome", "firefox", "opera", "brave",
    "vlc", "spotify", "discord",
    "libreoffice", "gimp", "inkscape", "blender",
]

_IGNORE = [
    "vc_redist", "visual c++", "windows sdk", "driver", "runtime",
    "hotfix", "update for", "service pack", "^kb",
]


def _filter_software(software: list[dict]) -> list[dict]:
    import re
    relevant = []
    seen     = set()

    for item in software:
        name = item.get("name", "").strip()
        if not name or name.lower() in seen:
            continue

        name_lower = name.lower()

        # Ignorar sistema/drivers
        if any(re.search(p, name_lower) for p in _IGNORE):
            continue

        # En Windows incluir todo lo que no sea sistema
        # En Linux solo los relevantes
        if platform.system().lower() == "windows":
            is_relevant = True
        else:
            is_relevant = any(kw in name_lower for kw in _RELEVANT)

        if is_relevant:
            seen.add(name_lower)
            relevant.append(item)

    return relevant


# ══════════════════════════════════════════════════════════════
# ENVÍO A HERMES
# ══════════════════════════════════════════════════════════════
def report_to_hermes(hermes_url: str, specs: dict,
                     software: list, os_license: dict | None) -> bool:
    url = f"{hermes_url.rstrip('/')}/api/agent/register"

    payload = {
        **specs,
        "software":   software,
        "os_license": os_license,
    }

    try:
        r = requests.post(
            url,
            headers={
                "X-Agent-Token": AGENT_TOKEN,
                "Content-Type":  "application/json",
            },
            json=payload,
            timeout=15,
        )
        if r.status_code == 200:
            print(f"\n  ✅ Registrado correctamente")
            print(f"     Hostname : {specs['hostname']}")
            print(f"     IP       : {specs['ip']}")
            print(f"     OS       : {specs.get('os', '?')}")
            print(f"     CPU      : {specs.get('cpu', '?')}")
            print(f"     RAM      : {specs.get('ram_gb', '?')} GB")
            print(f"     Software : {len(software)} programas detectados")
            return True
        elif r.status_code == 401:
            print("\n  ❌ Token inválido — verifica AGENT_TOKEN en hermes.env")
            return False
        else:
            print(f"\n  ❌ Error {r.status_code}: {r.text[:200]}")
            return False
    except requests.exceptions.ConnectionError:
        print(f"\n  ❌ No se pudo conectar a {hermes_url}")
        print("     Verifica que Hermes esté corriendo y la IP sea correcta")
        return False
    except Exception as e:
        print(f"\n  ❌ Error: {e}")
        return False


# ══════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════
def _run(cmd: str) -> str:
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=5)
        return r.stdout.strip()
    except Exception:
        return ""


def _ps(cmd: str) -> str:
    return _run(f'powershell -Command "{cmd}"')


def _get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _get_mac() -> str:
    try:
        import uuid
        mac = uuid.getnode()
        return ':'.join(('%012X' % mac)[i:i+2] for i in range(0, 12, 2))
    except Exception:
        return ""


def _cpu_count() -> int:
    try:
        return os.cpu_count() or 1
    except Exception:
        return 1


# ══════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    hermes_url = ask_connection()

    print("  Recolectando información del equipo...")
    specs = collect_specs()

    print("  Detectando software instalado...")
    software, os_license = collect_software()

    print()
    print("  ─── Resumen ───────────────────────────────────")
    print(f"  Hostname : {specs['hostname']}")
    print(f"  IP       : {specs['ip']}")
    print(f"  OS       : {specs.get('os', '?')}")
    print(f"  CPU      : {specs.get('cpu', '?')}")
    print(f"  RAM      : {specs.get('ram_gb', '?')} GB")
    print(f"  Disco    : {specs.get('disk', '?')}")
    print(f"  Modelo   : {specs.get('model', '?')}")
    print(f"  Software : {len(software)} programas")
    if software:
        for sw in software[:5]:
            print(f"    • {sw['name']} {sw.get('version','')}")
        if len(software) > 5:
            print(f"    ... y {len(software)-5} más")
    print("  ───────────────────────────────────────────────")
    print()

    confirmar = input("  ¿Enviar a Hermes? [S/n]: ").strip().lower()
    if confirmar in ("", "s", "si", "y", "yes"):
        report_to_hermes(hermes_url, specs, software, os_license)
    else:
        print("  Cancelado.")

    print()
    input("  Presiona Enter para salir...")