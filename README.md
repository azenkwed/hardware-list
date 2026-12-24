# Hardware List

A free, open-source desktop hardware explorer for **Windows 11, Linux, and macOS**.
Built with Python and Qt (PySide6), with a tab for each hardware category.

## Features

- **Overview:** operating system and a summary of detected hardware.
- **CPU:** model, vendor, architecture, cores, and OS-exposed cache/clock details.
- **Motherboard:** model, manufacturer, version, and BIOS/firmware. Macs show the system model and firmware because macOS does not expose standard PC motherboard data.
- **Memory:** total and available RAM; module capacity, type, and speed where exposed.
- **Graphics:** multiple GPUs, drivers, PCI details, and OS-exposed display information.
- **Storage:** physical devices and mounted volumes, capacity, free space, and model/interface information. Select a physical disk to see live read and write throughput in decimal MB/s when the OS exposes matching counters. Idle drives can show zero. No benchmark files are written.
- **PCIe:** filter Motherboard by PCIe to compare negotiated generation and lane width with the maximum reported by each device. A device maximum does not establish the capability of the motherboard slot. Refresh to resample link information.
- **Network:** interfaces, connection state, reported link speed, and MTU.
- Background scanning, manual refresh (`Ctrl+R`), per-tab filtering (`Ctrl+F` / `Cmd+F`), selectable text, and JSON export.
- Device tabs and a searchable list of matching devices within each category. Use the Devices menu to jump to a specific entry.
- Windows shows board and chassis properties, firmware, PCI devices, slots, ports, memory arrays, controllers and drive layouts. Physical disks include related partitions and volume details where Windows supplies a mapping.
- Read-only local inspection with no telemetry or automatic elevation. Hardware serial numbers and asset tags can appear on screen and are omitted from JSON exports.

## Slot map

The map uses local device information. On the [MSI MPG B550 Gaming Plus](https://www.msi.com/Motherboard/MPG-B550-GAMING-PLUS/Specification)
with a Ryzen 9 5950X, the app can infer the primary graphics slot from a ×16 link and
the upper M.2 socket from the NVMe controller's direct CPU path. Adapters or risers
can affect this inference. SATA controller numbers may differ from printed connector labels.
Other systems show the connection details their operating system supplies.

The offline ratings cover the [Samsung 970 EVO Plus 1 TB](https://download.semiconductor.samsung.com/resources/data-sheet/Samsung_NVMe_SSD_970_EVO_Plus_Data_Sheet_Rev.3.0_10129514071343.pdf#page=3),
[Crucial MX500 CT500MX500SSD1](https://content.crucial.com/content/dam/crucial/ssd-products/mx500/flyer/crucial-mx500-ssd-productflyer-letter-en.pdf#page=4)
and [WD20NPVT](https://static6.arrow.com/aropdfconversion/749fc4887727e98c6fbd175c3277b1878b417eab/2879-771439.pdf#page=2).
The SSDs have separate sequential read and write ratings. WD publishes one sustained
transfer rate. Unknown models show no rating. Actual speeds depend on workload and caching.

## Run from source

Requires **Python 3.10+** and a graphical desktop. Python 3.12 is used in CI.

```powershell
# Windows 11 (PowerShell)
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m hardware_list
```

```sh
# Linux / macOS
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m hardware_list
```

After activating the environment, `hardware-list` also launches the application.
Qt binaries are included with the [PySide6 wheels](https://doc.qt.io/qtforpython-6/gettingstarted.html).
On Linux, install your distribution's Qt runtime dependencies if needed; Debian/Ubuntu
commonly require `libegl1`, `libopengl0`, `libxkbcommon0`, `libxcb-cursor0`, and `libxcb-xinerama0`.
Install `pciutils` for readable Linux GPU names. No `sudo` is needed to run the app.

## Hardware sources and limitations

| Platform | Sources | Limits |
| --- | --- | --- |
| Windows 11 | PowerShell CIM (`Win32_*`), psutil | Driver/provider support varies. GPU VRAM is omitted because CIM's 32-bit field can misreport modern cards. |
| Linux | `/proc`, `/sys`, `lsblk`, optional `lspci`, psutil | Per-module RAM information generally requires privileged SMBIOS access and is marked unavailable. ARM systems may expose fewer motherboard fields. |
| macOS | `system_profiler -json`, psutil | Apple Silicon uses unified memory; per-DIMM fields and PC motherboard details may not exist. |

Unavailable fields and collection failures are visible in the app. A failed query does
not prevent other sections from appearing. Except for live disk activity, scans are snapshots.
Frequency is a reported maximum where indicated; no benchmark, sensor
driver or direct SMART probing is used. Windows drive temperature, wear, errors and power-on hours depend on driver support and may require running the app as administrator. macOS reports SMART status where available.
Exports contain hardware models, volume paths, interface names, and OS details; review
them before sharing. Screenshots may contain serial numbers.

## Develop and test

```sh
python -m pytest -q
python -m ruff check .
```

Tests cover normalization, failed probes, Windows multi-device results, Linux optional
tools, nested macOS records, and headless GUI rendering. CI runs these on all three
platforms, exercises the native collector, and produces platform-specific artifacts.
Linux/macOS collectors need real-device testing across more hardware; fixture tests
alone do not establish complete support for every machine.

## Build a standalone app

Run this on each target OS in the development environment:

```sh
python scripts/package.py --smoke-test
```

Set `__version__` in `src/hardware_list/__init__.py` to bump the app and package version.
The build produces `dist/HardwareList-<version>` and a matching archive. Windows and
macOS produce `HardwareList-<version>.zip`, and Linux produces
`HardwareList-<version>.tar.gz`. The macOS ZIP contains the `.app` bundle.
Builds are unsigned. PyInstaller does not cross-compile.

## Versioning and packages

The version is stored in `src/hardware_list/__init__.py`. On each push, GitHub Actions
increments the patch number, commits the change, then builds and smoke-tests the updated
revision on Windows, Linux, and macOS. Packages are named `HardwareList-<version>.zip`
on Windows and macOS, and `HardwareList-<version>.tar.gz` on Linux. CI artifacts include
the version and platform in their download labels. Pull requests run checks and builds
without changing the version.

## Project website

The GitHub Pages site source is in [docs](docs/). To publish it, set the repository's
Pages build and deployment source to the `main` branch and `/docs` folder.

## Contributing and license

Bug reports and pull requests are welcome. Include OS version, expected behavior,
and collection notes; remove identifying information from any attached reports.
Keep collectors read-only and add sanitized fixtures for platform-specific parsing.

Hardware List is licensed under [MIT](LICENSE). Dependencies retain their own licenses;
PySide6/Qt includes LGPL/GPL/commercial components. Distributors must include applicable
third-party notices and comply with the licenses of the components they ship.
