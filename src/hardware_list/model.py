"""Portable report format shared by collectors, the UI, and JSON exports."""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

CATEGORIES = (
    "Overview",
    "CPU",
    "Motherboard",
    "Memory",
    "Graphics",
    "Storage",
    "Network",
    "Slot map",
)
UNAVAILABLE = "Unavailable"


def display(value):
    if value is None or value == "" or value == []:
        return UNAVAILABLE
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value).strip() or UNAVAILABLE


def size(value):
    if value is None:
        return UNAVAILABLE
    try:
        number = float(value)
    except (TypeError, ValueError):
        return UNAVAILABLE
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if abs(number) < 1024 or unit == "PiB":
            return f"{number:,.1f} {unit}"
        number /= 1024


@dataclass
class Device:
    name: str
    fields: dict[str, str]


@dataclass
class Report:
    platform: str
    collected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    categories: dict[str, list[Device]] = field(
        default_factory=lambda: {category: [] for category in CATEGORIES}
    )
    warnings: list[str] = field(default_factory=list)

    def add(self, category, name, **fields):
        self.categories[category].append(
            Device(
                display(name),
                {key.replace("_", " "): display(value) for key, value in fields.items()},
            )
        )

    def to_json(self):
        data = asdict(self)
        for devices in data["categories"].values():
            for device in devices:
                device["fields"] = {
                    k: v
                    for k, v in device["fields"].items()
                    if "serial number" not in k.lower() and "asset tag" not in k.lower()
                }
        return json.dumps(data, indent=2, ensure_ascii=False)
