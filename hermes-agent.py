#!/usr/bin/env python3
"""
hermes-agent.py — v2.0
Recolecta TODO lo que puede de esta PC y lo reporta a Hermes:
  · Specs base       (CPU, RAM, disco, red, serial, modelo)
  · Componentes      (slots RAM, discos individuales, GPU, NICs)
  · Periféricos USB  (teclado, mouse, hub, cámara, auriculares…)
  · Monitores        (via EDID / xrandr / PowerShell)
  · Impresoras
  · Software         (apps instaladas filtradas por relevancia)
  · Licencias        (OS + apps comerciales detectadas)
  · Consumibles      (batería de laptop, cartuchos de impresora)

Compatible con Linux (Fedora/Ubuntu/Debian/Arch) y Windows.
Corre en la PC cliente — solo necesita Python 3.9+ y acceso de red a Hermes.
"""

import platform
import socket
import json
import sys
import subprocess
import os
import re

# ══════════════════════════════════════════════════════════════
# TOKEN — debe coincidir con AGENT_TOKEN en hermes.env
# ══════════════════════════════════════════════════════════════
AGENT_TOKEN = "hermes-agent-secret"

try:
    import requests
except ImportError:
    print("Instalando requests...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests", "-q"])
    import requests

OS_TYPE = platform.system().lower()  # "linux" | "windows"


# ══════════════════════════════════════════════════════════════
# HELPERS BÁSICOS
# ══════════════════════════════════════════════════════════════

def _run(cmd: str, timeout: int = 6) -> str:
    """Ejecuta comando shell, devuelve stdout limpio o ''."""
    try:
        r = subprocess.run(
            cmd, shell=True, capture_output=True,
            text=True, timeout=timeout
        )
        return r.stdout.strip()
    except Exception:
        return ""


def _run_lines(cmd: str, timeout: int = 6) -> list[str]:
    return [l for l in _run(cmd, timeout).splitlines() if l.strip()]


def _ps(cmd: str, timeout: int = 20) -> str:
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=timeout
        )
        return r.stdout.strip()
    except Exception:
        return ""

def _ps_lines(cmd: str, timeout: int = 10) -> list[str]:
    return [l for l in _ps(cmd, timeout).splitlines() if l.strip()]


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


def _safe_int(val, default=0) -> int:
    try:
        return int(str(val).strip())
    except Exception:
        return default


def _safe_float(val, default=0.0) -> float:
    try:
        return float(str(val).strip())
    except Exception:
        return default

def _deduplicate(peripherals):
    seen = set()
    result = []

    for p in peripherals:
        key = (p.get("category"), p.get("name"))
        if key not in seen:
            seen.add(key)
            result.append(p)

    return result

# ══════════════════════════════════════════════════════════════
# 1. SPECS BASE
# ══════════════════════════════════════════════════════════════

def collect_specs() -> dict:
    if OS_TYPE == "linux":
        return _linux_specs()
    elif OS_TYPE == "windows":
        return _windows_specs()
    return _basic_specs()


def _basic_specs() -> dict:
    return {
        "hostname":     socket.gethostname(),
        "ip":           _get_local_ip(),
        "os":           platform.platform(),
        "os_type":      OS_TYPE,
        "cpu":          platform.processor() or "Desconocido",
        "cpu_cores":    str(os.cpu_count() or 1),
        "cpu_threads":  str(os.cpu_count() or 1),
        "cpu_freq_mhz": "",
        "ram_gb":       "?",
        "ram_slots":    [],
        "disk":         "?",
        "mac":          _get_mac(),
        "serial":       "",
        "model":        platform.machine(),
        "manufacturer": "",
        "bios_version": "",
        "source":       "agent_basic",
    }


def _linux_specs() -> dict:
    specs = _basic_specs()
    specs["source"] = "agent_linux"

    # OS bonito
    specs["os"] = (
        _run("grep PRETTY_NAME /etc/os-release | cut -d= -f2 | tr -d '\"'")
        or platform.platform()
    )

    # CPU
    specs["cpu"] = (
        _run("grep 'model name' /proc/cpuinfo | head -1 | cut -d: -f2").strip()
        or platform.processor()
    )
    specs["cpu_cores"]   = _run("grep -c '^processor' /proc/cpuinfo") or str(os.cpu_count())
    specs["cpu_threads"] = specs["cpu_cores"]

    # Frecuencia máxima
    freq = _run("grep 'cpu MHz' /proc/cpuinfo | head -1 | awk '{print $4}'")
    if freq:
        specs["cpu_freq_mhz"] = freq

    # RAM total
    ram_kb = _run("grep MemTotal /proc/meminfo | awk '{print $2}'")
    if ram_kb and ram_kb.isdigit():
        specs["ram_gb"] = round(int(ram_kb) / 1024 / 1024, 1)

    # Disco raíz
    specs["disk"] = _run("df -h / | tail -1 | awk '{print $2}'") or "?"

    # DMI (requiere sudo — en Fedora con el agente corriendo como root es OK)
    specs["model"]        = _run("dmidecode -s system-product-name 2>/dev/null") or "PC Linux"
    specs["manufacturer"] = _run("dmidecode -s system-manufacturer 2>/dev/null") or ""
    specs["serial"]       = _run("dmidecode -s system-serial-number 2>/dev/null") or ""
    specs["bios_version"] = _run("dmidecode -s bios-version 2>/dev/null") or ""

    return specs


def _windows_specs() -> dict:
    specs = _basic_specs()
    specs["source"] = "agent_windows"

    specs["cpu"]          = _ps("(Get-CimInstance Win32_Processor).Name") or platform.processor()
    specs["cpu_cores"]    = _ps("(Get-CimInstance Win32_Processor).NumberOfCores") or str(os.cpu_count())
    specs["cpu_threads"]  = _ps("(Get-CimInstance Win32_Processor).NumberOfLogicalProcessors") or specs["cpu_cores"]
    specs["cpu_freq_mhz"] = _ps("(Get-CimInstance Win32_Processor).MaxClockSpeed")
    specs["os"]           = _ps("(Get-CimInstance Win32_OperatingSystem).Caption") or platform.platform()
    specs["model"]        = _ps("(Get-CimInstance Win32_ComputerSystem).Model") or "PC Windows"
    specs["manufacturer"] = _ps("(Get-CimInstance Win32_ComputerSystem).Manufacturer") or ""
    specs["serial"]       = _ps("(Get-CimInstance Win32_BIOS).SerialNumber") or ""
    specs["bios_version"] = _ps("(Get-CimInstance Win32_BIOS).SMBIOSBIOSVersion") or ""

    ram = _ps("[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)")
    specs["ram_gb"] = _safe_float(ram, 0) or "?"

    disk = _ps("[math]::Round((Get-Disk 0).Size/1GB)")
    specs["disk"] = f"{disk} GB" if disk else "?"

    return specs


# ══════════════════════════════════════════════════════════════
# 2. COMPONENTES (RAM slots, discos, GPU, NICs)
# ══════════════════════════════════════════════════════════════

def collect_components() -> list[dict]:
    if OS_TYPE == "linux":
        return _linux_components()
    elif OS_TYPE == "windows":
        return _windows_components()
    return []


def _linux_components() -> list[dict]:
    components = []

    # ── RAM (fallback sin dmidecode) ──
    ram_total = _run("grep MemTotal /proc/meminfo | awk '{print $2}'")
    if ram_total:
        gb = round(int(ram_total) / 1024 / 1024, 1)
        components.append({
            "type": "ram_module",
            "name": f"RAM Total {gb} GB",
            "size": f"{gb} GB"
        })

    # ── RAM por slot (si hay permisos) ──
    dmi_mem = _run("sudo dmidecode -t 17 2>/dev/null")
    for block in dmi_mem.split("Memory Device"):
        size = re.search(r"Size:\s+(.+)", block)
        if size and "No Module" not in size.group(1):
            components.append({
                "type": "ram_module",
                "name": f"RAM {size.group(1).strip()}",
                "size": size.group(1).strip()
            })

    # ── Discos (mejorado) ──
    lsblk = _run("lsblk -o NAME,SIZE,TYPE,MODEL -d 2>/dev/null")
    for line in lsblk.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 3 and parts[2] == "disk":
            components.append({
                "type": "storage",
                "name": f"Disk {parts[0]} {parts[1]}",
                "model": " ".join(parts[3:]) if len(parts) > 3 else "",
                "size": parts[1]
            })

    # ── GPU (más robusto) ──
    lspci = _run("lspci | grep -iE 'vga|3d|display'")
    for line in lspci.splitlines():
        components.append({
            "type": "gpu",
            "name": line.split(":")[-1].strip()
        })

    # ── NICs ──
    ip_link = _run("ip -o link show")
    for line in ip_link.splitlines():
        if ":" in line:
            name = line.split(":")[1].strip()
            if name != "lo":
                components.append({
                    "type": "nic",
                    "name": f"NIC {name}"
                })

    return components


def _windows_components() -> list[dict]:
    components = []

    # ─────────────────────────────
    # RAM
    # ─────────────────────────────
    ps_ram = r"""
    Get-CimInstance Win32_PhysicalMemory |
    Select Capacity, Speed, Manufacturer, BankLabel |
    ConvertTo-Json
    """

    try:
        data = json.loads(_ps(ps_ram, timeout=20) or "[]")
        if isinstance(data, dict):
            data = [data]

        for item in data:
            size_bytes = int(item.get("Capacity", 0))
            if size_bytes == 0:
                continue

            size_gb = round(size_bytes / 1024**3, 1)

            components.append({
                "type": "ram_module",
                "name": f"RAM {size_gb} GB",
                "size": f"{size_gb} GB",
                "speed": str(item.get("Speed", "")) + " MHz",
                "manufacturer": item.get("Manufacturer", ""),
                "slot": item.get("BankLabel", ""),
            })
    except Exception:
        pass

    # ─────────────────────────────
    # DISCO
    # ─────────────────────────────
    ps_disk = r"""
    Get-CimInstance Win32_DiskDrive |
    Select Model, Size, InterfaceType |
    ConvertTo-Json
    """

    try:
        data = json.loads(_ps(ps_disk, timeout=20) or "[]")
        if isinstance(data, dict):
            data = [data]

        for item in data:
            size_bytes = int(item.get("Size", 0))
            size_gb = round(size_bytes / 1024**3) if size_bytes else 0

            components.append({
                "type": "storage",
                "name": f"{item.get('Model','')} {size_gb}GB",
                "model": item.get("Model", ""),
                "size": f"{size_gb} GB",
                "interface": item.get("InterfaceType", ""),
            })
    except Exception:
        pass

    # ─────────────────────────────
    # GPU
    # ─────────────────────────────
    ps_gpu = r"""
    Get-CimInstance Win32_VideoController |
    Select Name, AdapterRAM |
    ConvertTo-Json
    """

    try:
        data = json.loads(_ps(ps_gpu, timeout=20) or "[]")
        if isinstance(data, dict):
            data = [data]

        for item in data:
            name = item.get("Name", "")
            if not name:
                continue

            vram = int(item.get("AdapterRAM", 0))
            vram_mb = round(vram / 1024**2) if vram else 0

            components.append({
                "type": "gpu",
                "name": name,
                "vram_mb": str(vram_mb)
            })
    except Exception:
        pass

    # ─────────────────────────────
    # NIC
    # ─────────────────────────────
    ps_nic = r"""
    Get-CimInstance Win32_NetworkAdapter |
    Where-Object { $_.MACAddress -ne $null -and $_.PhysicalAdapter -eq $true } |
    Select Name, MACAddress, Speed |
    ConvertTo-Json
    """

    try:
        data = json.loads(_ps(ps_nic, timeout=20) or "[]")
        if isinstance(data, dict):
            data = [data]

        for item in data:
            name = item.get("Name", "")
            if not name:
                continue

            speed = ""
            try:
                speed_val = int(item.get("Speed", 0))
                if speed_val > 0:
                    speed = f"{round(speed_val / 1e6)} Mbps"
            except:
                pass

            components.append({
                "type": "nic",
                "name": name,
                "mac": item.get("MACAddress", ""),
                "speed": speed
            })
    except Exception:
        pass

    return components

# ══════════════════════════════════════════════════════════════
# 3. PERIFÉRICOS USB (teclado, mouse, hub, cámara, audio…)
# ══════════════════════════════════════════════════════════════

def collect_peripherals() -> list[dict]:
    if OS_TYPE == "linux":
        return _linux_usb_peripherals()
    elif OS_TYPE == "windows":
        return _windows_usb_peripherals()
    return []


# Clasificador por palabras clave en el nombre del dispositivo USB
_USB_CATEGORIES = {
    "keyboard":   ["keyboard", "teclado", "kbd"],
    "mouse":      ["mouse", "ratón", "raton", "trackpad", "trackball", "pointing"],
    "hub":        ["hub", "usb hub", "concentrador"],
    "webcam":     ["webcam", "camera", "camara", "cam"],
    "audio":      ["audio", "headset", "headphone", "auricular", "speaker", "sound",
                   "microphone", "microfono", "mic", "realtek"],
    "storage":    ["storage", "flash", "disk", "drive", "pendrive", "thumb"],
    "printer":    ["printer", "impresora", "mfp", "laserjet", "deskjet", "epson",
                   "canon", "brother", "xerox", "hp officejet"],
    "bluetooth":  ["bluetooth", "bt adapter"],
    "wifi":       ["wifi", "wireless", "wlan", "802.11"],
    "smartphone": ["android", "iphone", "mobile", "smartphone"],
    "gamepad":    ["gamepad", "joystick", "controller", "xbox", "dualshock", "dualsense"],
    "dongle":     ["dongle", "receiver", "usb receiver", "nano receiver"],
    "monitor":    ["monitor", "display", "screen"],
}


def _classify_usb(name: str) -> str:
    name_lower = name.lower()
    for category, keywords in _USB_CATEGORIES.items():
        if any(kw in name_lower for kw in keywords):
            return category
    return "peripheral"


def _linux_usb_peripherals() -> list[dict]:
    peripherals = []
    seen = set()

    lsusb_out = _run("lsusb 2>/dev/null")
    for line in lsusb_out.splitlines():
        if not line.strip():
            continue

        match = re.match(
            r"Bus (\d+) Device (\d+):\s+ID ([0-9a-f]{4}):([0-9a-f]{4})\s*(.*)",
            line, re.IGNORECASE
        )
        if not match:
            continue

        bus, dev, vid, pid, name = (
            match.group(1), match.group(2),
            match.group(3), match.group(4),
            match.group(5).strip()
        )

        if not name:
            continue

        uid = f"{vid}:{pid}"
        if uid in seen:
            continue
        seen.add(uid)

        category = _classify_usb(name)

        peripherals.append({
            "type":         "peripheral",
            "category":     category,
            "name":         name,
            "usb_vid":      vid,
            "usb_pid":      pid,
            "bus":          bus,
            "device":       dev,
        })

    # 🔥 DETECCIÓN REAL DE TECLADO Y MOUSE
    peripherals.extend(_linux_input_devices())

    return _deduplicate(peripherals)

def _linux_input_devices():
    devices = []
    data = _run("cat /proc/bus/input/devices 2>/dev/null")

    blocks = data.split("\n\n")
    for block in blocks:
        name_match = re.search(r'N: Name="(.+)"', block)
        handlers   = re.search(r'H: Handlers=(.+)', block)

        if not name_match or not handlers:
            continue

        name = name_match.group(1)
        h = handlers.group(1)

        if "kbd" in h:
            devices.append({
                "type": "peripheral",
                "category": "keyboard",
                "name": name
            })

        if "mouse" in h:
            devices.append({
                "type": "peripheral",
                "category": "mouse",
                "name": name
            })

    return devices


def _windows_usb_peripherals() -> list[dict]:
    peripherals = []

    ps_cmd = r"""
Get-PnpDevice -PresentOnly |
Select-Object FriendlyName, Manufacturer, Class |
ForEach-Object { "$($_.FriendlyName)|$($_.Manufacturer)|$($_.Class)" }
"""

    seen = set()

    for line in _ps_lines(ps_cmd, timeout=20):
        parts = line.split("|")
        if not parts[0].strip():
            continue

        name = parts[0].strip()
        if name in seen:
            continue
        seen.add(name)

        category = _classify_usb(name)

        peripherals.append({
            "type":         "peripheral",
            "category":     category,
            "name":         name,
            "manufacturer": parts[1].strip() if len(parts) > 1 else "",
        })

    #  DETECCIÓN REAL DE TECLADO
    for line in _ps_lines("Get-PnpDevice -Class Keyboard | Select -ExpandProperty FriendlyName"):
        if line.strip():
            peripherals.append({
                "type": "peripheral",
                "category": "keyboard",
                "name": line.strip()
            })

    #  DETECCIÓN REAL DE MOUSE
    for line in _ps_lines("Get-PnpDevice -Class Mouse | Select -ExpandProperty FriendlyName"):
        if line.strip():
            peripherals.append({
                "type": "peripheral",
                "category": "mouse",
                "name": line.strip()
            })

    return _deduplicate(peripherals)


# ══════════════════════════════════════════════════════════════
# 4. MONITORES
# ══════════════════════════════════════════════════════════════

def collect_monitors() -> list[dict]:
    if OS_TYPE == "linux":
        return _linux_monitors()
    elif OS_TYPE == "windows":
        return _windows_monitors()
    return []


def _linux_monitors() -> list[dict]:
    monitors = []

    # Intento 1: xrandr con DISPLAY
    xrandr = _run("DISPLAY=:0 xrandr --query 2>/dev/null")
    if xrandr:
        for line in xrandr.splitlines():
            if " connected" in line:
                parts = line.split()
                monitors.append({
                    "type": "monitor",
                    "name": parts[0],
                    "resolution": parts[2] if len(parts) > 2 else ""
                })

    # Intento 2: fallback sin GUI (SIEMPRE FUNCIONA)
    if not monitors:
        drm = _run("ls /sys/class/drm | grep -i 'card.*-'")
        for line in drm.splitlines():
            status = _run(f"cat /sys/class/drm/{line}/status 2>/dev/null")
            if "connected" in status:
                monitors.append({
                    "type": "monitor",
                    "name": f"Monitor {line}"
                })

    return monitors

def _windows_monitors() -> list[dict]:
    monitors = []

    ps_cmd = r"""
    Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorID |
    ForEach-Object {
        $name = ($_.UserFriendlyName | Where-Object { $_ -ne 0 } | ForEach-Object {[char]$_}) -join ""
        $mfr  = ($_.ManufacturerName | Where-Object { $_ -ne 0 } | ForEach-Object {[char]$_}) -join ""
        "$name|$mfr"
    }
    """

    for line in _ps_lines(ps_cmd):
        parts = line.split("|")
        if parts[0].strip():
            monitors.append({
                "type": "monitor",
                "name": parts[0].strip(),
                "manufacturer": parts[1].strip() if len(parts) > 1 else ""
            })

    return monitors
# ══════════════════════════════════════════════════════════════
# 5. IMPRESORAS
# ══════════════════════════════════════════════════════════════

def collect_printers() -> list[dict]:
    printers = []
    if OS_TYPE == "linux":
        lpstat = _run("lpstat -p 2>/dev/null")
        for line in lpstat.splitlines():
            # "printer HP_LaserJet is idle..."
            m = re.match(r"printer (\S+)", line)
            if m:
                pname = m.group(1).replace("_", " ")
                printers.append({
                    "type":     "printer",
                    "name":     pname,
                    "category": "printer",
                    "status":   "connected",
                })
        # También via lsusb para impresoras USB
        lsusb_p = _run("lsusb 2>/dev/null | grep -i 'printer\\|laserjet\\|deskjet\\|officejet'")
        for line in lsusb_p.splitlines():
            m = re.search(r"ID [0-9a-f:]+\s+(.*)", line, re.IGNORECASE)
            if m:
                pname = m.group(1).strip()
                if not any(p["name"] == pname for p in printers):
                    printers.append({
                        "type":     "printer",
                        "name":     pname,
                        "category": "printer",
                        "status":   "usb_detected",
                    })

    elif OS_TYPE == "windows":
        ps_cmd = r"""
Get-Printer | ForEach-Object { "$($_.Name)|$($_.DriverName)|$($_.PortName)|$($_.PrinterStatus)" }
"""
        for line in _ps_lines(ps_cmd):
            parts = line.split("|")
            if not parts[0].strip():
                continue
            printers.append({
                "type":     "printer",
                "name":     parts[0].strip(),
                "driver":   parts[1].strip() if len(parts) > 1 else "",
                "port":     parts[2].strip() if len(parts) > 2 else "",
                "status":   parts[3].strip() if len(parts) > 3 else "",
                "category": "printer",
            })

    return printers


# ══════════════════════════════════════════════════════════════
# 6. SOFTWARE Y LICENCIAS
# ══════════════════════════════════════════════════════════════

def collect_software_and_licenses() -> tuple[list, list, dict | None]:
    """
    Retorna (software_list, commercial_licenses, os_license)
    - software_list        : lista de apps (para referencia)
    - commercial_licenses  : apps que en SnipeIT se registran como Licencias
    - os_license           : licencia del sistema operativo
    """
    if OS_TYPE == "windows":
        software    = _windows_software()
        os_lic      = _windows_os_license()
        commercial  = _extract_commercial_licenses(software)
    elif OS_TYPE == "linux":
        software    = _linux_software()
        os_lic      = _linux_os_license()
        commercial  = _extract_commercial_licenses(software)
    else:
        software, os_lic, commercial = [], None, []

    return software, commercial, os_lic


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
            Select-Object DisplayName, DisplayVersion, Publisher, InstallDate
    }
}
$results | Sort-Object DisplayName -Unique |
    ForEach-Object { "$($_.DisplayName)|$($_.DisplayVersion)|$($_.Publisher)|$($_.InstallDate)" }
"""
    software = []
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True, text=True, timeout=30
        )
        for line in result.stdout.strip().splitlines():
            parts = line.split("|")
            if parts and parts[0].strip():
                software.append({
                    "name":         parts[0].strip(),
                    "version":      parts[1].strip() if len(parts) > 1 else "",
                    "publisher":    parts[2].strip() if len(parts) > 2 else "",
                    "install_date": parts[3].strip() if len(parts) > 3 else "",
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

    # rpm (Fedora/RHEL/CentOS — el SO del proyecto)
    try:
        r = subprocess.run(
            ["rpm", "-qa", "--queryformat", "%{NAME}|%{VERSION}|%{VENDOR}|%{INSTALLTIME:date}\n"],
            capture_output=True, text=True, timeout=20
        )
        if r.returncode == 0:
            for line in r.stdout.strip().splitlines():
                parts = line.split("|")
                if parts[0].strip():
                    software.append({
                        "name":         parts[0].strip(),
                        "version":      parts[1].strip() if len(parts) > 1 else "",
                        "publisher":    parts[2].strip() if len(parts) > 2 else "",
                        "install_date": parts[3].strip() if len(parts) > 3 else "",
                    })
    except FileNotFoundError:
        pass

    # flatpak
    try:
        r = subprocess.run(
            ["flatpak", "list", "--app", "--columns=name,version,origin"],
            capture_output=True, text=True, timeout=15
        )
        if r.returncode == 0:
            for line in r.stdout.strip().splitlines():
                parts = line.split("\t")
                if parts[0].strip():
                    software.append({
                        "name":      parts[0].strip(),
                        "version":   parts[1].strip() if len(parts) > 1 else "",
                        "publisher": parts[2].strip() if len(parts) > 2 else "Flatpak",
                        "source":    "flatpak",
                    })
    except FileNotFoundError:
        pass

    # snap
    snap_out = _run("snap list 2>/dev/null")
    for line in snap_out.splitlines()[1:]:  # skip header
        parts = line.split()
        if parts:
            software.append({
                "name":      parts[0],
                "version":   parts[1] if len(parts) > 1 else "",
                "publisher": parts[4] if len(parts) > 4 else "",
                "source":    "snap",
            })

    return _filter_software(software)


# Apps que se registran como LICENCIAS en SnipeIT
_COMMERCIAL_KEYWORDS = [
    "microsoft office", "office 365", "microsoft 365",
    " word", " excel", " powerpoint", " outlook", " teams", " visio",
    " project", " onenote", " access",
    "adobe", "photoshop", "illustrator", "acrobat", "premiere",
    "lightroom", "indesign", "after effects", "creative cloud",
    "visual studio", "jetbrains", "pycharm", "intellij", "webstorm",
    "rider", "clion", "goland", "datagrip", "rubymine",
    "norton", "kaspersky", "avast", "eset", "malwarebytes",
    "bitdefender", "mcafee", "avira", "sophos",
    "autocad", "solidworks", "sketchup pro", "corel",
    "slack", "zoom", "webex", "anydesk", "teamviewer",
    "vmware workstation", "vmware fusion", "parallels",
    "github copilot", "copilot",
    "windows 10", "windows 11", "windows server",
    "red hat", "suse linux enterprise", "ubuntu pro",
]

# Apps que NO son licencias (sistema, drivers, runtime)
_IGNORE_PATTERNS = [
    r"vc_redist", r"visual c\+\+", r"windows sdk", r"\.net",
    r"driver", r"runtime", r"hotfix", r"update for",
    r"service pack", r"^kb\d+", r"redistributable",
    r"framework", r"directx", r"openal", r"openssl",
]


def _filter_software(software: list[dict]) -> list[dict]:
    filtered = []
    seen = set()
    for item in software:
        name = item.get("name", "").strip()
        if not name or name.lower() in seen:
            continue
        name_lower = name.lower()
        if any(re.search(p, name_lower) for p in _IGNORE_PATTERNS):
            continue
        seen.add(name_lower)
        filtered.append(item)
    return filtered


def _extract_commercial_licenses(software: list[dict]) -> list[dict]:
    """Filtra solo las apps que deben registrarse como licencias en SnipeIT."""
    licenses = []
    for item in software:
        name_lower = item["name"].lower()
        if any(kw in name_lower for kw in _COMMERCIAL_KEYWORDS):
            licenses.append(item)
    return licenses


def _windows_os_license() -> dict:
    name = _ps("(Get-CimInstance Win32_OperatingSystem).Caption")
    key  = _ps("(Get-WmiObject SoftwareLicensingProduct | Where-Object { $_.PartialProductKey -ne $null -and $_.ApplicationId -like '*Windows*' } | Select-Object -First 1).PartialProductKey")
    return {
        "name":      name or f"Windows {platform.release()}",
        "version":   platform.version(),
        "publisher": "Microsoft",
        "is_os":     True,
        "partial_key": key or "",
    }


def _linux_os_license() -> dict:
    os_name = ""
    os_ver  = ""
    try:
        with open("/etc/os-release") as f:
            for line in f:
                if line.startswith("PRETTY_NAME="):
                    os_name = line.split("=", 1)[1].strip().strip('"')
                elif line.startswith("VERSION_ID="):
                    os_ver  = line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass

    publisher_map = {
        "fedora": "Fedora Project", "ubuntu": "Canonical",
        "debian": "Debian Project", "centos": "Red Hat",
        "red hat": "Red Hat",      "arch": "Arch Linux",
        "opensuse": "SUSE",        "mint": "Linux Mint",
        "manjaro": "Manjaro",      "rocky": "Rocky Linux",
        "alma": "AlmaLinux",
    }
    publisher = "Open Source"
    for k, v in publisher_map.items():
        if k in (os_name or "").lower():
            publisher = v
            break

    return {
        "name":      os_name or "Linux",
        "version":   os_ver or platform.release(),
        "publisher": publisher,
        "is_os":     True,
        "partial_key": "",
    }


# ══════════════════════════════════════════════════════════════
# 7. CONSUMIBLES (batería, tóner)
# ══════════════════════════════════════════════════════════════

def collect_consumables() -> list[dict]:
    consumables = []
    if OS_TYPE == "linux":
        consumables += _linux_battery()
    elif OS_TYPE == "windows":
        consumables += _windows_battery()
    # Las impresoras con tóner/tinta se detectan en collect_printers()
    # y se marcan como consumibles en el injector de Hermes
    return consumables


def _linux_battery() -> list[dict]:
    batteries = []
    # /sys/class/power_supply/BAT0, BAT1…
    bats = _run_lines("ls /sys/class/power_supply/ 2>/dev/null | grep -i bat")
    for bat in bats:
        base = f"/sys/class/power_supply/{bat}"
        cap  = _run(f"cat {base}/capacity 2>/dev/null")
        stat = _run(f"cat {base}/status 2>/dev/null")
        mfr  = _run(f"cat {base}/manufacturer 2>/dev/null")
        tech = _run(f"cat {base}/technology 2>/dev/null")
        full = _run(f"cat {base}/energy_full 2>/dev/null")
        design = _run(f"cat {base}/energy_full_design 2>/dev/null")

        health = ""
        if full and design and _safe_int(design) > 0:
            health = f"{round(_safe_int(full) / _safe_int(design) * 100)}%"

        batteries.append({
            "type":         "consumable",
            "category":     "battery",
            "name":         f"Batería {bat}",
            "manufacturer": mfr,
            "technology":   tech,
            "charge_pct":   cap + "%" if cap else "?",
            "status":       stat,
            "health":       health,
        })
    return batteries


def _windows_battery() -> list[dict]:
    batteries = []
    ps_cmd = r"""
Get-CimInstance Win32_Battery |
ForEach-Object { "$($_.Name)|$($_.EstimatedChargeRemaining)|$($_.BatteryStatus)|$($_.DeviceID)" }
"""
    for line in _ps_lines(ps_cmd):
        parts = line.split("|")
        if not parts[0].strip():
            continue
        batteries.append({
            "type":       "consumable",
            "category":   "battery",
            "name":       parts[0].strip() or "Batería",
            "charge_pct": parts[1].strip() + "%" if len(parts) > 1 else "?",
            "status":     parts[2].strip() if len(parts) > 2 else "",
        })
    return batteries


# ══════════════════════════════════════════════════════════════
# 8. RED COMPLETA
# ══════════════════════════════════════════════════════════════

def collect_network_info() -> dict:
    """Info de red extendida: todas las IPs, gateway, DNS."""
    info = {
        "primary_ip":  _get_local_ip(),
        "hostname":    socket.gethostname(),
        "mac":         _get_mac(),
        "interfaces":  [],
        "gateway":     "",
        "dns_servers": [],
    }

    if OS_TYPE == "linux":
        # Interfaces con IPs
        ip_addr = _run("ip -j addr show 2>/dev/null")
        if ip_addr:
            try:
                ifaces = json.loads(ip_addr)
                for iface in ifaces:
                    ifname = iface.get("ifname", "")
                    if ifname == "lo":
                        continue
                    addrs = [
                        a["local"] for a in iface.get("addr_info", [])
                        if a.get("family") in ("inet", "inet6")
                    ]
                    if addrs:
                        info["interfaces"].append({
                            "name": ifname,
                            "ips":  addrs,
                            "mac":  iface.get("address", ""),
                        })
            except Exception:
                pass

        # Gateway
        gw = _run("ip route | grep default | awk '{print $3}' | head -1")
        info["gateway"] = gw

        # DNS
        dns_raw = _run("cat /etc/resolv.conf 2>/dev/null | grep nameserver | awk '{print $2}'")
        info["dns_servers"] = [d for d in dns_raw.splitlines() if d]

    elif OS_TYPE == "windows":
        ps_iface = r"""
Get-NetIPAddress | Where-Object { $_.AddressFamily -eq 'IPv4' -and $_.IPAddress -ne '127.0.0.1' } |
ForEach-Object { "$($_.InterfaceAlias)|$($_.IPAddress)" }
"""
        for line in _ps_lines(ps_iface):
            parts = line.split("|")
            if len(parts) >= 2:
                info["interfaces"].append({"name": parts[0], "ips": [parts[1]]})

        gw = _ps("(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Select -First 1).NextHop")
        info["gateway"] = gw

        dns_raw = _ps("(Get-DnsClientServerAddress -AddressFamily IPv4).ServerAddresses -join ','")
        info["dns_servers"] = [d.strip() for d in dns_raw.split(",") if d.strip()]

    return info


# ══════════════════════════════════════════════════════════════
# 9. ENVÍO A HERMES
# ══════════════════════════════════════════════════════════════

def report_to_hermes(hermes_url: str, payload: dict) -> bool:
    url = f"{hermes_url.rstrip('/')}/api/agent/register"
    hostname = payload.get("hostname", "?")

    try:
        r = requests.post(
            url,
            headers={
                "X-Agent-Token": AGENT_TOKEN,
                "Content-Type":  "application/json",
            },
            json=payload,
            timeout=20,
        )
        if r.status_code == 200:
            print(f"\n  ✅ Registrado correctamente en Hermes")
            return True
        elif r.status_code == 401:
            print("\n  ❌ Token inválido — verifica AGENT_TOKEN en hermes.env")
            return False
        else:
            print(f"\n  ❌ Error {r.status_code}: {r.text[:300]}")
            return False

    except requests.exceptions.ConnectionError:
        print(f"\n  ❌ No se pudo conectar a {hermes_url}")
        print("     Verifica que Hermes esté corriendo y la IP sea correcta.")
        return False
    except Exception as e:
        print(f"\n  ❌ Error inesperado: {e}")
        return False


# ══════════════════════════════════════════════════════════════
# 10. CONEXIÓN INTERACTIVA
# ══════════════════════════════════════════════════════════════

def ask_connection() -> str:
    print("=" * 52)
    print("  Hermes Agent  v2.0 — Escáner Completo")
    print("=" * 52)
    print(f"  Hostname : {socket.gethostname()}")
    print(f"  IP local : {_get_local_ip()}")
    print(f"  OS       : {platform.system()} {platform.release()}")
    print("=" * 52)
    print()

    ip = input("  IP de Hermes (ej: 10.42.0.1): ").strip()
    if not ip:
        print("  IP requerida. Saliendo.")
        sys.exit(1)

    puerto = input("  Puerto [8085]: ").strip() or "8085"

    if not ip.startswith("http://") and not ip.startswith("https://"):
        base = f"http://{ip}:{puerto}"
    else:
        base = f"{ip}:{puerto}"

    print(f"\n  Conectando a: {base}\n")
    return base


# ══════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════

def _print_section(title: str):
    print(f"\n  {'─' * 46}")
    print(f"  {title}")
    print(f"  {'─' * 46}")


def main():
    hermes_url = ask_connection()

    _print_section("Recolectando specs base...")
    specs = collect_specs()
    print(f"  Hostname  : {specs['hostname']}")
    print(f"  OS        : {specs['os']}")
    print(f"  CPU       : {specs['cpu']} ({specs['cpu_cores']} cores)")
    print(f"  RAM       : {specs['ram_gb']} GB")
    print(f"  Disco     : {specs['disk']}")
    print(f"  Modelo    : {specs['model']}")
    print(f"  S/N       : {specs['serial'] or 'N/A'}")
    print(f"  BIOS      : {specs.get('bios_version','N/A')}")

    _print_section("Escaneando componentes internos...")
    components = collect_components()
    rams    = [c for c in components if c["type"] == "ram_module"]
    disks   = [c for c in components if c["type"] == "storage"]
    gpus    = [c for c in components if c["type"] == "gpu"]
    nics    = [c for c in components if c["type"] == "nic"]
    print(f"  RAM slots : {len(rams)}  → " + ", ".join(c["name"] for c in rams) if rams else "  RAM slots : 0")
    print(f"  Discos    : {len(disks)} → " + ", ".join(c["name"] for c in disks) if disks else "  Discos    : 0")
    print(f"  GPU       : {len(gpus)}  → " + ", ".join(c["name"] for c in gpus) if gpus else "  GPU       : 0")
    print(f"  NICs      : {len(nics)}  → " + ", ".join(c["name"] for c in nics) if nics else "  NICs      : 0")

    _print_section("Detectando periféricos USB...")
    peripherals = collect_peripherals()
    by_cat: dict[str, list] = {}
    for p in peripherals:
        by_cat.setdefault(p["category"], []).append(p["name"])
    for cat, names in by_cat.items():
        print(f"  {cat:<12}: {', '.join(names[:3])}" + (f" (+{len(names)-3})" if len(names) > 3 else ""))
    if not peripherals:
        print("  (ninguno detectado)")

    _print_section("Detectando monitores...")
    monitors = collect_monitors()
    for m in monitors:
        print(f"  {m['name']} {m.get('resolution','')}")
    if not monitors:
        print("  (ninguno detectado / sin DISPLAY)")

    _print_section("Detectando impresoras...")
    printers = collect_printers()
    for p in printers:
        print(f"  {p['name']}")
    if not printers:
        print("  (ninguna)")

    _print_section("Detectando software y licencias...")
    software, commercial_licenses, os_license = collect_software_and_licenses()
    print(f"  Software total     : {len(software)} apps")
    print(f"  Licencias comerciales : {len(commercial_licenses)}")
    if commercial_licenses:
        for lic in commercial_licenses[:5]:
            print(f"    • {lic['name']} {lic.get('version','')}")
        if len(commercial_licenses) > 5:
            print(f"    ... y {len(commercial_licenses)-5} más")
    if os_license:
        print(f"  OS License         : {os_license['name']}")

    _print_section("Detectando consumibles...")
    consumables = collect_consumables()
    for c in consumables:
        print(f"  {c['name']} — {c.get('charge_pct','?')} {c.get('status','')}")
    if not consumables:
        print("  (ninguno — equipo de escritorio sin batería)")

    _print_section("Información de red extendida...")
    net_info = collect_network_info()
    print(f"  Gateway    : {net_info['gateway'] or 'N/A'}")
    print(f"  DNS        : {', '.join(net_info['dns_servers']) or 'N/A'}")
    for iface in net_info["interfaces"][:3]:
        print(f"  {iface['name']:<10}: {', '.join(iface.get('ips',[]))}")

    # ── Construir payload completo ────────────────────────────
    payload = {
        **specs,
        # Componentes internos
        "components":   components,
        # Periféricos
        "peripherals":  peripherals,
        "monitors":     monitors,
        "printers":     printers,
        # Software
        "software":     software,
        "os_license":   os_license,
        # Licencias comerciales para SnipeIT /licenses
        "licenses":     commercial_licenses,
        # Consumibles
        "consumables":  consumables,
        # Red
        "network":      net_info,
    }

    # ── Resumen final ─────────────────────────────────────────
    print()
    print("  ╔══════════════════════════════════════════════════╗")
    print("  ║            RESUMEN DE ESCANEO                   ║")
    print("  ╠══════════════════════════════════════════════════╣")
    print(f"  ║  Specs base      : ✅                           ║")
    print(f"  ║  Componentes     : {len(components):<4} (RAM/Disco/GPU/NIC)  ║")
    print(f"  ║  Periféricos     : {len(peripherals):<4} (USB)               ║")
    print(f"  ║  Monitores       : {len(monitors):<4}                        ║")
    print(f"  ║  Impresoras      : {len(printers):<4}                        ║")
    print(f"  ║  Software        : {len(software):<4} apps                  ║")
    print(f"  ║  Licencias       : {len(commercial_licenses):<4} comerciales          ║")
    print(f"  ║  Consumibles     : {len(consumables):<4} (batería, etc.)      ║")
    print("  ╚══════════════════════════════════════════════════╝")
    print()

    confirmar = input("  ¿Enviar a Hermes? [S/n]: ").strip().lower()
    if confirmar in ("", "s", "si", "y", "yes"):
        report_to_hermes(hermes_url, payload)
    else:
        print("  Cancelado.")
        # Guardar localmente para debug
        out_file = f"hermes_scan_{specs['hostname']}.json"
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False, default=str)
        print(f"  📄 Payload guardado localmente: {out_file}")

    print()
    input("  Presiona Enter para salir...")


if __name__ == "__main__":
    main()