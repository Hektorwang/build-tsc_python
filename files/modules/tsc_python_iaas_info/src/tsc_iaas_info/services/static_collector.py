"""Static asset collection."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path
from typing import Any, Mapping

from ..lib.tsc_logger import get_logger
from .commands import CommandError, CommandRunner
from .degradation import DegradationTracker
from .sn import blacklisted, normalize_text
from .storage import DISK_FIELDS

LOGGER = get_logger()

DMI_ROOT = Path("/sys/class/dmi/id")
SN_DMI_SOURCES = ("product_serial", "board_serial", "chassis_serial")
SYSTEM_FALLBACK_FIELDS = (
    "machine_type",
    "machine_architecture",
    "product_name",
    "manufacturer",
    "os_distribution",
    "os_distribution_file_variety",
    "os_distribution_major_version",
    "os_distribution_version",
    "os_distribution_release",
    "os_kernel",
    "os_pkg_mgr",
    "os_service_mgr",
)
MEMORY_FIELDS = ("locator", "type", "size", "unit")


def _read_dmi(name: str) -> str | None:
    """Read one DMI attribute from sysfs."""
    try:
        return normalize_text((DMI_ROOT / name).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None


class StaticCollector:
    """Collect static system facts from Ansible facts and local fallbacks."""

    def __init__(self, facts: Mapping[str, Any], runner: CommandRunner, timeout: int):
        self.facts = facts
        self.runner = runner
        self.timeout = timeout

    def collect(self, tracker: DegradationTracker) -> dict[str, Any]:
        """Return static asset fields except management metadata."""
        doc: dict[str, Any] = {}
        doc.update(self._system_info(tracker))
        doc["cpu"] = self.collect_cpu(tracker)
        doc["memory"] = self.collect_memory(tracker)
        return doc

    def collect_cpu(self, tracker: DegradationTracker) -> dict[str, Any]:
        """Return static CPU facts."""
        return self._cpu(tracker)

    def collect_memory(self, tracker: DegradationTracker) -> list[dict[str, Any]]:
        """Return static memory facts."""
        return self._memory(tracker)

    def _system_info(self, tracker: DegradationTracker) -> dict[str, Any]:
        facts = self.facts
        raw: dict[str, Any] = {
            "machine_type": self._machine_type_raw(),
            "machine_architecture": normalize_text(facts.get("ansible_architecture"))
            or normalize_text(platform.machine()),
            "product_name": normalize_text(facts.get("ansible_product_name"))
            or self._dmi("product_name"),
            "manufacturer": normalize_text(facts.get("ansible_system_vendor"))
            or normalize_text(facts.get("ansible_distribution_vendor"))
            or self._dmi("sys_vendor"),
            "os_distribution": normalize_text(facts.get("ansible_distribution"))
            or self._os_release_value("NAME"),
            "os_kernel": normalize_text(facts.get("ansible_kernel"))
            or normalize_text(platform.release()),
        }
        result: dict[str, Any] = dict(raw)
        for key, value in raw.items():
            if value is None:
                # Field-scoped: apply_history_fallback clears this once a
                # historical value fills the gap, so a recovered field is not
                # reported as a failure.
                tracker.add_field("required_field_collection_failed", key)
                result[key] = None

        if result["machine_type"] is not None:
            value = str(result["machine_type"]).lower()
            result["machine_type"] = (
                "vm"
                if any(token in value for token in ("vmware", "kvm", "xen", "qemu", "virtual"))
                else "pm"
            )

        optional = {
            "os_distribution_file_variety": "ansible_distribution_file_variety",
            "os_distribution_major_version": "ansible_distribution_major_version",
            "os_distribution_version": "ansible_distribution_version",
            "os_distribution_release": "ansible_distribution_release",
            "os_pkg_mgr": "ansible_pkg_mgr",
            "os_service_mgr": "ansible_service_mgr",
        }
        for key, fact_key in optional.items():
            result[key] = normalize_text(facts.get(fact_key))

        result["os_distribution_file_path"] = self._os_release_path()
        if result["os_pkg_mgr"] is None:
            result["os_pkg_mgr"] = self._detect_pkg_mgr()
        return result

    def _machine_type_raw(self) -> str | None:
        """Return a string describing virtualization, or the product name as fallback.

        A virtualization host (role ``host``) is physical even when its type is kvm/xen.
        """
        role = normalize_text(self.facts.get("ansible_virtualization_role"))
        if role is not None and role.lower() == "host":
            return "physical"
        return normalize_text(self.facts.get("ansible_virtualization_type")) or self._dmi(
            "product_name"
        )

    def _dmi(self, name: str) -> str | None:
        """Read one DMI attribute from sysfs."""
        return _read_dmi(name)

    def _os_release_value(self, key: str) -> str | None:
        """Read one KEY=value entry from os-release."""
        path = self._os_release_path()
        if path is None:
            return None
        try:
            for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith(f"{key}="):
                    return normalize_text(line.split("=", 1)[1].strip().strip('"'))
        except OSError:
            return None
        return None

    def _os_release_path(self) -> str | None:
        for candidate in (Path("/etc/os-release"), Path("/usr/lib/os-release")):
            if candidate.is_file():
                return str(candidate)
        return None

    def _detect_pkg_mgr(self) -> str | None:
        for name in ("dnf", "yum", "apt", "zypper", "pacman", "apk"):
            if shutil.which(name):
                return name
        return None

    def _cpu(self, tracker: DegradationTracker) -> dict[str, Any]:
        processors = self.facts.get("ansible_processor")
        if not isinstance(processors, list) or not processors:
            tracker.add_field("required_field_collection_failed", "cpu_model")
            tracker.add_field("required_field_collection_failed", "cpu_cnt")
            return {"cpu_model": None, "cpu_cnt": None}
        models = _cpu_model_entries(processors)
        model = normalize_text(models[0]) if models else None
        if model is None:
            tracker.add_field("required_field_collection_failed", "cpu_model")
        cpu_count = self._cpu_socket_count()
        if cpu_count is None:
            tracker.add_field("required_field_collection_failed", "cpu_cnt")
        return {"cpu_model": model, "cpu_cnt": cpu_count}

    def _cpu_socket_count(self) -> int | None:
        """Physical socket count from ``lscpu Socket(s)``.

        ``ansible_processor_count`` reports logical CPUs, not sockets, so it is
        not used here. The same item applies to physical and virtual machines:
        a VM's socket count is what the guest hypervisor exposes, which is what
        ``lscpu`` reports.
        """
        try:
            output = self.runner.run(["lscpu"], timeout=self.timeout)
        except (CommandError, OSError) as exc:
            LOGGER.debug("lscpu socket detection failed: {}", exc)
            return None
        for line in output.splitlines():
            if line.startswith("Socket(s):"):
                try:
                    return int(line.split(":", 1)[1].strip())
                except ValueError:
                    return None
        return None

    def _memory(self, tracker: DegradationTracker) -> list[dict[str, Any]]:
        devices = self.facts.get("ansible_memory_devices")
        if not isinstance(devices, list):
            devices = self._memory_devices_from_dmidecode()
        if not devices:
            tracker.add("required_field_collection_failed")
            return []
        result: list[dict[str, Any]] = []
        for device in devices:
            if not isinstance(device, dict):
                continue
            # An empty slot ("No Module Installed" or a None/empty size) is not a
            # collection failure: the slot genuinely has no module, so it is skipped
            # without degradation (requirement 2.6: a non-applicable field does not
            # degrade).
            raw_size = device.get("size")
            if isinstance(raw_size, str) and "no module installed" in raw_size.lower():
                continue
            locator = normalize_text(device.get("locator") or device.get("device locator"))
            mem_type = normalize_text(device.get("type"))
            size = self._memory_size_gb(raw_size)
            if size is None:
                # No usable size for a populated slot is a real failure.
                tracker.add("required_field_collection_failed")
            if locator is None:
                tracker.add("required_field_collection_failed")
            if mem_type is None:
                tracker.add("required_field_collection_failed")
            result.append({"locator": locator, "type": mem_type, "size": size, "unit": "G"})
        return result

    def _memory_devices_from_dmidecode(self) -> list[dict[str, Any]]:
        try:
            output = self.runner.run(["dmidecode", "-t", "17"], timeout=self.timeout)
        except (CommandError, OSError) as exc:
            LOGGER.debug("dmidecode memory fallback failed: {}", exc)
            return []
        devices: list[dict[str, Any]] = []
        current: dict[str, Any] = {}
        for line in output.splitlines():
            stripped = line.strip()
            if stripped.startswith("Memory Device"):
                if current:
                    devices.append(current)
                current = {}
            elif ":" in stripped:
                key, value = stripped.split(":", 1)
                current[key.strip().lower()] = value.strip()
        if current:
            devices.append(current)
        return [
            device for device in devices if "No Module Installed" not in str(device.get("size"))
        ]

    def _memory_size_gb(self, raw: Any) -> float | None:
        text = normalize_text(raw)
        if text is None:
            return None
        parts = text.split()
        try:
            value = float(parts[0])
        except ValueError:
            return None
        suffix = parts[1].upper() if len(parts) > 1 else "GB"
        if suffix.startswith("MB"):
            return round(value / 1024, 2)
        if suffix.startswith("GB"):
            return round(value, 2)
        return None


def collect_sn(
    facts: Mapping[str, Any], override: str | None, history: Mapping[str, Any], blacklist: list[str]
) -> str | None:
    """Apply SN priority and blacklist rules."""
    candidate = normalize_text(override)
    if candidate is not None:
        if blacklisted(candidate, blacklist):
            raise ValueError("sn is in blacklist")
        return candidate
    historical = normalize_text(history.get("sn"))
    if historical is not None and not blacklisted(historical, blacklist):
        return historical
    detected = normalize_text(facts.get("ansible_product_serial"))
    if detected is not None and not blacklisted(detected, blacklist):
        return detected
    detected = normalize_text(facts.get("ansible_baseboard_serial"))
    if detected is not None and not blacklisted(detected, blacklist):
        return detected
    for name in SN_DMI_SOURCES:
        detected = _read_dmi(name)
        if detected is not None and not blacklisted(detected, blacklist):
            return detected
    return None


def collect_management_metadata(
    override_contract: str | None, override_location: str | None, history: Mapping[str, Any]
) -> dict[str, Any]:
    """Return contract_no and location with CLI/history priority."""
    contract = normalize_text(override_contract)
    if contract is None:
        contract = normalize_text(history.get("contract_no"))
    location = normalize_text(override_location)
    if location is None:
        location = normalize_text(history.get("location"))
    return {"contract_no": contract, "location": location}


def apply_history_fallback(
    doc: dict[str, Any], history: Mapping[str, Any], tracker: DegradationTracker
) -> None:
    """Fill static fields that this run could not collect from the previous JSON.

    Requirement 2.2 places the historical JSON below Ansible facts, system
    commands, and DMI/sysfs/os-release. Scalars are filled individually;
    memory and storage are replaced only when the current collection returned
    nothing, so a partial hardware change stays visible.
    ``os_distribution_file_path`` is excluded because it must be the path
    actually read during this run, not a historical one.

    A field-scoped degradation recorded for a required field is cleared once a
    historical value fills the gap, so the output no longer reports a field as
    failed when it actually has a value (requirement 2.6: only a full-chain
    failure degrades).
    """
    for key in SYSTEM_FALLBACK_FIELDS:
        if doc.get(key) is None:
            value = normalize_text(history.get(key))
            if value is not None:
                doc[key] = value
                tracker.clear_field("required_field_collection_failed", key)
    cpu = doc.get("cpu")
    historical_cpu = history.get("cpu")
    if isinstance(cpu, dict) and isinstance(historical_cpu, dict):
        if cpu.get("cpu_model") is None:
            model = normalize_text(historical_cpu.get("cpu_model"))
            if model is not None:
                cpu["cpu_model"] = model
                tracker.clear_field("required_field_collection_failed", "cpu_model")
        count = historical_cpu.get("cpu_cnt")
        if (
            cpu.get("cpu_cnt") is None
            and isinstance(count, int)
            and not isinstance(count, bool)
            and count > 0
        ):
            cpu["cpu_cnt"] = count
            tracker.clear_field("required_field_collection_failed", "cpu_cnt")
    if not doc.get("memory"):
        doc["memory"] = _historical_memory(history.get("memory"))
    if not doc.get("storage"):
        doc["storage"] = _historical_storage(history.get("storage"))


def _historical_memory(raw: Any) -> list[dict[str, Any]]:
    """Return valid memory records from history, dropping unusable entries."""
    if not isinstance(raw, list):
        return []
    records: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        record = {field: item.get(field) for field in MEMORY_FIELDS}
        record["locator"] = normalize_text(record["locator"])
        record["type"] = normalize_text(record["type"])
        if record["size"] is None:
            continue
        record["unit"] = "G"
        records.append(record)
    return records


def _historical_storage(raw: Any) -> list[dict[str, Any]]:
    """Return valid disk records from history, dropping unusable entries."""
    if not isinstance(raw, list):
        return []
    records: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        record = {field: item.get(field) for field in DISK_FIELDS}
        for field in ("model", "serial", "wwn", "interface"):
            record[field] = normalize_text(record[field])
        if record["type"] not in ("direct", "raid"):
            continue
        if record["model"] is None or record["size"] is None:
            continue
        if record["type"] == "raid" and record["ctl_no"] is None:
            continue
        record["unit"] = "T"
        records.append(record)
    return records


def _cpu_model_entries(processors: list[Any]) -> list[str]:
    """Extract CPU model names from an ansible_processor list.

    The ``ansible_processor`` fact interleaves, per logical CPU, a numeric
    index, a vendor string, and a model name. Numeric entries and repeated
    vendor strings are not models, so filter them out and de-duplicate in
    order of first appearance.
    """
    models: list[str] = []
    for item in processors:
        text = normalize_text(item)
        if text is None or text in models:
            continue
        if _is_cpu_model_entry(text):
            models.append(text)
    return models


def _is_cpu_model_entry(text: str) -> bool:
    """Return True when a processor list entry is a model name, not an index.

    ``ansible_processor`` emits numeric CPU indices (``"0"``, ``"1"``) and
    short vendor strings (``"GenuineIntel"``) interleaved with model names.
    A real model name contains ``@`` (clock suffix) or is otherwise longer
    and more descriptive than a bare vendor token.
    """
    if text.isdigit():
        return False
    if "@" in text:
        return True
    return len(text) > 0 and not _is_vendor_token(text)


def _is_vendor_token(text: str) -> bool:
    """Return True for the short vendor strings ansible interleaves."""
    return text.lower() in {
        "genuineintel",
        "authenticamd",
        "arm",
        "aarch64",
        "ibm/s390",
        "powerpc",
        "mips",
    }
