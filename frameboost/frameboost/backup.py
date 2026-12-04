"""Backups and Undo.

Before FrameBoost changes anything it records the original state in a JSON file
(%ProgramData%\\FrameBoost\\backup.json) and saves it to disk *first*. Each record belongs to one
tweak, so tweaks can be undone one at a time or all together, even after a restart.

Registry records remember whether the value (and its key) existed, so Undo puts back the old value
or removes what FrameBoost added. Other kinds of change (like the active power plan) register their
own restore function by `kind`.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .system import Registry, RegValue, reg_path

BACKUP_VERSION = 1
RestoreHandler = Callable[[dict[str, Any]], str]


class BackupError(Exception):
    """The backup file can't be read or written. FrameBoost refuses to change anything until fixed."""


@dataclass
class RestoreResult:
    tweak_id: str
    ok: bool
    message: str


class BackupStore:
    def __init__(self, path: Path, registry: Registry, log: logging.Logger | None = None) -> None:
        self.path = Path(path)
        self.registry = registry
        self.log = log or logging.getLogger("frameboost")
        self.handlers: dict[str, RestoreHandler] = {}
        self.data: dict[str, Any] = self._load()

    # ---------------------------------------------------------------- file
    def _empty(self) -> dict[str, Any]:
        return {"version": BACKUP_VERSION, "created": _now(), "entries": [], "restore_points": []}

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._empty()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
                raise ValueError("unexpected structure")
        except (OSError, ValueError) as exc:
            # Never overwrite a damaged backup: it may hold the only copy of the original settings.
            raise BackupError(f"The backup file {self.path} is damaged ({exc}). FrameBoost won't change anything "
                              "until it's fixed or moved away. Your System Restore point can still undo changes.") from exc
        data.setdefault("restore_points", [])
        return data

    def save(self) -> None:
        """Write atomically: a crash mid-write can't leave a half-written backup."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            raise BackupError(f"Couldn't save the backup file {self.path}: {exc}") from exc

    # ---------------------------------------------------------------- queries
    @property
    def entries(self) -> list[dict[str, Any]]:
        return self.data["entries"]

    def entries_for(self, tweak_id: str) -> list[dict[str, Any]]:
        return [e for e in self.entries if e["tweak_id"] == tweak_id]

    def has_backup(self, tweak_id: str) -> bool:
        return bool(self.entries_for(tweak_id))

    def tweak_ids(self) -> list[str]:
        seen: list[str] = []
        for e in self.entries:
            if e["tweak_id"] not in seen:
                seen.append(e["tweak_id"])
        return seen

    def note_restore_point(self, description: str, created: bool, detail: str) -> None:
        self.data["restore_points"].append({"time": _now(), "description": description, "created": created, "detail": detail})
        self.save()

    # ---------------------------------------------------------------- recording (call BEFORE changing anything)
    def snapshot_registry(self, tweak_id: str, hive: str, path: str, name: str) -> None:
        """Remember a registry value's current state. Only the first snapshot counts: re-applying a
        tweak must not replace the true original with FrameBoost's own value."""
        for e in self.entries:
            if e["kind"] == "registry" and (e["hive"], e["path"].lower(), e["name"].lower()) == (hive, path.lower(), name.lower()):
                return
        current = self.registry.read(hive, path, name)
        self.entries.append({
            "tweak_id": tweak_id, "kind": "registry", "time": _now(),
            "hive": hive, "path": path, "name": name,
            "existed": current is not None,
            "original": current.to_json() if current else None,
            "key_existed": self.registry.key_exists(hive, path),
        })
        self.save()
        self.log.info("BACKUP  %s: %s = %s", tweak_id, reg_path(hive, path, name),
                      _show(current) if current else "(not set)")

    def record(self, tweak_id: str, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        """Remember a non-registry original state (e.g. the active power plan). One record per tweak and kind."""
        for e in self.entries:
            if e["tweak_id"] == tweak_id and e["kind"] == kind:
                return e
        entry = {"tweak_id": tweak_id, "kind": kind, "time": _now(), **data}
        self.entries.append(entry)
        self.save()
        self.log.info("BACKUP  %s: %s %s", tweak_id, kind, json.dumps(data))
        return entry

    def update(self, entry: dict[str, Any], **changes: Any) -> None:
        """Add details to a record as they become known (e.g. the ID of a power plan FrameBoost created)."""
        entry.update(changes)
        self.save()

    # ---------------------------------------------------------------- restoring
    def register_handler(self, kind: str, handler: RestoreHandler) -> None:
        self.handlers[kind] = handler

    def restore(self, tweak_id: str) -> list[RestoreResult]:
        """Undo one tweak. Records are only removed once they've been restored successfully."""
        results: list[RestoreResult] = []
        for entry in reversed(self.entries_for(tweak_id)):
            try:
                msg = self._restore_entry(entry)
            except Exception as exc:  # keep going; leave the record so Undo can be retried
                self.log.error("UNDO FAILED  %s: %s", tweak_id, exc)
                results.append(RestoreResult(tweak_id, False, str(exc)))
                continue
            self.entries.remove(entry)
            self.save()
            self.log.info("UNDO    %s: %s", tweak_id, msg)
            results.append(RestoreResult(tweak_id, True, msg))
        return results

    def restore_all(self) -> list[RestoreResult]:
        """Undo everything, newest change first."""
        results: list[RestoreResult] = []
        for tweak_id in reversed(self.tweak_ids()):
            results.extend(self.restore(tweak_id))
        return results

    def _restore_entry(self, e: dict[str, Any]) -> str:
        if e["kind"] == "registry":
            where = reg_path(e["hive"], e["path"], e["name"])
            if e["existed"]:
                original = RegValue.from_json(e["original"])
                self.registry.write(e["hive"], e["path"], e["name"], original)
                return f"{where} restored to {_show(original)}"
            self.registry.delete(e["hive"], e["path"], e["name"])
            if not e.get("key_existed", True):
                self.registry.delete_key_if_empty(e["hive"], e["path"])
            return f"{where} removed (it wasn't set before)"
        handler = self.handlers.get(e["kind"])
        if handler is None:
            raise BackupError(f"Don't know how to undo a '{e['kind']}' change")
        return handler(e)


def _show(v: RegValue | None) -> str:
    if v is None:
        return "(not set)"
    shown = v.value.hex() if isinstance(v.value, (bytes, bytearray)) else repr(v.value)
    return f"{shown} ({v.type})"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------------------------
# System Restore point
# ---------------------------------------------------------------------------------------------

@dataclass
class RestorePointResult:
    created: bool
    message: str


_RESTORE_POINT_PS = r"""
$ErrorActionPreference = 'Stop'
try {
  $before = @(Get-ComputerRestorePoint -ErrorAction SilentlyContinue).Count
  Checkpoint-Computer -Description '%s' -RestorePointType MODIFY_SETTINGS -WarningVariable warn -WarningAction SilentlyContinue
  $after = @(Get-ComputerRestorePoint -ErrorAction SilentlyContinue).Count
  @{ created = ($after -gt $before); warning = (($warn | Out-String).Trim()); error = '' } | ConvertTo-Json -Compress
} catch {
  @{ created = $false; warning = ''; error = $_.Exception.Message } | ConvertTo-Json -Compress
}
"""


def create_restore_point(runner, description: str = "FrameBoost: before tweaks") -> RestorePointResult:
    """Ask Windows for a System Restore point. Windows allows one every 24 hours by default, and
    System Protection must be on for the system drive."""
    from .system import powershell
    res = powershell(runner, _RESTORE_POINT_PS % description.replace("'", "''"), timeout=300)
    try:
        info = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return RestorePointResult(False, f"Couldn't create a restore point: {(res.stderr or res.stdout).strip()[:300]}")
    if info.get("created"):
        return RestorePointResult(True, "System Restore point created.")
    err, warn = info.get("error") or "", info.get("warning") or ""
    if "1440" in warn or "24 hours" in warn or "already been created" in warn:
        return RestorePointResult(False, "Windows only allows one restore point per 24 hours, and one was already made today.")
    if err and ("disabled" in err.lower() or "service cannot be started" in err.lower()):
        return RestorePointResult(False, "System Restore is turned off on this PC (System Protection is disabled).")
    return RestorePointResult(False, f"Couldn't create a restore point: {err or warn or 'unknown reason'}")
