"""Read-only OS collectors. Missing tools and restricted fields are nonfatal."""

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

import psutil

from .model import Report, size


class Probe:
    def __init__(self, report):
        self.report = report

    def run(self, args, timeout=30):
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            return result.stdout.strip().lstrip("\ufeff")
        except (OSError, subprocess.SubprocessError) as error:
            self.report.warnings.append(f"{Path(args[0]).name}: {type(error).__name__}")
            return ""

    def json(self, args, timeout=30):
        output = self.run(args, timeout)
        if not output:
            return {}
        try:
            return json.loads(output)
        except ValueError:
            self.report.warnings.append(f"{Path(args[0]).name}: invalid JSON response")
            return {}


def read(path):
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


def records(value):
    if isinstance(value, dict):
        return [value]
    return value if isinstance(value, list) else []


def collect():
    system = platform.system()
    report = Report(system)
    report.add(
        "Overview",
        "Operating system",
        System=platform.system(),
        Release=platform.release(),
        Version=platform.version(),
        Architecture=platform.machine(),
    )
    # Independent sections survive permission errors or unsupported OS queries.
    for collector in (
        collect_common,
        {"Windows": collect_windows, "Linux": collect_linux, "Darwin": collect_macos}.get(system),
    ):
        if collector is None:
            report.warnings.append(f"No detailed collector available for {system}.")
            continue
        try:
            collector(report)
        except Exception as error:
            report.warnings.append(f"{collector.__name__}: {type(error).__name__}: {error}")
    return report


def collect_common(report):
    report.add(
        "CPU",
        platform.processor() or "Processor",
        Architecture=platform.machine(),
        Physical_cores=psutil.cpu_count(logical=False),
        Logical_processors=psutil.cpu_count(logical=True),
    )
    memory = psutil.virtual_memory()
    report.add(
        "Memory",
        "System memory",
        Total=size(memory.total),
        Available_at_scan=size(memory.available),
        Used_at_scan=size(memory.used),
    )
    for partition in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(partition.mountpoint)
            report.add(
                "Storage",
                partition.mountpoint,
                Device=partition.device,
                Filesystem=partition.fstype,
                Capacity=size(usage.total),
                Used=size(usage.used),
                Free=size(usage.free),
                Type="Mounted volume",
            )
        except (OSError, psutil.Error):
            continue
    stats = psutil.net_if_stats()
    for name in psutil.net_if_addrs():
        stat = stats.get(name)
        report.add(
            "Network",
            name,
            Status="Up" if stat and stat.isup else "Down",
            Link_speed=f"{stat.speed} Mbps" if stat and stat.speed > 0 else None,
            MTU=stat.mtu if stat else None,
        )


WINDOWS_QUERIES = {
    "cpu": (
        "Win32_Processor",
        "Name,Manufacturer,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed,SocketDesignation,L2CacheSize,L3CacheSize",
    ),
    "board": ("Win32_BaseBoard", "Manufacturer,Product,Version"),
    "bios": ("Win32_BIOS", "Manufacturer,SMBIOSBIOSVersion,ReleaseDate"),
    "memory": (
        "Win32_PhysicalMemory",
        "Manufacturer,PartNumber,Capacity,Speed,ConfiguredClockSpeed,DeviceLocator,SMBIOSMemoryType",
    ),
    "gpu": (
        "Win32_VideoController",
        "Name,AdapterCompatibility,VideoProcessor,DriverVersion,CurrentHorizontalResolution,CurrentVerticalResolution",
    ),
    "disk": ("Win32_DiskDrive", "Model,Size,InterfaceType,MediaType,FirmwareRevision,Partitions"),
}


def collect_windows(report):
    # One process, with a separate try/catch per class so one failed CIM provider
    # cannot suppress all other categories. Avoid truncated 32-bit GPU VRAM fields.
    script = "$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; $r=@{}; "
    for key, (class_name, properties) in WINDOWS_QUERIES.items():
        script += (
            f"try {{ $r['{key}']=@(Get-CimInstance {class_name} -ErrorAction Stop | "
            f"Select-Object {properties}) }} catch {{ $r['{key}']=@(); "
            f"$r['{key}_error']=$_.Exception.Message }}; "
        )
    script += "$r | ConvertTo-Json -Depth 6 -Compress"
    shell = shutil.which("powershell.exe") or shutil.which("pwsh.exe") or "powershell.exe"
    data = Probe(report).json([shell, "-NoProfile", "-NonInteractive", "-Command", script], 90)
    for key in WINDOWS_QUERIES:
        if data.get(f"{key}_error"):
            report.warnings.append(f"CIM {key}: {data[f'{key}_error']}")
    for item in records(data.get("cpu")):
        report.add(
            "CPU",
            item.get("Name"),
            Manufacturer=item.get("Manufacturer"),
            Physical_cores=item.get("NumberOfCores"),
            Logical_processors=item.get("NumberOfLogicalProcessors"),
            Maximum_clock=f"{item['MaxClockSpeed']} MHz" if item.get("MaxClockSpeed") else None,
            Socket=item.get("SocketDesignation"),
            L2_cache=size(item["L2CacheSize"] * 1024) if item.get("L2CacheSize") else None,
            L3_cache=size(item["L3CacheSize"] * 1024) if item.get("L3CacheSize") else None,
        )
    for item in records(data.get("board")):
        report.add(
            "Motherboard",
            item.get("Product"),
            Manufacturer=item.get("Manufacturer"),
            Version=item.get("Version"),
        )
    for item in records(data.get("bios")):
        report.add(
            "Motherboard",
            "BIOS / UEFI",
            Manufacturer=item.get("Manufacturer"),
            Firmware=item.get("SMBIOSBIOSVersion"),
            Release_date=item.get("ReleaseDate"),
        )
    types = {26: "DDR4", 34: "DDR5", 24: "DDR3", 30: "LPDDR4", 35: "LPDDR5"}
    for item in records(data.get("memory")):
        report.add(
            "Memory",
            item.get("DeviceLocator") or "Memory module",
            Manufacturer=item.get("Manufacturer"),
            Part_number=item.get("PartNumber"),
            Capacity=size(item.get("Capacity")),
            Rated_speed=f"{item['Speed']} MT/s" if item.get("Speed") else None,
            Configured_speed=f"{item['ConfiguredClockSpeed']} MT/s"
            if item.get("ConfiguredClockSpeed")
            else None,
            Type=types.get(item.get("SMBIOSMemoryType")),
        )
    for item in records(data.get("gpu")):
        width, height = (
            item.get("CurrentHorizontalResolution"),
            item.get("CurrentVerticalResolution"),
        )
        report.add(
            "Graphics",
            item.get("Name"),
            Manufacturer=item.get("AdapterCompatibility"),
            Processor=item.get("VideoProcessor"),
            Driver=item.get("DriverVersion"),
            Active_resolution=f"{width} × {height}" if width and height else None,
        )
    for item in records(data.get("disk")):
        report.add(
            "Storage",
            item.get("Model"),
            Capacity=size(item.get("Size")),
            Interface=item.get("InterfaceType"),
            Media=item.get("MediaType"),
            Firmware=item.get("FirmwareRevision"),
            Partitions=item.get("Partitions"),
            Type="Physical disk",
        )


def collect_linux(report):
    probe = Probe(report)
    cpu = {}
    for line in read("/proc/cpuinfo").split("\n\n")[0].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            cpu[key.strip()] = value.strip()
    report.add(
        "CPU",
        cpu.get("model name") or cpu.get("Processor") or platform.machine(),
        Vendor=cpu.get("vendor_id"),
        Family=cpu.get("cpu family"),
        Model=cpu.get("model"),
        Cache=cpu.get("cache size"),
        Features=cpu.get("flags") or cpu.get("Features"),
    )
    dmi = Path("/sys/class/dmi/id")
    report.add(
        "Motherboard",
        read(dmi / "board_name") or "System board",
        Manufacturer=read(dmi / "board_vendor"),
        Version=read(dmi / "board_version"),
        System_model=read(dmi / "product_name"),
        Device_tree_model=read("/sys/firmware/devicetree/base/model").strip("\x00"),
    )
    report.add(
        "Motherboard",
        "BIOS / UEFI",
        Vendor=read(dmi / "bios_vendor"),
        Version=read(dmi / "bios_version"),
        Release_date=read(dmi / "bios_date"),
    )
    if shutil.which("lsblk"):
        data = probe.json(
            [
                "lsblk",
                "--json",
                "--bytes",
                "--nodeps",
                "--output",
                "NAME,MODEL,SIZE,TRAN,ROTA,TYPE,REV",
            ]
        )
        for item in data.get("blockdevices", []):
            if item.get("type") != "disk":
                continue
            report.add(
                "Storage",
                item.get("model") or item.get("name"),
                Device=f"/dev/{item['name']}",
                Capacity=size(item.get("size")),
                Transport=item.get("tran"),
                Firmware=item.get("rev"),
                Rotational=item.get("rota"),
                Type="Physical disk",
            )
    if shutil.which("lspci"):
        for line in probe.run(["lspci", "-mm"]).splitlines():
            import shlex

            parts = shlex.split(line)
            if len(parts) >= 4 and any(kind in parts[1] for kind in ("VGA", "3D", "Display")):
                report.add(
                    "Graphics", parts[3], Vendor=parts[2], PCI_address=parts[0], Class=parts[1]
                )
    else:
        report.warnings.append("Install pciutils (lspci) to identify graphics devices on Linux.")
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        device = card / "device"
        if "-" in card.name or not device.exists():
            continue
        driver = device / "driver"
        report.add(
            "Graphics",
            card.name,
            PCI_vendor=read(device / "vendor"),
            PCI_device=read(device / "device"),
            Driver=driver.resolve().name if driver.exists() else None,
            Dedicated_memory=size(read(device / "mem_info_vram_total") or None),
        )
    report.warnings.append(
        "Per-module RAM details are unavailable without privileged SMBIOS access on Linux."
    )


def walk_items(items):
    for item in records(items):
        yield item
        yield from walk_items(item.get("_items", []))


def collect_macos(report):
    probe = Probe(report)
    data = probe.json(
        [
            "/usr/sbin/system_profiler",
            "SPHardwareDataType",
            "SPMemoryDataType",
            "SPDisplaysDataType",
            "SPStorageDataType",
            "SPNVMeDataType",
            "SPSerialATADataType",
            "-json",
            "-detailLevel",
            "basic",
        ],
        90,
    )
    for item in records(data.get("SPHardwareDataType")):
        report.add(
            "CPU",
            item.get("chip_type") or item.get("cpu_type") or "Processor",
            Processor_speed=item.get("current_processor_speed"),
            Cores=item.get("number_processors"),
            Processor_count=item.get("packages"),
        )
        report.add(
            "Motherboard",
            item.get("machine_name") or "Mac logic board",
            Model_identifier=item.get("machine_model"),
            Firmware=item.get("boot_rom_version"),
            SMC=item.get("smc_version_system"),
        )
    for item in walk_items(data.get("SPMemoryDataType")):
        if item.get("dimm_size"):
            report.add(
                "Memory",
                item.get("_name") or "Memory module",
                Capacity=item.get("dimm_size"),
                Type=item.get("dimm_type"),
                Speed=item.get("dimm_speed"),
                Manufacturer=item.get("dimm_manufacturer"),
                Status=item.get("dimm_status"),
            )
        elif item.get("SPMemoryDataType"):
            report.add("Memory", "Unified memory", Capacity=item.get("SPMemoryDataType"))
    for item in records(data.get("SPDisplaysDataType")):
        report.add(
            "Graphics",
            item.get("sppci_model") or item.get("_name"),
            Vendor=item.get("spdisplays_vendor"),
            Bus=item.get("spdisplays_bus"),
            Memory=item.get("spdisplays_vram") or item.get("spdisplays_vram_shared"),
            GPU_cores=item.get("sppci_cores"),
            Metal=item.get("spdisplays_metal"),
        )
    for kind in ("SPStorageDataType", "SPNVMeDataType", "SPSerialATADataType"):
        for item in walk_items(data.get(kind)):
            if not any(key in item for key in ("size_in_bytes", "capacity", "device_model")):
                continue
            physical = item.get("physical_drive", {})
            report.add(
                "Storage",
                item.get("device_model") or item.get("_name"),
                Capacity=size(item["size_in_bytes"])
                if "size_in_bytes" in item
                else item.get("capacity"),
                Medium=physical.get("medium_type") or item.get("medium_type"),
                Protocol=physical.get("protocol") or item.get("spsata_protocol"),
                Firmware=item.get("device_revision"),
                Source=kind,
            )
