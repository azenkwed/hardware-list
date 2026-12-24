from hardware_list.model import Report
from hardware_list.slots import build_slot_map, drive_limits


def test_direct_nvme_and_unrelated_controller():
    report = Report("Windows")
    report.add("Motherboard", "MPG B550 GAMING PLUS (MS-7C56)")
    report.add("CPU", "AMD Ryzen 9 5950X")
    report.add(
        "Motherboard",
        "PCI",
        Current_link="PCIe 3.0 ×4",
        Location="PCI bus 1, device 0, function 0",
        PCI_path="PCIROOT(0)#PCI(0101)#PCI(0000)",
    )
    for i in [1, 2]:
        report.add(
            "Storage",
            f"Disk {i}",
            Bus_Type="NVMe",
            Physical_Location=f"Integrated : Bus {i} : Device 0 : Function 0",
        )
    build_slot_map(report)
    first, second = report.categories["Slot map"][:2]
    assert first.fields["Connection"].startswith("M2_1")
    assert first.fields["Slot maximum"] == "PCIe 4.0 ×4"
    assert first.fields["Current link"] == "PCIe 3.0 ×4"
    assert second.fields["Connection"] == "NVMe"


def test_ratings_require_matching_capacity():
    assert drive_limits("Samsung SSD 970 EVO Plus 1TB")["Rated write"] == "3,300 MB/s"
    assert "Rated write" not in drive_limits("Samsung SSD 970 EVO Plus 500GB")
    assert "Rated transfer" in drive_limits("WDC WD20NPVT-11Z2TT0")
