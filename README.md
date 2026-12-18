# Hardware List

A free, open-source desktop hardware explorer for **Windows 11, Linux, and macOS**.
Built with Python and Qt (PySide6), with a tab for each hardware category.

## Features

- **Overview:** operating system and a summary of detected hardware.
- **CPU:** model, vendor, architecture, cores, and OS-exposed cache/clock details.
- **Motherboard:** model, manufacturer, version, and BIOS/firmware. Macs show the system model and firmware because macOS does not expose standard PC motherboard data.
- **Memory:** total and available RAM; module capacity, type, and speed where exposed.
- **Graphics:** multiple GPUs, drivers, PCI details, and OS-exposed display information.
- **Storage:** physical devices and mounted volumes, capacity, free space, and available model/interface information.
- **Network:** interfaces, connection state, reported link speed, and MTU.
- Background scanning, manual refresh (`Ctrl+R`), per-tab filtering (`Ctrl+F` / `Cmd+F`), selectable text, and JSON export.
- Read-only local inspection. No telemetry, accounts, remote services, serial-number collection, or automatic elevation.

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
not prevent other sections from appearing. Scans are snapshots, not live performance
monitoring. Frequency is a reported maximum where indicated; no benchmark, sensor
driver, temperature measurement, or SMART health probing is performed.
Exports contain hardware models, volume paths, interface names, and OS details; review
them before sharing. IP/MAC addresses, hostnames, and hardware serials are not collected.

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
python -m PyInstaller --noconfirm --clean --windowed --name HardwareList --paths src src/hardware_list_launcher.py
```

The application is placed in `dist/`. Share the entire output folder on Windows/Linux;
macOS builds include an `.app`. Builds are unsigned; code signing, notarization, and
installers are future distribution steps. PyInstaller does not cross-compile.

## Contributing and license

Bug reports and pull requests are welcome. Include OS version, expected behavior,
and collection notes; remove identifying information from any attached reports.
Keep collectors read-only and add sanitized fixtures for platform-specific parsing.

Hardware List is licensed under [MIT](LICENSE). Dependencies retain their own licenses;
PySide6/Qt includes LGPL/GPL/commercial components. Distributors must include applicable
third-party notices and comply with the licenses of the components they ship.
