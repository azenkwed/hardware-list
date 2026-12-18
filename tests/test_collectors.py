import json
import subprocess
from unittest.mock import patch

from hardware_list import collectors
from hardware_list.model import CATEGORIES, Report, display, size


def test_report_export_and_units():
    report = Report("Test")
    report.add("Memory", "DIMM", Capacity=size(16 * 1024**3), Speed=None)
    data = json.loads(report.to_json())
    assert tuple(data["categories"]) == CATEGORIES
    assert data["categories"]["Memory"][0]["fields"] == {
        "Capacity": "16.0 GiB",
        "Speed": "Unavailable",
    }
    assert size(0) == "0.0 B"
    assert size("bad") == "Unavailable"
    assert display(False) == "False"


def test_probe_timeout_and_invalid_json_are_nonfatal():
    report = Report("Test")
    with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("tool", 1)):
        assert collectors.Probe(report).json(["tool"]) == {}
    with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "bad")):
        assert collectors.Probe(report).json(["tool"]) == {}
    assert len(report.warnings) == 2


def test_windows_multiple_devices_and_null_fields():
    data = {
        "cpu": [{"Name": "CPU", "NumberOfCores": 8, "MaxClockSpeed": 4500}],
        "board": [{"Product": "Board", "Manufacturer": "Maker"}],
        "memory": [
            {"DeviceLocator": "DIMM 1", "Capacity": 16 * 1024**3, "SMBIOSMemoryType": 34},
            {"DeviceLocator": "DIMM 2"},
        ],
        "gpu": [{"Name": "Integrated"}, {"Name": "Discrete"}],
        "disk": [{"Model": "NVMe", "Size": 1024**4}],
        "bios_error": "Access denied",
    }
    report = Report("Windows")
    with patch.object(collectors.Probe, "json", return_value=data):
        collectors.collect_windows(report)
    assert len(report.categories["Graphics"]) == 2
    assert report.categories["Memory"][0].fields["Type"] == "DDR5"
    assert report.categories["Memory"][1].fields["Capacity"] == "Unavailable"
    assert report.categories["CPU"][0].fields["Maximum clock"] == "4500 MHz"
    assert "Access denied" in report.warnings[0]


def test_linux_handles_optional_tools_and_unreadable_sysfs():
    report = Report("Linux")
    with (
        patch.object(collectors, "read", return_value=""),
        patch.object(collectors.shutil, "which", return_value=None),
        patch.object(collectors.Path, "glob", return_value=[]),
    ):
        collectors.collect_linux(report)
    assert report.categories["Motherboard"][0].fields["Manufacturer"] == "Unavailable"
    assert any("pciutils" in note for note in report.warnings)


def test_mac_nested_memory_and_storage():
    report = Report("Darwin")
    data = {
        "SPHardwareDataType": [{"chip_type": "Apple M4", "machine_name": "Mac mini"}],
        "SPMemoryDataType": [{"_items": [{"_name": "BANK 0", "dimm_size": "16 GB"}]}],
        "SPDisplaysDataType": [{"sppci_model": "Apple M4", "sppci_cores": "10"}],
        "SPNVMeDataType": [{"_items": [{"_name": "SSD", "size_in_bytes": 512 * 1024**3}]}],
    }
    with patch.object(collectors.Probe, "json", return_value=data):
        collectors.collect_macos(report)
    assert report.categories["CPU"][0].name == "Apple M4"
    assert report.categories["Storage"][0].fields["Capacity"] == "512.0 GiB"
    assert report.categories["Memory"][0].name == "BANK 0"


def test_failed_collector_preserves_other_sections():
    with (
        patch.object(collectors.platform, "system", return_value="Windows"),
        patch.object(
            collectors, "collect_common", autospec=True, side_effect=PermissionError("restricted")
        ),
        patch.object(collectors, "collect_windows") as windows,
    ):
        report = collectors.collect()
    windows.assert_called_once_with(report)
    assert report.categories["Overview"]
    assert any("restricted" in note for note in report.warnings)
