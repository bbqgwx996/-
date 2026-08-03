from __future__ import annotations

import json
import os
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path


SYNC_VERSION = 1
SYNC_FOLDER_NAME = "StickyTodoCN-sync"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def version_key(value: dict) -> tuple[str, str]:
    return str(value.get("updated_at", "")), str(value.get("updated_by", ""))


def tombstone_key(value: dict) -> tuple[str, str]:
    return str(value.get("deleted_at", "")), str(value.get("deleted_by", ""))


def make_tombstone(device_id: str, timestamp: str | None = None) -> dict:
    return {"deleted_at": timestamp or utc_now(), "deleted_by": device_id}


def _latest_by_id(records: list[dict]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for raw in records:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        item_id = str(raw["id"])
        item = deepcopy(raw)
        current = latest.get(item_id)
        if current is None or version_key(item) > version_key(current):
            latest[item_id] = item
    return latest


def validate_payload(payload: dict) -> None:
    if not isinstance(payload, dict) or payload.get("sync_version") != SYNC_VERSION:
        raise ValueError("不支持的同步版本")
    for key in ("tasks", "important_events", "dismissed_alert_dates"):
        if not isinstance(payload.get(key, []), list):
            raise ValueError(f"同步字段 {key} 格式错误")
    tombstones = payload.get("tombstones", {})
    if not isinstance(tombstones, dict):
        raise ValueError("同步删除记录格式错误")
    for kind in ("tasks", "important_events"):
        if not isinstance(tombstones.get(kind, {}), dict):
            raise ValueError(f"同步删除记录 {kind} 格式错误")


def _safe_order(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def merge_payloads(payloads: list[dict]) -> dict:
    valid = [payload for payload in payloads if isinstance(payload, dict)]
    tasks = _latest_by_id(
        [item for payload in valid for item in payload.get("tasks", [])]
    )
    events = _latest_by_id(
        [item for payload in valid for item in payload.get("important_events", [])]
    )
    tombstones: dict[str, dict[str, dict]] = {"tasks": {}, "important_events": {}}
    for payload in valid:
        raw_tombstones = payload.get("tombstones", {})
        if not isinstance(raw_tombstones, dict):
            continue
        for kind in tombstones:
            values = raw_tombstones.get(kind, {})
            if not isinstance(values, dict):
                continue
            for item_id, raw in values.items():
                if not isinstance(raw, dict):
                    continue
                item_id = str(item_id)
                current = tombstones[kind].get(item_id)
                if current is None or tombstone_key(raw) > tombstone_key(current):
                    tombstones[kind][item_id] = deepcopy(raw)

    for item_id, deleted in list(tombstones["tasks"].items()):
        item = tasks.get(item_id)
        if item and tombstone_key(deleted) >= version_key(item):
            tasks.pop(item_id, None)
        elif item:
            tombstones["tasks"].pop(item_id, None)
    for item_id, deleted in list(tombstones["important_events"].items()):
        item = events.get(item_id)
        if item and tombstone_key(deleted) >= version_key(item):
            events.pop(item_id, None)
        elif item:
            tombstones["important_events"].pop(item_id, None)

    dismissed = sorted({
        str(value)
        for payload in valid
        for value in payload.get("dismissed_alert_dates", [])
        if value
    })
    merged_tasks = sorted(
        tasks.values(), key=lambda item: (_safe_order(item.get("order", 0)), str(item.get("id", "")))
    )
    merged_events = sorted(
        events.values(), key=lambda item: (str(item.get("date", "")), str(item.get("id", "")))
    )
    return {
        "tasks": merged_tasks,
        "important_events": merged_events,
        "dismissed_alert_dates": dismissed,
        "tombstones": tombstones,
    }


def build_payload(data: dict, device_id: str) -> dict:
    tasks = []
    for raw in data.get("tasks", []):
        if not isinstance(raw, dict):
            continue
        if not str(raw.get("text", "")).strip() and not str(raw.get("duration", "")).strip() and not raw.get("completed"):
            continue
        tasks.append(deepcopy(raw))
    return {
        "sync_version": SYNC_VERSION,
        "device_id": device_id,
        "written_at": utc_now(),
        "tasks": tasks,
        "important_events": deepcopy(data.get("important_events", [])),
        "dismissed_alert_dates": list(data.get("dismissed_alert_dates", [])),
        "tombstones": deepcopy(data.get("sync", {}).get("tombstones", {})),
    }


class SyncEngine:
    def __init__(self, selected_folder: Path, device_id: str):
        self.selected_folder = Path(selected_folder)
        self.device_id = device_id

    @property
    def devices_dir(self) -> Path:
        return self.selected_folder / SYNC_FOLDER_NAME / "devices"

    @property
    def snapshot_path(self) -> Path:
        return self.devices_dir / f"{self.device_id}.json"

    def sync(self, local_data: dict) -> tuple[dict, list[str]]:
        if not self.selected_folder.is_dir():
            raise OSError(f"同步文件夹不可用：{self.selected_folder}")
        self.devices_dir.mkdir(parents=True, exist_ok=True)
        local_payload = build_payload(local_data, self.device_id)
        payloads = [local_payload]
        warnings: list[str] = []
        for path in self.devices_dir.glob("*.json"):
            if path.name.endswith(".tmp"):
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                validate_payload(raw)
                payloads.append(raw)
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                warnings.append(f"已跳过 {path.name}：{exc}")
        merged = merge_payloads(payloads)
        output = {
            "sync_version": SYNC_VERSION,
            "device_id": self.device_id,
            "written_at": utc_now(),
            **merged,
        }
        temp = self.snapshot_path.with_suffix(".tmp")
        temp.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.snapshot_path)
        return merged, warnings
