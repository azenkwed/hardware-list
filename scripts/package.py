"""Build a versioned standalone app and archive for the current platform."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from hardware_list import __version__


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()
    name = f"HardwareList-{__version__}"
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
            "--name", name, "--paths", "src", "src/hardware_list_launcher.py",
        ],
        check=True,
    )
    dist = Path("dist")
    bundle = dist / name
    if sys.platform == "darwin":
        bundle = dist / f"{name}.app"
        executable = bundle / "Contents" / "MacOS" / name
    else:
        executable = bundle / (f"{name}.exe" if sys.platform == "win32" else name)
        for document in ("LICENSE", "README.md"):
            shutil.copy2(document, bundle)

    if args.smoke_test:
        subprocess.run([executable, "--smoke-test"], check=True, timeout=120)

    if sys.platform == "darwin":
        archive = dist / f"{name}.zip"
        subprocess.run(["ditto", "-c", "-k", "--keepParent", bundle, archive], check=True)
    else:
        format_name = "zip" if sys.platform == "win32" else "gztar"
        archive = shutil.make_archive(str(dist / name), format_name, dist, name)
    print(f"Created {archive}")


if __name__ == "__main__":
    main()
