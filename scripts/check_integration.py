"""Offline subset of Home Assistant's hassfest checks.

The real hassfest runs in GitHub Actions (.github/workflows/hassfest.yaml).
This script repeats the checks that matter for this integration so they can
run locally without Docker or a Home Assistant core checkout:

- manifest.json: required keys, allowed values, key order (domain, name,
  then alphabetical), domain matches the folder, valid version, and the
  shape of the optional categories and connectivity lists
- strings.json and translations/en.json: valid JSON, identical, and every
  string free of HTML, URLs and leading/trailing spaces
- hacs.json: valid JSON with a name

Run: python scripts/check_integration.py
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys

from awesomeversion import AwesomeVersion, AwesomeVersionStrategy

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "trafiklab_vehicles"

IOT_CLASSES = {
    "assumed_state",
    "calculated",
    "cloud_polling",
    "cloud_push",
    "local_polling",
    "local_push",
}
INTEGRATION_TYPES = {
    "device",
    "entity",
    "hardware",
    "helper",
    "hub",
    "service",
    "system",
    "virtual",
}
# Manifest categories: "category" or "category.subcategory". Only the format is
# checked here; hassfest and the HACS action check the values against the
# published list.
RE_CATEGORY = re.compile(r"[a-z_]+(\.[a-z_]+)?")
CONNECTIVITY = {
    "bluetooth",
    "cloud",
    "dali",
    "dect",
    "enocean",
    "esphome",
    "homekit",
    "host",
    "infrared",
    "insteon",
    "knx",
    "lorawan",
    "matter",
    "modbus",
    "mqtt",
    "network",
    "onewire",
    "rf",
    "serial",
    "x10",
    "zigbee",
    "zwave",
}
RE_CONNECTIVITY = re.compile("|".join(sorted(CONNECTIVITY)))
RE_URL = re.compile(
    r"(((ftp|ftps|scp|http|https|mqtt|mqtts|socket|socks5):\/\/|www\.)"
    r"[a-z0-9]+([\-\.]{1}[a-z0-9]+)*\.[a-z]{2,5}(:[0-9]{1,5})?(\/.*)?)",
    re.IGNORECASE,
)
RE_HTML = re.compile(r"<[a-z/][^>]*>", re.IGNORECASE)

errors: list[str] = []


def check_manifest() -> None:
    manifest = json.loads((INTEGRATION / "manifest.json").read_text())
    for key in ("domain", "name", "codeowners", "documentation", "requirements", "version"):
        if key not in manifest:
            errors.append(f"manifest: missing {key}")
    if manifest.get("domain") != INTEGRATION.name:
        errors.append("manifest: domain does not match the folder name")
    keys = list(manifest)
    expected = sorted(keys, key=lambda k: {"domain": ".domain", "name": ".name"}.get(k, k))
    if keys != expected:
        errors.append(f"manifest: keys not sorted, expected {expected}")
    if manifest.get("iot_class") not in IOT_CLASSES:
        errors.append("manifest: invalid iot_class")
    if manifest.get("integration_type", "hub") not in INTEGRATION_TYPES:
        errors.append("manifest: invalid integration_type")
    version = AwesomeVersion(
        manifest.get("version", ""),
        ensure_strategy=[
            AwesomeVersionStrategy.CALVER,
            AwesomeVersionStrategy.SEMVER,
            AwesomeVersionStrategy.SIMPLEVER,
            AwesomeVersionStrategy.BUILDVER,
            AwesomeVersionStrategy.PEP440,
        ],
    )
    if not version.valid:
        errors.append("manifest: invalid version")
    for key, pattern in (("categories", RE_CATEGORY), ("connectivity", RE_CONNECTIVITY)):
        if key not in manifest:
            continue
        values = manifest[key]
        limit = 3 if key == "categories" else len(CONNECTIVITY)
        if not isinstance(values, list) or not 1 <= len(values) <= limit:
            errors.append(f"manifest: {key} must be a list of 1 to {limit} values")
            continue
        if len(set(values)) != len(values):
            errors.append(f"manifest: {key} has duplicates")
        for value in values:
            if not isinstance(value, str) or not pattern.fullmatch(value):
                errors.append(f"manifest: unknown {key} value {value!r}")
    for category in manifest.get("categories", []):
        if "." in category and category.split(".")[0] in manifest["categories"]:
            errors.append(f"manifest: {category} listed next to its own top-level category")
    if manifest.get("config_flow") and not (INTEGRATION / "config_flow.py").exists():
        errors.append("manifest: config_flow true but config_flow.py missing")
    for req in manifest.get("requirements", []):
        if "==" not in req:
            errors.append(f"manifest: requirement {req} is not pinned")


def walk(obj, path=""):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from walk(value, f"{path}.{key}" if path else key)
    elif isinstance(obj, str):
        yield path, obj


def check_strings() -> None:
    strings = json.loads((INTEGRATION / "strings.json").read_text())
    en = json.loads((INTEGRATION / "translations" / "en.json").read_text())
    if strings != en:
        errors.append("translations/en.json differs from strings.json")
    for path, value in walk(strings):
        if value != value.strip():
            errors.append(f"strings: {path} has leading/trailing spaces")
        if RE_URL.search(value):
            errors.append(f"strings: {path} contains a URL")
        if RE_HTML.search(value):
            errors.append(f"strings: {path} contains HTML")
    for step in ("user", "area", "reauth_confirm"):
        if step not in strings["config"]["step"]:
            errors.append(f"strings: config step {step} missing")


def check_hacs() -> None:
    hacs = json.loads((ROOT / "hacs.json").read_text())
    if not hacs.get("name"):
        errors.append("hacs.json: missing name")


check_manifest()
check_strings()
check_hacs()
if errors:
    print("\n".join(errors))
    sys.exit(1)
print("OK: manifest.json, strings.json, translations/en.json, hacs.json")
