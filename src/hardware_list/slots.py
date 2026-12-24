"""Match OS connection records to physical slots only where there is evidence."""

import re

from .model import UNAVAILABLE


def drive_limits(model):
    """Model-specific sequential limits in decimal MB/s. Sources in README."""
    model = model.strip().upper()
    if model in ("SAMSUNG SSD 970 EVO PLUS 1TB", "SAMSUNG SSD 970 EVO PLUS 1 TB"):
        return {"Rated read": "3,500 MB/s", "Rated write": "3,300 MB/s"}
    if model == "CT500MX500SSD1":
        return {"Rated read": "560 MB/s", "Rated write": "510 MB/s"}
    if re.fullmatch(r"(?:WDC )?WD20NPVT(?:-[A-Z0-9]+)?", model):
        return {"Rated transfer": "135 MB/s sustained · WD lists one rate for both directions"}
    return {"Rated read / write": "No verified rating for this model"}


def address(value):
    match = re.search(r"Bus\s+(\d+)\s*[:,]\s*Device\s+(\d+)\s*[:,]\s*Function\s+(\d+)", value, re.I)
    return match.groups() if match else None


def link_fields(fields):
    return {
        "Current link": fields.get("Current link", fields.get("Reported link", UNAVAILABLE)),
        "Device maximum": fields.get("Maximum link", UNAVAILABLE),
    }


def build_slot_map(report):
    board = report.categories["Motherboard"]
    msi = any(d.name.upper() == "MPG B550 GAMING PLUS (MS-7C56)" for d in board)
    gen4 = any("Ryzen 9 5950X" in d.name for d in report.categories["CPU"])
    gen = "4.0" if gen4 else "4.0 or 3.0 depending on CPU"
    pci = [d for d in board if "Current link" in d.fields or "Reported link" in d.fields]
    mapped = set()
    for d in pci:
        f = d.fields
        if f.get("PNPClass") != "Display" and not any(
            g.name == f.get("Name") for g in report.categories["Graphics"]
        ):
            continue
        slot = f.get("Slot", UNAVAILABLE)
        info = link_fields(f)
        if msi and "×16" in info["Current link"]:
            slot = "PCI_E1 · upper full-length slot (inferred from ×16)"
            info["Slot maximum"] = f"PCIe {gen} ×16"
        report.add(
            "Slot map",
            f.get("Name", d.name),
            Connection=slot,
            **info,
            Location=f.get("Location", f.get("PCI address")),
        )
        mapped.add(id(d))
    for disk in sorted(
        report.categories["Storage"], key=lambda d: d.fields.get("Bus Type") != "NVMe"
    ):
        f = disk.fields
        if not (
            disk.name.startswith(("Disk ", "Physical drive "))
            or f.get("Type") == "Physical disk"
            or f.get("Source") in ("SPNVMeDataType", "SPSerialATADataType")
        ):
            continue
        model = f.get("Friendly Name") or f.get("Model") or disk.name
        limits = drive_limits(model)
        f.update(limits)
        bus = (
            f.get("Bus Type")
            or f.get("Transport")
            or f.get("Protocol")
            or f.get("Interface", "Unknown")
        )
        location = f.get("Physical Location", "")
        bdf = address(location)
        controllers = [p for p in pci if bdf and address(p.fields.get("Location", "")) == bdf]
        info = {}
        connection = bus
        if bus.lower() == "nvme" and len(controllers) == 1:
            controller = controllers[0]
            mapped.add(id(controller))
            info = link_fields(controller.fields)
            path = controller.fields.get("PCI path", "")
            # A direct CPU endpoint has one root port and one device.
            # A chipset-connected M.2 socket requires additional upstream bridges.
            if msi and re.fullmatch(r"PCIROOT\(0\)#PCI\(0101\)#PCI\(0000\)", path):
                connection = "M2_1 · upper M.2 (inferred from direct CPU path)"
                info["Slot maximum"] = f"PCIe {gen} ×4"
            info["PCI path"] = path or controller.fields.get("Location")
        elif bus.lower() == "sata":
            port = re.search(r"\bPort\s+(\d+)", location, re.I)
            if port:
                connection = f"SATA · controller port {port[1]} (board label unknown)"
            if msi:
                info["Port maximum"] = "SATA 6 Gb/s"
        elif f.get("Link speed") not in (None, UNAVAILABLE):
            info["Reported link"] = f["Link speed"]
        if location and not info.get("PCI path"):
            info["Location"] = location
        report.add("Slot map", disk.name, Connection=connection, **info, **limits)
    if msi:
        report.add(
            "Slot map",
            "MPG B550 GAMING PLUS · slot specifications",
            PCI_E1=f"PCIe {gen} ×16 · CPU",
            PCI_E3="PCIe 3.0 ×4 · full-length connector",
            **{
                "PCI_E2 / PCI_E4": "PCIe 3.0 ×1",
                "M2_1": f"PCIe {gen} ×4 or SATA · CPU",
                "M2_2": "PCIe 3.0 ×4 · installing a PCIe SSD here disables PCI_E3",
                "SATA": "6 ports · 6 Gb/s each",
            },
        )
    for d in pci:
        if id(d) in mapped or d.fields.get("Current link") == "Not reported":
            continue
        f = d.fields
        report.add(
            "Slot map",
            f.get("Name", d.name),
            Connection=f.get("Slot") or f.get("Location") or f.get("PCI address"),
            **link_fields(f),
        )
