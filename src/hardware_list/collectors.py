"""Read-only OS collectors. Missing tools and restricted fields are nonfatal."""

import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

import psutil

from .model import Report, display, size
from .slots import build_slot_map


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
    build_slot_map(report)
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
                Used_percent=f"{usage.percent:g}%",
                Mount_options=partition.opts,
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
            Duplex=stat.duplex.name.replace("NIC_DUPLEX_", "") if stat else None,
        )


WINDOWS_QUERIES = {
    "cpu": (
        "Win32_Processor",
        "Name,Manufacturer,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed,SocketDesignation,L2CacheSize,L3CacheSize",
    ),
    "board": (
        "Win32_BaseBoard",
        "Manufacturer,Product,Version,Model,Description,Status,SerialNumber,SKU,PartNumber,HostingBoard,HotSwappable,Removable,Replaceable,RequiresDaughterBoard,SlotLayout,SpecialRequirements,Weight,Width,Height,Depth",
    ),
    "bios": (
        "Win32_BIOS",
        "Manufacturer,SMBIOSBIOSVersion,ReleaseDate,Version,BIOSVersion,PrimaryBIOS,SMBIOSMajorVersion,SMBIOSMinorVersion,SystemBiosMajorVersion,SystemBiosMinorVersion,EmbeddedControllerMajorVersion,EmbeddedControllerMinorVersion,Status,Characteristics,BiosCharacteristics",
    ),
    "system": (
        "Win32_ComputerSystem",
        "Manufacturer,Model,SystemFamily,SystemSKUNumber,SystemType,PCSystemType,HypervisorPresent,NumberOfProcessors,TotalPhysicalMemory,BootupState,PowerSupplyState,ThermalState",
    ),
    "case": (
        "Win32_SystemEnclosure",
        "Manufacturer,Model,Version,ChassisTypes,SerialNumber,Status,SecurityStatus,LockPresent,SMBIOSAssetTag,PowerSupplyState,ThermalState",
    ),
    "slot": (
        "Win32_SystemSlot",
        "SlotDesignation,CurrentUsage,MaxDataWidth,ConnectorType,PoweredOn,SpecialPurpose,SupportsHotPlug,Status,Length,HeightAllowed",
    ),
    "port": (
        "Win32_PortConnector",
        "InternalReferenceDesignator,ExternalReferenceDesignator,ConnectorType,PortType,Status",
    ),
    "array": (
        "Win32_PhysicalMemoryArray",
        "MemoryDevices,MaxCapacityEx,MaxCapacity,MemoryErrorCorrection,Location,Use",
    ),
    "adapter": (
        "Win32_NetworkAdapter -Filter 'PhysicalAdapter=True'",
        "Name,NetConnectionID,Manufacturer,AdapterType,ServiceName,Speed,NetEnabled,Status,PowerManagementSupported",
    ),
    "controller": ("Win32_SCSIController", "Name,Manufacturer,DriverName,Status,ProtocolSupported"),
    "usb": ("Win32_USBController", "Name,Manufacturer,Status,ProtocolSupported"),
    "bridge": (
        "Win32_PnPEntity -Filter \"DeviceID LIKE 'PCI%' AND Present=True\"",
        "Name,Manufacturer,Service,Status,HardwareID,DeviceID,PNPClass",
    ),
    "memory": (
        "Win32_PhysicalMemory",
        "Manufacturer,PartNumber,Capacity,Speed,ConfiguredClockSpeed,DeviceLocator,SMBIOSMemoryType",
    ),
    "gpu": (
        "Win32_VideoController",
        "Name,AdapterCompatibility,VideoProcessor,DriverVersion,CurrentHorizontalResolution,CurrentVerticalResolution",
    ),
    "disk": (
        "Win32_DiskDrive",
        "Index,Model,Size,InterfaceType,MediaType,FirmwareRevision,Partitions,SerialNumber,Manufacturer,Status,BytesPerSector,TotalSectors,TotalTracks,TotalCylinders,TracksPerCylinder,SectorsPerTrack,Capabilities,CapabilityDescriptions,SCSIBus,SCSIPort,SCSITargetId,SCSILogicalUnit",
    ),
}

WINDOWS_STORAGE = {
    "physical": (
        "Get-PhysicalDisk",
        "DeviceId,FriendlyName,Manufacturer,Model,SerialNumber,FirmwareVersion,Size,AllocatedSize,BusType,MediaType,HealthStatus,OperationalStatus,Usage,SpindleSpeed,LogicalSectorSize,PhysicalSectorSize,PhysicalLocation,CanPool,CannotPoolReason,IsPowerProtected,IsWriteCacheEnabled",
    ),
    "layout": (
        "Get-Disk",
        "Number,FriendlyName,BusType,PartitionStyle,NumberOfPartitions,Size,AllocatedSize,LargestFreeExtent,IsBoot,IsSystem,IsOffline,IsReadOnly,LogicalSectorSize,PhysicalSectorSize,HealthStatus,OperationalStatus",
    ),
    "partition": (
        "Get-Partition",
        "DiskNumber,PartitionNumber,DriveLetter,Type,Size,Offset,IsActive,IsBoot,IsSystem,IsHidden,IsReadOnly,IsOffline,NoDefaultDriveLetter,GptType,MbrType",
    ),
    "volume": (
        "Get-Volume",
        "DriveLetter,FileSystemLabel,FileSystemType,DriveType,HealthStatus,OperationalStatus,Size,SizeRemaining,AllocationUnitSize,DedupMode",
    ),
    "counters": (
        "Get-PhysicalDisk | Get-StorageReliabilityCounter",
        "DeviceId,Temperature,TemperatureMax,Wear,PowerOnHours,ReadErrorsTotal,ReadErrorsCorrected,ReadErrorsUncorrected,WriteErrorsTotal,WriteErrorsCorrected,WriteErrorsUncorrected,ReadLatencyMax,WriteLatencyMax,FlushLatencyMax,StartStopCycleCount,LoadUnloadCycleCount",
    ),
}

EXTRA_FIELDS = {
    "cpu": "CurrentClockSpeed,ExtClock,AddressWidth,DataWidth,NumberOfEnabledCore,Revision,Stepping,Family,VirtualizationFirmwareEnabled,VMMonitorModeExtensions,SecondLevelAddressTranslationExtensions,ThreadCount,Status,Description",
    "memory": "SerialNumber,BankLabel,FormFactor,DataWidth,TotalWidth,ConfiguredVoltage,MinVoltage,MaxVoltage,InterleavePosition,TypeDetail,Attributes,PositionInRow",
    "gpu": "DriverDate,VideoModeDescription,CurrentRefreshRate,MinRefreshRate,MaxRefreshRate,CurrentBitsPerPixel,VideoArchitecture,VideoMemoryType,Status,InfFilename,InfSection,InstalledDisplayDrivers",
}


def details(item, omit=()):
    fields = {}
    priority = (
        "FriendlyName",
        "Model",
        "Manufacturer",
        "MediaType",
        "BusType",
        "Size",
        "HealthStatus",
        "OperationalStatus",
        "FirmwareVersion",
        "SerialNumber",
    )
    for key in sorted(
        item, key=lambda k: (priority.index(k) if k in priority else len(priority), k)
    ):
        value = item[key]
        if key in omit or value in (None, "", [], "\x00"):
            continue
        title = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key).replace("_", " ")
        if key in (
            "Size",
            "AllocatedSize",
            "LargestFreeExtent",
            "SizeRemaining",
            "TotalPhysicalMemory",
            "Offset",
        ):
            value = f"{size(value)} ({int(value):,} bytes)"
        elif key in ("MaxCapacityEx", "MaxCapacity"):
            if not value or (key == "MaxCapacity" and item.get("MaxCapacityEx")):
                continue
            title = "Maximum memory"
            value = size(int(value) * 1024)
        elif key == "CurrentUsage":
            value = {3: "Available", 4: "In use", 5: "Unavailable"}.get(value, "Unknown")
        elif key == "FormFactor":
            value = {8: "DIMM", 12: "SO-DIMM"}.get(value, value)
        elif key == "Speed":
            value = f"{int(value) / 1e6:g} Mbps"
        elif key == "SpindleSpeed":
            value = f"{value} RPM" if value not in (0, 4294967295) else "Not reported"
        elif key == "DriveLetter":
            value = f"{value}:"
        elif isinstance(value, bool):
            value = "Yes" if value else "No"
        else:
            for suffix, unit in (
                ("Voltage", "mV"),
                ("Width", "bits"),
                ("ClockSpeed", "MHz"),
                ("ExtClock", "MHz"),
                ("SectorSize", "bytes"),
                ("AllocationUnitSize", "bytes"),
                ("RefreshRate", "Hz"),
                ("LatencyMax", "ms"),
                ("Temperature", "°C"),
                ("TemperatureMax", "°C"),
                ("Wear", "%"),
            ):
                if key.endswith(suffix) and key not in ("MaxDataWidth", "Width"):
                    value = f"{value} {unit}"
                    break
        fields[title] = display(value)
    return fields


PCIE_RATES = {1: 2.5, 2: 5, 3: 8, 4: 16, 5: 32, 6: 64, 7: 128}


def link_text(speed, width):
    if speed not in PCIE_RATES:
        return "Not reported"
    lanes = f" ×{width}" if width and 0 < int(width) <= 32 else ""
    return f"PCIe {speed}.0{lanes} · {PCIE_RATES[speed]:g} GT/s per lane"


def pci_devices(report, data):
    links = {}
    for prop in records(data.get("links")):
        links.setdefault(prop["InstanceId"].upper(), {})[prop["KeyName"].split("_")[-1]] = prop[
            "Data"
        ]
    for item in records(data.get("bridge")):
        link = links.get(item.get("DeviceID", "").upper(), {})
        current = link_text(link.get("CurrentLinkSpeed"), link.get("CurrentLinkWidth"))
        maximum = link_text(link.get("MaxLinkSpeed"), link.get("MaxLinkWidth"))
        title = current.split(" · ")[0] if current.startswith("PCIe") else "PCI"
        report.add(
            "Motherboard",
            f"{title} · {item.get('Name') or 'PCI device'}",
            Current_link=current,
            Maximum_link=maximum,
            Location=link.get("LocationInfo"),
            PCI_path=next(
                (p for p in (link.get("LocationPaths") or []) if p.startswith("PCIROOT")), None
            ),
            **details(item, ("DeviceID",)),
        )


def windows_devices(report, data):
    pci_devices(report, data)
    for key, category, heading, field in (
        ("system", "Motherboard", "System", "Model"),
        ("case", "Motherboard", "Chassis", "Manufacturer"),
        ("usb", "Motherboard", "USB controller", "Name"),
        ("slot", "Motherboard", "Slot", "SlotDesignation"),
        ("port", "Motherboard", "Port", "ExternalReferenceDesignator"),
        ("array", "Memory", "Memory array", None),
        ("adapter", "Network", "Adapter", "Name"),
        ("controller", "Storage", "Controller", "Name"),
    ):
        for i, item in enumerate(records(data.get(key)), 1):
            report.add(category, f"{heading} · {item.get(field) or i}", **details(item))
    for key, heading, identity in (
        ("physical", "Physical drive", "DeviceId"),
        ("layout", "Disk", "Number"),
        ("partition", "Partition", "PartitionNumber"),
        ("volume", "Volume", "DriveLetter"),
        ("counters", "Drive counters", "DeviceId"),
    ):
        for item in records(data.get(key)):
            number = item.get(identity)
            title = f"{heading} {number if number not in (None, chr(0)) else ''}".strip()
            if key == "partition":
                title = f"Disk {item.get('DiskNumber')} · {title}"
                if item.get("DriveLetter") not in (None, "", "\x00"):
                    title += f" · {item['DriveLetter']}:"
            desc = item.get("FriendlyName") or item.get("FileSystemLabel") or item.get("Type")
            report.add("Storage", title + (f" · {desc}" if desc else ""), **details(item))
    if data.get("counters_error"):
        report.add(
            "Storage",
            "Drive reliability counters",
            Status="Some counters are unavailable. Access depends on permissions and drive support.",
            Reason=data["counters_error"],
        )


def group_windows(report, data):
    """Keep the original records as fallbacks when Windows cannot relate devices."""
    for category in ("CPU", "Network"):
        devices = report.categories[category]
        if category == "CPU" and len(devices) == 2 and "Architecture" in devices[0].fields:
            common = devices.pop(0)
            devices[0].fields.update(common.fields)
        if category == "Network":
            for adapter in devices.copy():
                connection = adapter.fields.get("Net Connection ID")
                match = next((d for d in devices if d.name == connection), None)
                if match and match is not adapter:
                    match.fields.update({"Adapter " + k: v for k, v in adapter.fields.items()})
                    devices.remove(adapter)
    devices = report.categories["Storage"]

    def merge(target, source, prefix=""):
        if source is None or source is target or source not in devices:
            return
        for key, value in source.fields.items():
            if target.fields.get(key) != value or prefix:
                target.fields[
                    prefix + key if prefix or key not in target.fields else "Reported " + key
                ] = value
        devices.remove(source)

    def find(prefix, key, value):
        return next(
            (d for d in devices if d.name.startswith(prefix) and d.fields.get(key) == value), None
        )

    for drive in devices.copy():
        if drive.name.startswith("Physical drive "):
            number = drive.fields.get("Device Id")
            merge(drive, find("Drive counters ", "Device Id", number), "Reliability · ")
            if data.get("counters_error") and "Reliability · Device Id" not in drive.fields:
                drive.fields["Reliability counters"] = data["counters_error"]
    for layout in devices.copy():
        if "Number" not in layout.fields or "Partition Style" not in layout.fields:
            continue
        number = layout.fields["Number"]
        disk = find("", "Index", number)
        # Storage Spaces device IDs need not equal the OS disk index.
        serial = disk.fields.get("Serial Number") if disk else None
        matches = [
            d
            for d in devices
            if d.name.startswith("Physical drive ")
            and (
                (serial and d.fields.get("Serial Number") == serial)
                or (
                    d.fields.get("Friendly Name") == layout.fields.get("Friendly Name")
                    and d.fields.get("Device Id") == number
                    and d.fields.get("Size") == layout.fields.get("Size")
                )
            )
        ]
        target = matches[0] if len(matches) == 1 else layout
        merge(target, layout)
        merge(target, disk)
        target.name = f"Disk {number} · {target.fields.get('Friendly Name', target.name)}"
        for part in devices.copy():
            if part.fields.get("Disk Number") != number:
                continue
            letter = part.fields.get("Drive Letter")
            prefix = (
                "Partition "
                + part.fields["Partition Number"]
                + (f" ({letter})" if letter else "")
                + " · "
            )
            merge(target, part, prefix)
            if letter:
                merge(target, find("Volume", "Drive Letter", letter), prefix + "Volume · ")
                merge(
                    target,
                    next((d for d in devices if d.name.rstrip(chr(92)) == letter), None),
                    prefix + "Mount · ",
                )
    devices.sort(key=lambda d: (not d.name.startswith(("Disk ", "Physical drive ")), d.name))


def collect_windows(report):
    # One process, with a separate try/catch per class so one failed CIM provider
    # cannot suppress all other categories. Avoid truncated 32-bit GPU VRAM fields.
    script = "$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; $r=@{}; "
    queries = {
        key: ("Get-CimInstance " + cls, props) for key, (cls, props) in WINDOWS_QUERIES.items()
    }
    queries.update(WINDOWS_STORAGE)
    queries["links"] = (
        "Get-PnpDevice -PresentOnly | Where-Object InstanceId -like 'PCI*' | "
        "Get-PnpDeviceProperty -KeyName DEVPKEY_PciDevice_CurrentLinkSpeed,DEVPKEY_PciDevice_MaxLinkSpeed,"
        "DEVPKEY_PciDevice_CurrentLinkWidth,DEVPKEY_PciDevice_MaxLinkWidth,DEVPKEY_Device_LocationInfo,DEVPKEY_Device_LocationPaths",
        "InstanceId,KeyName,Data",
    )
    for key, (command, properties) in queries.items():
        if key in EXTRA_FIELDS:
            properties += "," + EXTRA_FIELDS[key]
        # Convert storage enums and CIM dates before PowerShell flattens them to integers.
        script += (
            f"$r['{key}']=@(); try {{ {command} -ErrorAction Stop | "
            f"Select-Object {properties} | ForEach-Object {{ $row=@{{}}; "
            "foreach($p in $_.PSObject.Properties){ $v=$p.Value; "
            "if($v -is [datetime]){$v=$v.ToString('yyyy-MM-dd')} "
            "elseif($v -is [enum] -or $v -is [char]){$v=[string]$v} "
            "elseif($v -is [array]){$v=@($v | ForEach-Object {[string]$_})}; "
            "$row[$p.Name]=$v }; "
            f"$r['{key}']+=$row }} }} catch {{ "
            f"$r['{key}_error']=$_.Exception.Message }}; "
        )
    script += "$r | ConvertTo-Json -Depth 6 -Compress"
    shell = shutil.which("powershell.exe") or shutil.which("pwsh.exe") or "powershell.exe"
    data = Probe(report).json([shell, "-NoProfile", "-NonInteractive", "-Command", script], 90)
    for key in queries:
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
            **details({k: item.get(k) for k in EXTRA_FIELDS["cpu"].split(",")}),
        )
    for item in records(data.get("board")):
        report.add(
            "Motherboard",
            item.get("Product"),
            Manufacturer=item.get("Manufacturer"),
            Version=item.get("Version"),
            **details(item, ("Product", "Manufacturer", "Version")),
        )
    for item in records(data.get("bios")):
        report.add(
            "Motherboard",
            "BIOS / UEFI",
            Manufacturer=item.get("Manufacturer"),
            Firmware=item.get("SMBIOSBIOSVersion"),
            Release_date=item.get("ReleaseDate"),
            **details(item, ("Manufacturer", "SMBIOSBIOSVersion", "ReleaseDate")),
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
            **details({k: item.get(k) for k in EXTRA_FIELDS["memory"].split(",")}),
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
            **details({k: item.get(k) for k in EXTRA_FIELDS["gpu"].split(",")}),
        )
    windows_devices(report, data)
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
            **details(
                item,
                ("Model", "Size", "InterfaceType", "MediaType", "FirmwareRevision", "Partitions"),
            ),
        )
    group_windows(report, data)


def reported_link(value, width):
    match = re.search(r"(\d+(?:\.\d+)?)\s*GT/s", str(value), re.I)
    if match:
        for gen, rate in PCIE_RATES.items():
            if rate == float(match[1]):
                return link_text(
                    gen,
                    str(width).lower().lstrip("x× ")
                    if str(width).lower().lstrip("x× ").isdigit()
                    else None,
                )
    return value or "Not reported"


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
        System_manufacturer=read(dmi / "sys_vendor"),
        Product_family=read(dmi / "product_family"),
        Product_version=read(dmi / "product_version"),
        Product_SKU=read(dmi / "product_sku"),
        Chassis_vendor=read(dmi / "chassis_vendor"),
        Chassis_type=read(dmi / "chassis_type"),
        Chassis_version=read(dmi / "chassis_version"),
        Serial_Number=read(dmi / "board_serial"),
        Device_tree_model=read("/sys/firmware/devicetree/base/model").strip("\x00"),
    )
    report.add(
        "Motherboard",
        "BIOS / UEFI",
        Vendor=read(dmi / "bios_vendor"),
        Version=read(dmi / "bios_version"),
        Release_date=read(dmi / "bios_date"),
        Revision=read(dmi / "bios_release"),
        Boot_mode="UEFI" if Path("/sys/firmware/efi").exists() else "Legacy or unavailable",
    )
    if shutil.which("lsblk"):
        data = probe.json(
            [
                "lsblk",
                "--json",
                "--bytes",
                "--output",
                "NAME,MODEL,SIZE,TRAN,ROTA,TYPE,REV,VENDOR,SERIAL,LOG-SEC,PHY-SEC,MIN-IO,OPT-IO,RO,RM,HOTPLUG,PTTYPE,FSTYPE,MOUNTPOINT",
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
                Vendor=item.get("vendor"),
                Serial_Number=item.get("serial"),
                Logical_sector_bytes=item.get("log-sec"),
                Physical_sector_bytes=item.get("phy-sec"),
                Minimum_IO_bytes=item.get("min-io"),
                Optimal_IO_bytes=item.get("opt-io"),
                Read_only=item.get("ro"),
                Removable=item.get("rm"),
                Hot_plug=item.get("hotplug"),
                Partition_table=item.get("pttype"),
                **{
                    child["name"]: " · ".join(
                        filter(
                            None,
                            [
                                child.get("type"),
                                size(child.get("size")),
                                child.get("fstype"),
                                child.get("mountpoint"),
                            ],
                        )
                    )
                    for child in item.get("children", [])
                },
                Type="Physical disk",
            )
    names = {}
    if shutil.which("lspci"):
        for line in probe.run(["lspci", "-mm"]).splitlines():
            import shlex

            parts = shlex.split(line)
            if len(parts) >= 4:
                names[parts[0]] = parts[3]
            if len(parts) >= 4 and any(kind in parts[1] for kind in ("VGA", "3D", "Display")):
                report.add(
                    "Graphics", parts[3], Vendor=parts[2], PCI_address=parts[0], Class=parts[1]
                )
    else:
        report.warnings.append("Install pciutils (lspci) to identify graphics devices on Linux.")
    for pci in sorted(Path("/sys/bus/pci/devices").glob("*")):
        if not (pci / "current_link_speed").exists():
            continue
        current = reported_link(read(pci / "current_link_speed"), read(pci / "current_link_width"))
        maximum = reported_link(read(pci / "max_link_speed"), read(pci / "max_link_width"))
        model = names.get(pci.name, names.get(pci.name.removeprefix("0000:"), pci.name))
        report.add(
            "Motherboard",
            f"PCI · {model}",
            Current_link=current,
            Maximum_link=maximum,
            PCI_address=pci.name,
        )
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
            "SPPCIDataType",
            "SPMemoryDataType",
            "SPDisplaysDataType",
            "SPStorageDataType",
            "SPNVMeDataType",
            "SPSerialATADataType",
            "-json",
            "-detailLevel",
            "full",
        ],
        90,
    )
    for item in walk_items(data.get("SPPCIDataType")):
        width = item.get("sppci_linkwidth")
        report.add(
            "Motherboard",
            f"PCI · {item.get('_name', 'Device')}",
            Reported_link=reported_link(item.get("sppci_linkspeed"), width),
            Width=width,
            Slot=item.get("sppci_slot_name"),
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
            Serial_Number=item.get("serial_number"),
            Model_number=item.get("model_number"),
            OS_loader=item.get("os_loader_version"),
            Activation_lock=item.get("activation_lock_status"),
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
                Serial_Number=item.get("device_serial") or item.get("serial_number"),
                Disk_identifier=item.get("bsd_name"),
                SMART=item.get("smart_status") or physical.get("smart_status"),
                TRIM=item.get("spnvme_trim_support") or item.get("spsata_trim_support"),
                Link_speed=item.get("spnvme_linkspeed") or item.get("spsata_linkspeed"),
                Link_width=item.get("spnvme_linkwidth"),
                Filesystem=item.get("file_system"),
                Free=size(item.get("free_space_in_bytes")),
                Mount_point=item.get("mount_point"),
                Drive_model=physical.get("device_name"),
                Source=kind,
            )
