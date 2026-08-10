from __future__ import annotations

import json
import os
import queue
import socket
import shutil
import threading
import uuid
import calendar
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import tkinter as tk
from tkinter import font as tkfont
from tkinter import filedialog, messagebox, ttk

try:
    from .platform_services import (
        AutostartManager,
        acquire_instance_lock,
        app_data_dir,
        choose_font_family,
        default_font_family,
        enable_native_window_style,
        geometry_string,
        is_packaged_runtime,
        is_wayland,
        release_instance_lock,
        set_window_bounds as set_native_window_bounds,
        set_window_position as set_native_window_position,
        set_window_topmost,
        work_area_for_point,
    )
    from .sync_service import SyncEngine, make_tombstone, utc_now
except ImportError:
    from platform_services import (
        AutostartManager,
        acquire_instance_lock,
        app_data_dir,
        choose_font_family,
        default_font_family,
        enable_native_window_style,
        geometry_string,
        is_packaged_runtime,
        is_wayland,
        release_instance_lock,
        set_window_bounds as set_native_window_bounds,
        set_window_position as set_native_window_position,
        set_window_topmost,
        work_area_for_point,
    )
    from sync_service import SyncEngine, make_tombstone, utc_now


APP_NAME = "StickyTodoCN"
APP_TITLE = "桌面待办便签"
DATA_VERSION = 6
INSTANCE_PORT = 47631
PAPER = "#FFF4C7"
PAPER_DEEP = "#F4D98B"
PAPER_LIGHT = "#FFFBEA"
TEXT = "#403B32"
MUTED = "#A29A87"
ACCENT = "#D87962"
BORDER = "#E7CF8B"
HEADER_HOVER = "#F3CFA0"
STATUS_BG = "#FBE1D1"
STATUS_FG = "#8A4F43"
IMPORTANT_BG = "#FBE1D1"
IMPORTANT_FG = "#A44738"
TODAY_BG = "#F7E4A7"
MIN_W, MIN_H = 390, 250
DEFAULT_W, DEFAULT_H = 430, 360
DOCK_WIDTH, DOCK_HEIGHT, SNAP_DISTANCE = 34, 138, 24
COMPLETE_COLUMN_WIDTH = 36

THEME_PALETTES = {
    "奶油黄": {
        "paper": "#FFF4C7", "deep": "#F4D98B", "light": "#FFFBEA",
        "text": "#403B32", "muted": "#A29A87", "accent": "#D87962",
        "border": "#E7CF8B", "hover": "#F3CFA0", "status_bg": "#FBE1D1",
        "status_fg": "#8A4F43", "important_bg": "#FBE1D1",
        "important_fg": "#A44738", "today_bg": "#F7E4A7",
    },
    "薄荷绿": {
        "paper": "#EAF7EA", "deep": "#BFDDBF", "light": "#F7FCF5",
        "text": "#304238", "muted": "#84958A", "accent": "#4E9B72",
        "border": "#A9CDAE", "hover": "#ACD2B4", "status_bg": "#D9EEE0",
        "status_fg": "#396A50", "important_bg": "#D7ECDD",
        "important_fg": "#397054", "today_bg": "#D7EBD5",
    },
    "天空蓝": {
        "paper": "#EAF4FC", "deep": "#BCD9ED", "light": "#F7FBFE",
        "text": "#30404D", "muted": "#8193A0", "accent": "#4D8FB8",
        "border": "#A7C9DF", "hover": "#A8CEE6", "status_bg": "#D8EAF6",
        "status_fg": "#3B6680", "important_bg": "#D8EAF5",
        "important_fg": "#386A87", "today_bg": "#D6E8F4",
    },
    "樱花粉": {
        "paper": "#FCECEF", "deep": "#EFC7CF", "light": "#FFF8F9",
        "text": "#4B373D", "muted": "#A08B91", "accent": "#C96F83",
        "border": "#DFB4BD", "hover": "#E6B5C0", "status_bg": "#F3D8DE",
        "status_fg": "#844D5A", "important_bg": "#F2D7DD",
        "important_fg": "#914F60", "today_bg": "#F2D9DE",
    },
    "淡雅紫": {
        "paper": "#F1ECFA", "deep": "#D4C6E8", "light": "#FBF9FE",
        "text": "#40384C", "muted": "#91879F", "accent": "#8469AE",
        "border": "#C2B2D9", "hover": "#C5B3DF", "status_bg": "#E3D9F0",
        "status_fg": "#64507E", "important_bg": "#E3D8EF",
        "important_fg": "#6E568C", "today_bg": "#E1D8ED",
    },
}


def apply_theme_palette(theme_name: str) -> str:
    global PAPER, PAPER_DEEP, PAPER_LIGHT, TEXT, MUTED, ACCENT, BORDER
    global HEADER_HOVER, STATUS_BG, STATUS_FG, IMPORTANT_BG, IMPORTANT_FG, TODAY_BG
    if theme_name not in THEME_PALETTES:
        theme_name = "奶油黄"
    palette = THEME_PALETTES[theme_name]
    PAPER, PAPER_DEEP, PAPER_LIGHT = palette["paper"], palette["deep"], palette["light"]
    TEXT, MUTED, ACCENT, BORDER = palette["text"], palette["muted"], palette["accent"], palette["border"]
    HEADER_HOVER, STATUS_BG, STATUS_FG = palette["hover"], palette["status_bg"], palette["status_fg"]
    IMPORTANT_BG, IMPORTANT_FG, TODAY_BG = palette["important_bg"], palette["important_fg"], palette["today_bg"]
    return theme_name


@dataclass
class Task:
    id: str
    order: int
    text: str = ""
    duration: str = ""
    completed: bool = False
    completed_on: str | None = None
    updated_at: str = ""
    updated_by: str = ""

    @classmethod
    def new(cls, order: int) -> "Task":
        return cls(id=uuid.uuid4().hex, order=order)


@dataclass
class ImportantEvent:
    id: str
    date: str
    text: str
    completed: bool = False
    updated_at: str = ""
    updated_by: str = ""

    @classmethod
    def new(cls, event_date: str, text: str) -> "ImportantEvent":
        return cls(id=uuid.uuid4().hex, date=event_date, text=text.strip())


@dataclass
class DailyTemplate:
    id: str
    title: str
    category: str
    weekdays: list[int]
    target_rounds: int
    active: bool = True
    updated_at: str = ""
    updated_by: str = ""


@dataclass
class DailyRecord:
    id: str
    template_id: str
    date: str
    target_rounds: int
    completed_rounds: int = 0
    completed: bool = False
    effort: str = ""
    discomfort: bool = False
    updated_at: str = ""
    updated_by: str = ""


@dataclass
class WeightEntry:
    id: str
    date: str
    kg: float
    updated_at: str = ""
    updated_by: str = ""


def steps_for_rounds(rounds: int, floors: int = 5, steps_per_floor: int = 12) -> int:
    return max(0, int(rounds)) * max(1, int(floors)) * max(1, int(steps_per_floor))


def kg_to_display(kg: float, unit: str) -> float:
    return kg * 2.0 if unit == "斤" else kg


def display_to_kg(value: float, unit: str) -> float:
    return value / 2.0 if unit == "斤" else value


def weight_goal_progress(start_kg: float | None, current_kg: float | None, goal_kg: float | None) -> float:
    if start_kg is None or current_kg is None or goal_kg is None or start_kg == goal_kg:
        return 0.0
    progress = (current_kg - start_kg) / (goal_kg - start_kg)
    return max(0.0, min(1.0, progress))


def previous_week_bounds(today: date) -> tuple[date, date]:
    this_monday = today - timedelta(days=today.weekday())
    start = this_monday - timedelta(days=7)
    return start, start + timedelta(days=6)


def weekly_stair_recommendation(
    records: list[DailyRecord], template: DailyTemplate, today: date
) -> tuple[str, int, str] | None:
    start, end = previous_week_bounds(today)
    expected_dates = {
        (start + timedelta(days=offset)).isoformat()
        for offset in range(7)
        if (start + timedelta(days=offset)).weekday() in template.weekdays
    }
    if not expected_dates:
        return None
    selected = [
        record for record in records
        if record.template_id == template.id and record.date in expected_dates
    ]
    if not selected:
        return None
    completed = sum(1 for record in selected if record.completed)
    if any(record.discomfort for record in selected):
        return "reduce", max(1, template.target_rounds - 1), "上周记录过疼痛或不适"
    if any(record.effort == "吃力" for record in selected):
        return "hold", template.target_rounds, "上周存在吃力记录"
    good = sum(1 for record in selected if record.effort in ("轻松", "适中"))
    if completed >= len(expected_dates) and good >= max(1, len(expected_dates) - 1):
        return "increase", template.target_rounds + 1, "上周全部完成且强度适合"
    if completed <= 2:
        return "reduce", max(1, template.target_rounds - 1), "上周完成不足3次"
    return "hold", template.target_rounds, "建议继续保持当前目标"


WEEKDAYS_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def format_date_cn(value: date) -> str:
    return f"{value.month}月{value.day}日 {WEEKDAYS_CN[value.weekday()]}"


def events_for_date(events: list[ImportantEvent], value: date) -> list[ImportantEvent]:
    key = value.isoformat()
    return [event for event in events if event.date == key]


def alert_visible(
    events: list[ImportantEvent], value: date, dismissed_dates: set[str]
) -> bool:
    key = value.isoformat()
    return key not in dismissed_dates and any(
        event.date == key and not event.completed for event in events
    )


def milliseconds_until_next_midnight(now: datetime | None = None) -> int:
    current = now or datetime.now()
    tomorrow = datetime.combine(current.date() + timedelta(days=1), datetime.min.time())
    return max(1000, int((tomorrow - current).total_seconds() * 1000) + 250)


def window_animation_position(
    start: tuple[int, int], target: tuple[int, int], step: int, total_steps: int
) -> tuple[int, int]:
    """Return an ease-out cubic animation position with an exact endpoint."""
    if total_steps <= 0 or step >= total_steps:
        return int(target[0]), int(target[1])
    progress = max(0.0, min(1.0, step / total_steps))
    eased = 1.0 - (1.0 - progress) ** 3
    return (
        round(start[0] + (target[0] - start[0]) * eased),
        round(start[1] + (target[1] - start[1]) * eased),
    )


def purge_expired_completed_tasks(tasks: list[Task], today: date) -> list[Task]:
    kept = []
    for task in tasks:
        if not task.completed or not task.completed_on:
            kept.append(task)
            continue
        try:
            if date.fromisoformat(task.completed_on) >= today:
                kept.append(task)
        except ValueError:
            kept.append(task)
    return kept


def task_is_blank(task: Task) -> bool:
    return not task.text.strip() and not task.duration.strip() and not task.completed


def normalize_task_order(tasks: list[Task], minimum_rows: int = 3) -> list[Task]:
    active = [task for task in tasks if not task_is_blank(task)]
    blanks = [task for task in tasks if task_is_blank(task)]
    normalized = active + blanks
    while len(normalized) < minimum_rows:
        normalized.append(Task.new(len(normalized)))
    for index, task in enumerate(normalized):
        task.order = index
    return normalized


def reorder_active_task(
    tasks: list[Task], dragged_id: str, target_id: str, insert_after: bool
) -> list[Task]:
    normalized = normalize_task_order(list(tasks))
    active = [task for task in normalized if not task_is_blank(task)]
    blanks = [task for task in normalized if task_is_blank(task)]
    dragged = next((task for task in active if task.id == dragged_id), None)
    target = next((task for task in active if task.id == target_id), None)
    if dragged is None or target is None or dragged is target:
        return normalized
    active.remove(dragged)
    target_index = active.index(target) + (1 if insert_after else 0)
    active.insert(target_index, dragged)
    return normalize_task_order(active + blanks)


class DataStore:
    def __init__(self, path: Path | None = None):
        self.path = path or app_data_dir() / "data.json"

    @staticmethod
    def defaults() -> dict:
        device_id = uuid.uuid4().hex
        timestamp = utc_now()
        stair_template = DailyTemplate(
            # A stable ID lets two independently upgraded devices merge the
            # built-in stair plan instead of creating duplicate templates.
            id="daily-stairs",
            title="爬楼运动",
            category="stairs",
            weekdays=[0, 1, 2, 3, 4],
            target_rounds=3,
            updated_at=timestamp,
            updated_by=device_id,
        )
        return {
            "version": DATA_VERSION,
            "tasks": [asdict(Task.new(i)) for i in range(3)],
            "important_events": [],
            "daily_templates": [asdict(stair_template)],
            "daily_records": [],
            "weight_history": [],
            "health_profile": {
                "id": "profile",
                "start_kg": None,
                "current_kg": None,
                "goal_kg": None,
                "unit": "公斤",
                "floors": 5,
                "steps_per_floor": 12,
                "reviewed_weeks": {},
                "updated_at": timestamp,
                "updated_by": device_id,
            },
            "dismissed_alert_dates": [],
            "window": {
                "width": DEFAULT_W, "height": DEFAULT_H, "x": None, "y": None,
                "dock_edge": None, "is_docked": False,
            },
            "settings": {
                "always_on_top": False,
                "autostart": True,
                "autostart_initialized": False,
                "theme": "奶油黄",
                "font_family": default_font_family(),
                "wayland_notice_shown": False,
            },
            "sync": {
                "enabled": False,
                "folder": "",
                "device_id": device_id,
                "last_success_at": None,
                "tombstones": {
                    "tasks": {}, "important_events": {}, "daily_templates": {},
                    "daily_records": {}, "weight_history": {},
                },
            },
        }

    def load(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            modified = datetime.fromtimestamp(
                self.path.stat().st_mtime, timezone.utc
            ).isoformat(timespec="microseconds").replace("+00:00", "Z")
            return self._normalize(raw, modified)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return self.defaults()

    def load_external(self, path: Path) -> dict:
        raw = json.loads(path.read_text(encoding="utf-8"))
        modified = datetime.fromtimestamp(
            path.stat().st_mtime, timezone.utc
        ).isoformat(timespec="microseconds").replace("+00:00", "Z")
        return self._normalize(raw, modified)

    def _normalize(self, raw: dict, fallback_timestamp: str | None = None) -> dict:
        if not isinstance(raw, dict):
            raise ValueError("数据文件必须是 JSON 对象")
        version = raw.get("version")
        if version not in (1, 2, 3, 4, 5, DATA_VERSION) or not isinstance(raw.get("tasks"), list):
            raise ValueError("不支持的数据格式或版本")
        defaults = self.defaults()
        defaults["tasks"] = raw["tasks"]
        defaults["important_events"] = raw.get("important_events", [])
        for key in ("daily_templates", "daily_records", "weight_history"):
            if isinstance(raw.get(key), list):
                defaults[key] = raw[key]
        if isinstance(raw.get("health_profile"), dict):
            defaults["health_profile"].update(raw["health_profile"])
        defaults["dismissed_alert_dates"] = raw.get("dismissed_alert_dates", [])
        if isinstance(raw.get("window"), dict):
            defaults["window"].update(raw["window"])
        if isinstance(raw.get("settings"), dict):
            defaults["settings"].update(raw["settings"])
        if isinstance(raw.get("sync"), dict):
            sync_raw = raw["sync"]
            for key in ("enabled", "folder", "device_id", "last_success_at"):
                if key in sync_raw:
                    defaults["sync"][key] = sync_raw[key]
            raw_tombstones = sync_raw.get("tombstones")
            if isinstance(raw_tombstones, dict):
                for kind in (
                    "tasks", "important_events", "daily_templates",
                    "daily_records", "weight_history",
                ):
                    if isinstance(raw_tombstones.get(kind), dict):
                        defaults["sync"]["tombstones"][kind] = raw_tombstones[kind]
        if version == 1:
            defaults["settings"]["autostart"] = True
            defaults["settings"]["autostart_initialized"] = False
        if version < 4:
            today_key = date.today().isoformat()
            for task in defaults["tasks"]:
                if isinstance(task, dict):
                    task["completed_on"] = today_key if task.get("completed") else None
        migration_time = fallback_timestamp or utc_now()
        device_id = str(defaults["sync"].get("device_id") or uuid.uuid4().hex)
        defaults["sync"]["device_id"] = device_id
        if version < 6:
            for item in defaults["daily_templates"]:
                item["updated_at"] = migration_time
                item["updated_by"] = device_id
            defaults["health_profile"]["updated_at"] = migration_time
            defaults["health_profile"]["updated_by"] = device_id
        for collection in (
            defaults["tasks"], defaults["important_events"],
            defaults["daily_templates"], defaults["daily_records"],
            defaults["weight_history"],
        ):
            for item in collection:
                if isinstance(item, dict):
                    item.setdefault("updated_at", migration_time)
                    item.setdefault("updated_by", device_id)
        defaults["health_profile"].setdefault("updated_at", migration_time)
        defaults["health_profile"].setdefault("updated_by", device_id)
        if not defaults["tasks"]:
            defaults["tasks"] = [asdict(Task.new(0))]
        defaults["version"] = DATA_VERSION
        return defaults

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)

    def backup_for_import(self) -> Path | None:
        if not self.path.exists():
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = self.path.with_name(f"data.before-import-{stamp}.json")
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.path, backup)
        return backup

    def backup_for_sync(self) -> Path | None:
        if not self.path.exists():
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = self.path.with_name(f"data.before-sync-{stamp}.json")
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.path, backup)
        return backup


def choose_dock_edge(
    x: int, width: int, work_left: int, work_right: int, threshold: int = SNAP_DISTANCE
) -> str | None:
    if x <= work_left + threshold:
        return "left"
    if x + width >= work_right - threshold:
        return "right"
    return None


def clamp_window_to_work_area(
    x: int, y: int, width: int, height: int,
    work_area: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    left, top, right, bottom = work_area
    width = min(max(1, int(width)), max(1, right - left))
    height = min(max(1, int(height)), max(1, bottom - top))
    x = min(max(left, int(x)), right - width)
    y = min(max(top, int(y)), bottom - height)
    return x, y, width, height


def dock_window_bounds(
    edge: str, y: int, work_area: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    left, top, right, bottom = work_area
    dock_y = min(max(top, int(y)), max(top, bottom - DOCK_HEIGHT))
    dock_x = left if edge == "left" else right - DOCK_WIDTH
    return dock_x, dock_y, DOCK_WIDTH, DOCK_HEIGHT


class SingleInstance:
    def __init__(self, on_show: Callable[[], None] | None = None):
        self.on_show = on_show
        self.server: socket.socket | None = None
        self.lock = None
        self.running = True

    def acquire(self) -> bool:
        self.lock = acquire_instance_lock(APP_NAME)
        if self.lock is None:
            self._notify_existing()
            return False
        try:
            self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server.bind(("127.0.0.1", INSTANCE_PORT))
            self.server.listen(1)
            threading.Thread(target=self._listen, daemon=True).start()
            return True
        except OSError:
            release_instance_lock(self.lock)
            self.lock = None
            self._notify_existing()
            return False

    @staticmethod
    def _notify_existing() -> None:
        try:
            with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=1) as client:
                client.sendall(b"SHOW")
        except OSError:
            pass

    def _listen(self) -> None:
        assert self.server is not None
        while self.running:
            try:
                client, _ = self.server.accept()
                with client:
                    if client.recv(16) == b"SHOW" and self.on_show:
                        self.on_show()
            except OSError:
                break

    def close(self) -> None:
        self.running = False
        if self.server:
            self.server.close()
        release_instance_lock(self.lock)
        self.lock = None


class TaskRow:
    def __init__(
        self,
        app: "StickyTodoApp",
        parent: tk.Widget,
        task: Task | ImportantEvent,
        index: int,
        important: bool = False,
    ):
        self.app, self.task, self.index, self.important = app, task, index, important
        self.frame = tk.Frame(
            parent, bg=PAPER, pady=5, highlightthickness=0,
            highlightbackground=ACCENT,
        )
        self.frame.columnconfigure(2, weight=1)
        self.drag_handle = tk.Label(
            self.frame, text="", width=2, bg=PAPER, fg=MUTED,
            font=("Segoe UI", 10),
        )
        self.drag_handle.grid(row=0, column=0, padx=(0, 1))
        self.number = tk.Label(
            self.frame, text=f"{index + 1}.", width=3, anchor="e", bg=PAPER, fg=TEXT,
            font=app.normal_font,
        )
        self.number.grid(row=0, column=1, padx=(0, 4))
        self.text_var = tk.StringVar(value=task.text)
        self.text_entry = tk.Entry(
            self.frame, textvariable=self.text_var, relief="flat", bd=0,
            bg=PAPER, fg=TEXT, insertbackground=TEXT, font=app.normal_font,
            highlightthickness=0,
        )
        self.text_entry.grid(row=0, column=2, sticky="ew", padx=(0, 8))
        self.duration_var = tk.StringVar(value=getattr(task, "duration", ""))
        if important:
            self.duration_entry = tk.Label(
                self.frame, text="重要", width=7, justify="center", bg=IMPORTANT_BG,
                fg=IMPORTANT_FG, font=app.small_font, padx=2, pady=3,
            )
        else:
            self.duration_entry = tk.Entry(
                self.frame, textvariable=self.duration_var, width=8, justify="center",
                relief="flat", bd=0, bg=PAPER_LIGHT, fg=TEXT, insertbackground=TEXT,
                font=app.small_font, highlightthickness=1,
                highlightbackground=BORDER, highlightcolor=ACCENT,
            )
        self.duration_entry.grid(row=0, column=3, padx=(0, 8), ipady=0 if important else 3)
        self.done_var = tk.BooleanVar(value=task.completed)
        self.check_cell = tk.Frame(
            self.frame, width=COMPLETE_COLUMN_WIDTH, height=27, bg=PAPER,
        )
        self.check_cell.grid(row=0, column=4)
        self.check_cell.grid_propagate(False)
        self.check = tk.Label(
            self.check_cell, width=2, height=1, bg=PAPER_LIGHT, fg="#FFFFFF",
            font=("Segoe UI", 10, "bold"), relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER, cursor="hand2",
        )
        self.check.place(relx=0.5, rely=0.5, anchor="center")
        self.check.bind("<Button-1>", lambda _e: self.toggle())
        self.delete_button = tk.Label(
            self.frame, text="", width=2, bg=PAPER, fg=ACCENT,
            font=("Segoe UI", 11), cursor="hand2",
        )
        self.delete_button.grid(row=0, column=5, padx=(4, 0))
        self.delete_button.bind("<Button-1>", lambda _e: self.app.delete_row(self))
        self.drag_handle.bind("<ButtonPress-1>", self.start_task_drag)

        editable_widgets = (self.text_entry,) if important else (self.text_entry, self.duration_entry)
        for entry in editable_widgets:
            entry.bind("<FocusIn>", lambda _e, self=self: self.app.select_row(self))
            entry.bind("<FocusOut>", lambda _e, self=self: self.on_blur())
            entry.bind("<KeyRelease>", lambda _e, self=self: self.changed())
            entry.bind("<Button-3>", lambda e, self=self: self.app.show_menu(e, self))
        self.text_entry.bind("<Return>", self.on_enter)
        if not important:
            self.duration_entry.bind("<Return>", self.on_enter)
        self.frame.bind("<Button-3>", lambda e: self.app.show_menu(e, self))
        self.number.bind("<Button-3>", lambda e: self.app.show_menu(e, self))
        self.check_cell.bind("<Button-3>", lambda e: self.app.show_menu(e, self))
        for widget in (
            self.frame, self.drag_handle, self.number, self.text_entry, self.duration_entry,
            self.check_cell, self.check, self.delete_button,
        ):
            widget.bind("<Enter>", self.show_delete, add="+")
            widget.bind("<Leave>", self.schedule_hide_delete, add="+")
        self.apply_style()
        self.update_drag_handle()

    def changed(self) -> None:
        new_text = self.text_var.get()
        changed = self.task.text != new_text
        self.task.text = new_text
        if not self.important:
            new_duration = self.duration_var.get()
            changed = changed or self.task.duration != new_duration
            self.task.duration = new_duration
            self.update_drag_handle()
        if changed:
            self.app.touch_item(self.task)
        self.app.schedule_save()
        if self.important:
            self.app.calendar_changed()

    def toggle(self) -> None:
        self.task.completed = not self.task.completed
        if not self.important:
            self.task.completed_on = date.today().isoformat() if self.task.completed else None
        self.app.touch_item(self.task)
        self.done_var.set(self.task.completed)
        self.apply_style()
        self.app.schedule_save()
        if self.important:
            self.app.calendar_changed()

    def apply_style(self) -> None:
        chosen = self.app.strike_font if self.task.completed else self.app.normal_font
        small = self.app.small_strike_font if self.task.completed else self.app.small_font
        color = MUTED if self.task.completed else TEXT
        self.text_entry.configure(font=chosen, fg=color)
        self.duration_entry.configure(font=small, fg=color)
        self.number.configure(fg=color)
        self.check.configure(
            text="✓" if self.task.completed else "",
            bg=ACCENT if self.task.completed else PAPER_LIGHT,
            highlightbackground=ACCENT if self.task.completed else BORDER,
        )

    def on_enter(self, _event=None):
        self.changed()
        if self.index == len(self.app.rows) - 1:
            self.app.add_task(focus=True)
        else:
            self.app.rows[self.index + 1].text_entry.focus_set()
        return "break"

    def on_blur(self) -> None:
        self.changed()
        if self.important and not self.task.text.strip():
            self.app.root.after(50, lambda: self.app.delete_important_event(self.task.id))
        else:
            self.app.root.after(50, self.app.cleanup_blank_rows)

    def show_delete(self, _event=None) -> None:
        self.delete_button.configure(text="×")

    def schedule_hide_delete(self, _event=None) -> None:
        self.app.root.after(30, self._hide_delete_if_outside)

    def _hide_delete_if_outside(self) -> None:
        try:
            x, y = self.frame.winfo_pointerxy()
            widget = self.frame.winfo_containing(x, y)
            while widget is not None:
                if widget == self.frame:
                    return
                widget = widget.master
            self.delete_button.configure(text="")
        except tk.TclError:
            pass

    def update_drag_handle(self) -> None:
        draggable = not self.important and not task_is_blank(self.task)
        self.drag_handle.configure(
            text="≡" if draggable else "",
            cursor="fleur" if draggable else "arrow",
        )

    def start_task_drag(self, event):
        if self.important or task_is_blank(self.task):
            return "break"
        self.app.start_task_drag(self, event)
        return "break"

    def destroy(self) -> None:
        self.frame.destroy()


class StickyTodoApp:
    def __init__(self, root: tk.Tk, store: DataStore):
        self.root, self.store = root, store
        self.data = store.load()
        self.rows: list[TaskRow] = []
        self.selected_row: TaskRow | None = None
        self.save_job = None
        self.drag_origin = None
        self.resize_origin = None
        self.window_animation_job = None
        self.window_animation_target: tuple[int, int, int, int] | None = None
        self.window_animation_serial = 0
        self.dragged_task_row: TaskRow | None = None
        self.drag_target_row: TaskRow | None = None
        self.drag_insert_after = False
        self.dock_work_area: tuple[int, int, int, int] | None = None
        self.dock_bounds_target: tuple[int, int, int, int] | None = None
        self.status_job = None
        self.midnight_job = None
        self.native_style_job = None
        self.calendar_popup: CalendarPopup | None = None
        self.appearance_dialog: AppearanceDialog | None = None
        self.sync_dialog: SyncSettingsDialog | None = None
        self.weight_dialog: WeightDialog | None = None
        self.plan_dialog: PlanDialog | None = None
        self.history_dialog: HistoryDialog | None = None
        self.sync_job = None
        self.sync_running = False
        self.sync_pending = False
        self.sync_closing = False
        self.sync_status = "idle"
        self.sync_generation = 0
        self.sync_results: queue.Queue = queue.Queue()
        self.sync_poll_job = None
        self.current_date = date.today()
        self.events = self._parse_events(self.data.get("important_events", []))
        self.daily_templates = self._parse_daily_templates(
            self.data.get("daily_templates", [])
        )
        self.daily_records = self._parse_daily_records(
            self.data.get("daily_records", [])
        )
        self.weight_history = self._parse_weight_history(
            self.data.get("weight_history", [])
        )
        self.health_profile = self.data.get("health_profile", {})
        self.active_tab = str(self.data["settings"].get("active_tab", "todo"))
        self.dismissed_alert_dates = {
            str(value) for value in self.data.get("dismissed_alert_dates", [])
        }
        self.dock_edge = self.data["window"].get("dock_edge")
        self.is_docked = bool(self.data["window"].get("is_docked"))
        self.wayland_mode = is_wayland()
        self.theme_name = apply_theme_palette(
            str(self.data["settings"].get("theme", "奶油黄"))
        )
        requested_font = str(
            self.data["settings"].get("font_family", default_font_family())
        )
        self.font_family = choose_font_family(requested_font, tkfont.families(self.root))
        self.data["settings"]["font_family"] = self.font_family
        self.normal_font = tkfont.Font(family=self.font_family, size=11)
        self.small_font = tkfont.Font(family=self.font_family, size=9)
        self.strike_font = tkfont.Font(family=self.font_family, size=11, overstrike=1)
        self.small_strike_font = tkfont.Font(
            family=self.font_family, size=9, overstrike=1
        )
        self.top_var = tk.BooleanVar(value=bool(self.data["settings"]["always_on_top"]))
        self.auto_var = tk.BooleanVar(value=bool(self.data["settings"]["autostart"]))
        self.ensure_daily_record(self.current_date)
        self._configure_window()
        self._build_ui()
        self._load_rows()
        self._initialize_autostart()
        self.refresh_date_state(force=True)
        self._schedule_midnight_refresh()
        self.root.bind("<FocusIn>", self._on_focus_in)
        self.root.bind("<B1-Motion>", self.drag_task, add="+")
        self.root.bind("<ButtonRelease-1>", self.end_task_drag, add="+")
        self.root.bind("<ButtonRelease-1>", self.end_drag, add="+")
        if self.is_docked and self.dock_edge in ("left", "right"):
            self.root.after_idle(lambda: self.dock(self.dock_edge, remember=False))
        self._update_sync_indicator()
        if self.sync_enabled:
            self.root.after(1200, self.request_sync)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def _parse_events(raw_events: list) -> list[ImportantEvent]:
        parsed = []
        for raw in raw_events:
            try:
                event_date = str(raw.get("date", ""))
                date.fromisoformat(event_date)
                text = str(raw.get("text", "")).strip()
                if text:
                    parsed.append(
                        ImportantEvent(
                            id=str(raw.get("id") or uuid.uuid4().hex),
                            date=event_date,
                            text=text,
                            completed=bool(raw.get("completed", False)),
                            updated_at=str(raw.get("updated_at", "")),
                            updated_by=str(raw.get("updated_by", "")),
                        )
                    )
            except (AttributeError, TypeError, ValueError):
                continue
        return parsed

    @staticmethod
    def _parse_daily_templates(raw_items: list) -> list[DailyTemplate]:
        parsed = []
        for raw in raw_items:
            try:
                weekdays = sorted({
                    int(value) for value in raw.get("weekdays", [])
                    if 0 <= int(value) <= 6
                })
                parsed.append(DailyTemplate(
                    id=str(raw.get("id") or uuid.uuid4().hex),
                    title=str(raw.get("title") or "每日任务"),
                    category=str(raw.get("category") or "custom"),
                    weekdays=weekdays,
                    target_rounds=max(1, int(raw.get("target_rounds", 1))),
                    active=bool(raw.get("active", True)),
                    updated_at=str(raw.get("updated_at", "")),
                    updated_by=str(raw.get("updated_by", "")),
                ))
            except (AttributeError, TypeError, ValueError):
                continue
        return parsed

    @staticmethod
    def _parse_daily_records(raw_items: list) -> list[DailyRecord]:
        parsed = []
        for raw in raw_items:
            try:
                record_date = str(raw.get("date", ""))
                date.fromisoformat(record_date)
                parsed.append(DailyRecord(
                    id=str(raw.get("id") or uuid.uuid4().hex),
                    template_id=str(raw.get("template_id", "")),
                    date=record_date,
                    target_rounds=max(0, int(raw.get("target_rounds", 0))),
                    completed_rounds=max(0, int(raw.get("completed_rounds", 0))),
                    completed=bool(raw.get("completed", False)),
                    effort=str(raw.get("effort", "")),
                    discomfort=bool(raw.get("discomfort", False)),
                    updated_at=str(raw.get("updated_at", "")),
                    updated_by=str(raw.get("updated_by", "")),
                ))
            except (AttributeError, TypeError, ValueError):
                continue
        return parsed

    @staticmethod
    def _parse_weight_history(raw_items: list) -> list[WeightEntry]:
        parsed = []
        for raw in raw_items:
            try:
                entry_date = str(raw.get("date", ""))
                date.fromisoformat(entry_date)
                kg = float(raw.get("kg"))
                if kg <= 0:
                    continue
                parsed.append(WeightEntry(
                    id=str(raw.get("id") or f"weight:{entry_date}"),
                    date=entry_date,
                    kg=kg,
                    updated_at=str(raw.get("updated_at", "")),
                    updated_by=str(raw.get("updated_by", "")),
                ))
            except (AttributeError, TypeError, ValueError):
                continue
        return sorted(parsed, key=lambda item: item.date)

    def _configure_window(self) -> None:
        self.root.title(APP_TITLE)
        self.root.overrideredirect(True)
        self.root.minsize(MIN_W, MIN_H)
        self.root.configure(bg=BORDER)
        set_window_topmost(self.root, self.top_var.get())
        w = max(MIN_W, int(self.data["window"].get("width") or DEFAULT_W))
        h = max(MIN_H, int(self.data["window"].get("height") or DEFAULT_H))
        x, y = self.data["window"].get("x"), self.data["window"].get("y")
        if x is None or y is None:
            sw = self.root.winfo_screenwidth()
            x, y = sw - w - 40, 70
        x, y = int(x), int(y)
        area = work_area_for_point(x + w // 2, y + h // 2)
        x, y, w, h = clamp_window_to_work_area(x, y, w, h, area)
        set_native_window_bounds(self.root, w, h, x, y)
        self.native_style_job = self.root.after_idle(self._enable_native_style)

    def _enable_native_style(self) -> None:
        self.native_style_job = None
        enable_native_window_style(self.root)

    def _build_ui(self) -> None:
        self.full_view = tk.Frame(self.root, bg=PAPER, bd=0)
        self.full_view.pack(fill="both", expand=True, padx=1, pady=1)
        header = tk.Frame(self.full_view, bg=PAPER_DEEP, height=58)
        header.pack(fill="x")
        header.pack_propagate(False)
        header.bind("<ButtonPress-1>", self.start_drag)
        header.bind("<B1-Motion>", self.drag)
        header.bind("<ButtonRelease-1>", self.end_drag)
        header.bind("<Button-3>", self.show_menu)
        self.title_label = tk.Label(
            header, text="今日待办", bg=PAPER_DEEP, fg=TEXT,
            font=(self.font_family, 14, "bold"),
        )
        self.title_label.pack(side="left", padx=(18, 0), pady=(2, 0))
        self.title_label.bind("<ButtonPress-1>", self.start_drag)
        self.title_label.bind("<B1-Motion>", self.drag)
        self.title_label.bind("<ButtonRelease-1>", self.end_drag)
        self.title_label.bind("<Button-3>", self.show_menu)
        self.date_var = tk.StringVar(value=format_date_cn(self.current_date))
        self.date_button = tk.Button(
            header, textvariable=self.date_var, bg=PAPER_DEEP, fg=MUTED,
            activebackground=HEADER_HOVER, activeforeground=TEXT,
            font=(self.font_family, 9), relief="flat", bd=0,
            cursor="hand2", padx=5, command=self.toggle_calendar,
        )
        self.date_button.pack(side="left", padx=(7, 0), pady=(3, 0))
        self.sync_button = tk.Button(
            header, text="☁", bg=PAPER_DEEP, fg=MUTED,
            activebackground=HEADER_HOVER, activeforeground=ACCENT,
            font=("Segoe UI Symbol", 11), relief="flat", bd=0,
            cursor="hand2", padx=4, command=lambda: self.request_sync(manual=True),
        )
        self.sync_button.pack(side="left", padx=(3, 0), pady=(3, 0))
        self.sync_button.bind(
            "<Enter>", lambda _e: self.show_status(
                getattr(self.sync_button, "tooltip_text", "同步")
            )
        )
        self.alert_button = tk.Button(
            header, text="!", bg=ACCENT, fg="white", activebackground="#B94F3B",
            activeforeground="white", font=("Segoe UI", 10, "bold"), relief="flat",
            bd=0, width=2, cursor="hand2", command=self.dismiss_today_alert,
        )
        close = tk.Button(
            header, text="×", bg=PAPER_DEEP, fg=MUTED, font=("Segoe UI", 14),
            cursor="hand2", relief="flat", bd=0, padx=8,
            activebackground=HEADER_HOVER, activeforeground=ACCENT, command=self.close,
        )
        close.pack(side="right", padx=(0, 7))
        self.dock_button = tk.Button(
            header, text="◀", bg=PAPER_DEEP, fg=MUTED, font=("Segoe UI", 10),
            cursor="hand2", relief="flat", bd=0, padx=7,
            activebackground=HEADER_HOVER, command=self.collapse_to_edge,
        )
        self.dock_button.pack(side="right")
        pin_canvas = tk.Canvas(header, width=22, height=28, bg=PAPER_DEEP, highlightthickness=0)
        pin_canvas.pack(side="right", padx=(0, 3))
        pin_canvas.create_line(11, 13, 9, 24, fill=MUTED, width=1)
        pin_canvas.create_oval(6, 4, 17, 15, fill=ACCENT, outline="")
        pin_canvas.bind("<ButtonPress-1>", self.start_drag)
        pin_canvas.bind("<B1-Motion>", self.drag)
        pin_canvas.bind("<ButtonRelease-1>", self.end_drag)

        self.status_var = tk.StringVar(value="")
        self.status_label = tk.Label(
            self.full_view, textvariable=self.status_var, bg=STATUS_BG, fg=STATUS_FG,
            font=self.small_font, anchor="w", padx=14, pady=4,
        )

        self.tab_bar = tk.Frame(self.full_view, bg=PAPER_DEEP, height=32)
        self.tab_bar.pack(fill="x")
        self.tab_bar.pack_propagate(False)
        self.todo_tab_button = tk.Button(
            self.tab_bar, text="今日待办", command=lambda: self.switch_tab("todo"),
            relief="flat", bd=0, bg=PAPER_DEEP, fg=TEXT, cursor="hand2",
            activebackground=HEADER_HOVER, font=self.small_font, padx=16,
        )
        self.todo_tab_button.pack(side="left", fill="y", padx=(12, 0))
        self.daily_tab_button = tk.Button(
            self.tab_bar, text="每日任务", command=lambda: self.switch_tab("daily"),
            relief="flat", bd=0, bg=PAPER_DEEP, fg=MUTED, cursor="hand2",
            activebackground=HEADER_HOVER, font=self.small_font, padx=16,
        )
        self.daily_tab_button.pack(side="left", fill="y")

        self.todo_view = tk.Frame(self.full_view, bg=PAPER)
        self.todo_view.pack(fill="both", expand=True)

        labels = tk.Frame(self.todo_view, bg=PAPER)
        labels.pack(fill="x", padx=(16, 14), pady=(10, 2))
        labels.columnconfigure(2, weight=1)
        tk.Label(labels, text="", width=2, bg=PAPER).grid(row=0, column=0, padx=(0, 1))
        tk.Label(labels, text="", width=3, bg=PAPER).grid(row=0, column=1, padx=(0, 4))
        tk.Label(
            labels, text="任务", bg=PAPER, fg=MUTED, font=self.small_font, anchor="w",
        ).grid(row=0, column=2, sticky="w", padx=(0, 8))
        tk.Label(
            labels, text="预计耗时", width=8, bg=PAPER, fg=MUTED,
            font=self.small_font,
        ).grid(row=0, column=3, padx=(0, 8))
        self.complete_header_cell = tk.Frame(
            labels, width=COMPLETE_COLUMN_WIDTH, height=23, bg=PAPER,
        )
        self.complete_header_cell.grid(row=0, column=4)
        self.complete_header_cell.grid_propagate(False)
        self.complete_header = tk.Label(
            self.complete_header_cell, text="完成", bg=PAPER, fg=MUTED,
            font=self.small_font,
        )
        self.complete_header.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(
            labels, text="", width=2, bg=PAPER, font=("Segoe UI", 11),
        ).grid(
            row=0, column=5, padx=(4, 0)
        )

        body_wrap = tk.Frame(self.todo_view, bg=PAPER)
        body_wrap.pack(fill="both", expand=True, padx=(16, 14), pady=(2, 18))
        self.canvas = tk.Canvas(body_wrap, bg=PAPER, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(body_wrap, orient="vertical", command=self.canvas.yview)
        self.scrollbar = scrollbar
        self.canvas.configure(yscrollcommand=self._set_scrollbar)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.rows_frame = tk.Frame(self.canvas, bg=PAPER)
        self.canvas_window = self.canvas.create_window(
            (0, 0), window=self.rows_frame, anchor="nw"
        )
        self.rows_frame.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self.canvas_window, width=e.width),
        )
        self.canvas.bind_all(
            "<MouseWheel>",
            lambda e: self.canvas.yview_scroll(int(-e.delta / 120), "units"),
        )
        for widget in (self.root, self.full_view, body_wrap, self.canvas, self.rows_frame):
            widget.bind("<Button-3>", self.show_menu)

        self._build_daily_view()
        self.switch_tab(self.active_tab, save=False)

        curl = tk.Canvas(self.full_view, width=42, height=28, bg=PAPER, highlightthickness=0)
        curl.place(x=0, rely=1.0, anchor="sw")
        curl.create_polygon(0, 4, 42, 28, 0, 28, fill=PAPER_DEEP, outline="")
        curl.create_arc(-25, -20, 43, 48, start=270, extent=70, fill=PAPER_LIGHT, outline="")

        self.grip = tk.Canvas(self.full_view, width=18, height=18, bg=PAPER, highlightthickness=0)
        self.grip.place(relx=1.0, rely=1.0, anchor="se")
        for offset in (4, 8, 12):
            self.grip.create_line(18 - offset, 17, 17, 18 - offset, fill=BORDER)
        self.grip.bind("<ButtonPress-1>", self.start_resize)
        self.grip.bind("<B1-Motion>", self.resize)
        self.grip.configure(cursor="size_nw_se")

        self.dock_view = tk.Frame(self.root, bg=PAPER_DEEP, bd=0, cursor="hand2")
        self.dock_icon = tk.Label(
            self.dock_view, text="✓\n待\n办", bg=PAPER_DEEP, fg=TEXT,
            font=(self.font_family, 10, "bold"), cursor="hand2",
        )
        self.dock_icon.pack(fill="both", expand=True, pady=10)
        self.dock_alert = tk.Button(
            self.dock_view, text="!", bg=ACCENT, fg="white",
            activebackground="#B94F3B", activeforeground="white",
            font=("Segoe UI", 10, "bold"), relief="flat", bd=0,
            width=2, cursor="hand2", command=self.dismiss_today_alert,
        )
        self.dock_arrow = tk.Label(
            self.dock_view, text="›", bg=PAPER_DEEP, fg=ACCENT,
            font=("Segoe UI", 17, "bold"), cursor="hand2",
        )
        self.dock_arrow.pack(pady=(0, 8))
        for widget in (self.dock_view, self.dock_icon, self.dock_arrow):
            widget.bind("<Button-1>", lambda _e: self.expand_from_edge())
            widget.bind("<Button-3>", self.show_menu)

        self.menu = tk.Menu(self.root, tearoff=False, font=self.small_font)
        self.menu.add_checkbutton(
            label="始终置顶", variable=self.top_var, command=self.toggle_topmost
        )
        self.menu.add_checkbutton(
            label="开机自启动", variable=self.auto_var, command=self.toggle_autostart
        )
        self.menu.add_separator()
        self.menu.add_command(label="新增任务", command=lambda: self.add_task(True))
        self.menu.add_command(label="删除当前任务", command=self.delete_selected)
        self.menu.add_command(label="隐藏到屏幕边缘", command=self.collapse_to_edge)
        self.menu.add_command(label="外观设置…", command=self.open_appearance_settings)
        self.menu.add_command(label="导入数据…", command=self.import_data)
        self.menu.add_separator()
        self.menu.add_command(label="立即同步", command=lambda: self.request_sync(manual=True))
        self.menu.add_command(label="同步设置…", command=self.open_sync_settings)
        self.menu.add_separator()
        self.menu.add_command(label="退出", command=self.close)

    def _build_daily_view(self) -> None:
        self.daily_view = tk.Frame(self.full_view, bg=PAPER)
        inner = tk.Frame(self.daily_view, bg=PAPER)
        inner.pack(fill="both", expand=True, padx=18, pady=(10, 18))

        profile = tk.Frame(
            inner, bg=PAPER_LIGHT, highlightthickness=1, highlightbackground=BORDER,
            padx=12, pady=8,
        )
        profile.pack(fill="x")
        weight_info = tk.Frame(profile, bg=PAPER_LIGHT)
        weight_info.pack(side="left", fill="x", expand=True)
        self.weight_summary = tk.Label(
            weight_info, text="尚未记录体重", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.font_family, 10, "bold"), anchor="w",
        )
        self.weight_summary.pack(fill="x")
        self.weight_trend = tk.Label(
            weight_info, text="", bg=PAPER_LIGHT, fg=MUTED,
            font=self.small_font, anchor="w",
        )
        tk.Button(
            profile, text="记录体重", command=self.open_weight_dialog,
            relief="flat", bd=0, bg=PAPER_DEEP, fg=TEXT,
            activebackground=HEADER_HOVER, font=self.small_font, cursor="hand2",
            padx=9, pady=4,
        ).pack(side="right")
        self.weight_progress_canvas = tk.Canvas(
            inner, height=6, bg=PAPER, highlightthickness=0,
        )
        self.weight_progress_canvas.pack(fill="x", pady=(5, 8))

        exercise = tk.Frame(
            inner, bg=PAPER_LIGHT, highlightthickness=1, highlightbackground=BORDER,
            padx=12, pady=8,
        )
        exercise.pack(fill="x")
        self.exercise_title = tk.Label(
            exercise, text="爬楼运动", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.font_family, 11, "bold"), anchor="w",
        )
        self.exercise_title.pack(fill="x")
        self.exercise_goal = tk.Label(
            exercise, text="", bg=PAPER_LIGHT, fg=MUTED,
            font=self.small_font, anchor="w",
        )
        self.exercise_goal.pack(fill="x", pady=(2, 5))
        counter = tk.Frame(exercise, bg=PAPER_LIGHT)
        counter.pack(fill="x")
        self.round_minus = tk.Button(
            counter, text="－", command=lambda: self.change_daily_rounds(-1),
            relief="flat", bd=0, bg=PAPER_DEEP, fg=TEXT, width=3,
            activebackground=HEADER_HOVER, font=self.normal_font, cursor="hand2",
        )
        self.round_minus.pack(side="left")
        self.round_count = tk.Label(
            counter, text="0 / 3 趟", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.font_family, 12, "bold"), width=10,
        )
        self.round_count.pack(side="left", padx=6)
        self.round_plus = tk.Button(
            counter, text="＋", command=lambda: self.change_daily_rounds(1),
            relief="flat", bd=0, bg=ACCENT, fg="white", width=3,
            activebackground=HEADER_HOVER, font=self.normal_font, cursor="hand2",
        )
        self.round_plus.pack(side="left")
        self.step_count = tk.Label(
            counter, text="0级", bg=PAPER_LIGHT, fg=MUTED,
            font=self.small_font, anchor="e",
        )
        self.step_count.pack(side="right")

        self.effort_frame = tk.Frame(exercise, bg=PAPER_LIGHT)
        tk.Label(
            self.effort_frame, text="完成感受", bg=PAPER_LIGHT, fg=MUTED,
            font=self.small_font,
        ).pack(side="left", padx=(0, 5))
        self.effort_buttons = {}
        for effort in ("轻松", "适中", "吃力"):
            button = tk.Button(
                self.effort_frame, text=effort,
                command=lambda value=effort: self.set_daily_effort(value),
                relief="flat", bd=0, bg=PAPER, fg=TEXT,
                activebackground=HEADER_HOVER, font=self.small_font,
                cursor="hand2", padx=6, pady=2,
            )
            button.pack(side="left", padx=2)
            self.effort_buttons[effort] = button
        self.discomfort_var = tk.BooleanVar(value=False)
        self.discomfort_check = tk.Checkbutton(
            self.effort_frame, text="有疼痛或不适", variable=self.discomfort_var,
            command=lambda: self.set_daily_discomfort(self.discomfort_var.get()),
            bg=PAPER_LIGHT, fg=ACCENT, activebackground=PAPER_LIGHT,
            selectcolor=PAPER, font=self.small_font,
        )
        self.discomfort_check.pack(side="right")

        self.suggestion_frame = tk.Frame(inner, bg=STATUS_BG, padx=10, pady=5)
        self.suggestion_label = tk.Label(
            self.suggestion_frame, text="", bg=STATUS_BG, fg=STATUS_FG,
            font=self.small_font, anchor="w",
        )
        self.suggestion_label.pack(side="left", fill="x", expand=True)
        tk.Button(
            self.suggestion_frame, text="接受", command=self.accept_weekly_suggestion,
            relief="flat", bd=0, bg=ACCENT, fg="white", font=self.small_font,
            cursor="hand2", padx=7,
        ).pack(side="right")
        tk.Button(
            self.suggestion_frame, text="忽略", command=self.ignore_weekly_suggestion,
            relief="flat", bd=0, bg=STATUS_BG, fg=STATUS_FG, font=self.small_font,
            cursor="hand2", padx=7,
        ).pack(side="right")

        actions = tk.Frame(inner, bg=PAPER)
        actions.pack(fill="x", pady=(7, 0))
        tk.Button(
            actions, text="调整计划", command=self.open_plan_dialog,
            relief="flat", bd=0, bg=PAPER, fg=ACCENT,
            activebackground=HEADER_HOVER, font=self.small_font, cursor="hand2",
        ).pack(side="left")
        tk.Button(
            actions, text="查看历史", command=self.open_history_dialog,
            relief="flat", bd=0, bg=PAPER, fg=MUTED,
            activebackground=HEADER_HOVER, font=self.small_font, cursor="hand2",
        ).pack(side="right")
        self.refresh_daily_view()

    def switch_tab(self, tab: str, save: bool = True) -> None:
        tab = "daily" if tab == "daily" else "todo"
        self.active_tab = tab
        self.todo_view.pack_forget()
        self.daily_view.pack_forget()
        if tab == "daily":
            self.daily_view.pack(fill="both", expand=True)
            self.title_label.configure(text="每日任务")
        else:
            self.todo_view.pack(fill="both", expand=True)
            self.title_label.configure(text="今日待办")
        self.todo_tab_button.configure(
            bg=HEADER_HOVER if tab == "todo" else PAPER_DEEP,
            fg=TEXT if tab == "todo" else MUTED,
        )
        self.daily_tab_button.configure(
            bg=HEADER_HOVER if tab == "daily" else PAPER_DEEP,
            fg=TEXT if tab == "daily" else MUTED,
        )
        if save:
            self.schedule_save()

    def current_week_suggestion(self) -> tuple[str, int, str, str] | None:
        template = self.stair_template
        if not template:
            return None
        start, _end = previous_week_bounds(self.current_date)
        week_key = start.isoformat()
        reviewed = self.health_profile.setdefault("reviewed_weeks", {})
        if week_key in reviewed:
            return None
        result = weekly_stair_recommendation(self.daily_records, template, self.current_date)
        return (*result, week_key) if result else None

    def accept_weekly_suggestion(self) -> None:
        suggestion = self.current_week_suggestion()
        template = self.stair_template
        if not suggestion or not template:
            return
        _action, target, _reason, week_key = suggestion
        self.update_stair_plan(
            target, template.weekdays,
            int(self.health_profile.get("floors", 5)),
            int(self.health_profile.get("steps_per_floor", 12)),
        )
        self.health_profile.setdefault("reviewed_weeks", {})[week_key] = "accepted"
        self.touch_profile()
        self.refresh_daily_view()
        self.schedule_save()

    def ignore_weekly_suggestion(self) -> None:
        suggestion = self.current_week_suggestion()
        if not suggestion:
            return
        week_key = suggestion[3]
        self.health_profile.setdefault("reviewed_weeks", {})[week_key] = "ignored"
        self.touch_profile()
        self.refresh_daily_view()
        self.schedule_save()

    def refresh_daily_view(self) -> None:
        if not hasattr(self, "daily_view"):
            return
        unit = str(self.health_profile.get("unit", "公斤"))
        start = self.health_profile.get("start_kg")
        current = self.health_profile.get("current_kg")
        goal = self.health_profile.get("goal_kg")
        if current is None or goal is None:
            self.weight_summary.configure(text="尚未记录体重 · 点击右侧开始")
            self.weight_trend.pack_forget()
            progress = 0.0
        else:
            current_display = kg_to_display(float(current), unit)
            goal_display = kg_to_display(float(goal), unit)
            progress = weight_goal_progress(
                float(start) if start is not None else None, float(current), float(goal)
            )
            self.weight_summary.configure(
                text=f"当前 {current_display:.1f}{unit}  →  目标 {goal_display:.1f}{unit}  ·  {progress:.0%}"
            )
            earlier = [item for item in self.weight_history if item.date < self.current_date.isoformat()]
            if earlier:
                previous = max(earlier, key=lambda item: item.date)
                delta = kg_to_display(float(current) - previous.kg, unit)
                direction = "下降" if delta < 0 else "上升" if delta > 0 else "持平"
                detail = f"{abs(delta):.1f}{unit}" if delta else ""
                self.weight_trend.configure(text=f"较上次{direction}{detail}")
                if not self.weight_trend.winfo_ismapped():
                    self.weight_trend.pack(fill="x", pady=(2, 0))
            else:
                self.weight_trend.pack_forget()
        self.weight_progress_canvas.delete("all")
        width = max(100, self.weight_progress_canvas.winfo_width() or 340)
        self.weight_progress_canvas.create_rectangle(0, 1, width, 5, fill=BORDER, outline="")
        self.weight_progress_canvas.create_rectangle(
            0, 1, round(width * progress), 5, fill=ACCENT, outline=""
        )

        record = self.current_daily_record
        template = self.stair_template
        floors = int(self.health_profile.get("floors", 5))
        per_floor = int(self.health_profile.get("steps_per_floor", 12))
        if not record or not template:
            return
        if record.target_rounds <= 0:
            self.exercise_title.configure(text="今天是恢复日")
            self.exercise_goal.configure(text="不安排强制爬楼，可以轻松走动或休息")
            self.round_count.configure(text="恢复")
            self.step_count.configure(text="0级")
            self.round_minus.configure(state="disabled")
            self.round_plus.configure(state="disabled")
            self.effort_frame.pack_forget()
        else:
            target_steps = steps_for_rounds(record.target_rounds, floors, per_floor)
            completed_steps = steps_for_rounds(record.completed_rounds, floors, per_floor)
            status = " · 已完成" if record.completed else ""
            self.exercise_title.configure(text=f"爬楼运动{status}")
            self.exercise_goal.configure(
                text=f"今日目标 {record.target_rounds}趟 / {target_steps}级向上台阶 · "
                     f"每趟{floors}层{floors * per_floor}级"
            )
            self.round_count.configure(
                text=f"{record.completed_rounds} / {record.target_rounds} 趟"
            )
            self.step_count.configure(text=f"已完成 {completed_steps}级")
            self.round_minus.configure(state="normal")
            self.round_plus.configure(state="normal")
            self.discomfort_var.set(record.discomfort)
            if not self.effort_frame.winfo_ismapped():
                self.effort_frame.pack(fill="x", pady=(6, 0))
            for value, button in self.effort_buttons.items():
                button.configure(
                    bg=ACCENT if value == record.effort else PAPER,
                    fg="white" if value == record.effort else TEXT,
                    state="normal" if record.completed else "disabled",
                )

        suggestion = self.current_week_suggestion()
        if suggestion:
            action, target, reason, _week = suggestion
            verb = "增加到" if action == "increase" else "减少到" if action == "reduce" else "保持"
            self.suggestion_label.configure(text=f"周建议：{reason}，{verb}{target}趟")
            if not self.suggestion_frame.winfo_ismapped():
                self.suggestion_frame.pack(fill="x", pady=(7, 0), before=self.suggestion_frame.master.winfo_children()[-1])
        else:
            self.suggestion_frame.pack_forget()

    def _set_scrollbar(self, first: str, last: str) -> None:
        first_f, last_f = float(first), float(last)
        self.scrollbar.set(first, last)
        if first_f <= 0.0 and last_f >= 1.0:
            self.scrollbar.pack_forget()
        elif not self.scrollbar.winfo_ismapped():
            self.scrollbar.pack(side="right", fill="y")

    def show_status(self, text: str) -> None:
        self.status_var.set(text)
        if not self.status_label.winfo_ismapped():
            self.status_label.pack(fill="x", after=self.full_view.winfo_children()[0])
        if self.status_job:
            self.root.after_cancel(self.status_job)
        self.status_job = self.root.after(4500, self.status_label.pack_forget)

    @property
    def sync_config(self) -> dict:
        return self.data.setdefault(
            "sync",
            {
                "enabled": False, "folder": "", "device_id": uuid.uuid4().hex,
                "last_success_at": None,
                "tombstones": {
                    "tasks": {}, "important_events": {}, "daily_templates": {},
                    "daily_records": {}, "weight_history": {},
                },
            },
        )

    @property
    def sync_enabled(self) -> bool:
        return bool(self.sync_config.get("enabled") and self.sync_config.get("folder"))

    @property
    def device_id(self) -> str:
        value = str(self.sync_config.get("device_id") or uuid.uuid4().hex)
        self.sync_config["device_id"] = value
        return value

    def touch_item(
        self, item: Task | ImportantEvent | DailyTemplate | DailyRecord | WeightEntry
    ) -> None:
        item.updated_at = utc_now()
        item.updated_by = self.device_id

    def touch_profile(self) -> None:
        self.health_profile["updated_at"] = utc_now()
        self.health_profile["updated_by"] = self.device_id

    @property
    def stair_template(self) -> DailyTemplate | None:
        return next(
            (item for item in self.daily_templates if item.category == "stairs" and item.active),
            None,
        )

    def ensure_daily_record(self, value: date) -> DailyRecord | None:
        template = self.stair_template
        if not template:
            return None
        key = value.isoformat()
        existing = next(
            (item for item in self.daily_records if item.template_id == template.id and item.date == key),
            None,
        )
        if existing:
            return existing
        target = template.target_rounds if value.weekday() in template.weekdays else 0
        record = DailyRecord(
            id=f"{template.id}:{key}", template_id=template.id, date=key,
            target_rounds=target, completed=(target == 0),
        )
        self.touch_item(record)
        self.daily_records.append(record)
        return record

    @property
    def current_daily_record(self) -> DailyRecord | None:
        return self.ensure_daily_record(self.current_date)

    def change_daily_rounds(self, delta: int) -> None:
        record = self.current_daily_record
        if not record or record.target_rounds <= 0:
            return
        record.completed_rounds = max(0, record.completed_rounds + int(delta))
        record.completed = record.completed_rounds >= record.target_rounds
        self.touch_item(record)
        self.refresh_daily_view()
        self.schedule_save()

    def set_daily_effort(self, effort: str) -> None:
        record = self.current_daily_record
        if not record or not record.completed or effort not in ("轻松", "适中", "吃力"):
            return
        record.effort = effort
        self.touch_item(record)
        self.refresh_daily_view()
        self.schedule_save()

    def set_daily_discomfort(self, value: bool) -> None:
        record = self.current_daily_record
        if not record:
            return
        record.discomfort = bool(value)
        self.touch_item(record)
        self.refresh_daily_view()
        self.schedule_save()
        if value:
            messagebox.showwarning(
                "请停止运动",
                "今天请停止继续增加运动量。若出现胸部不适、眩晕、异常气短、"
                "心跳异常或明显疼痛，请及时寻求专业医疗建议。",
                parent=self.root,
            )

    def save_weight(self, value: float, goal: float, unit: str) -> None:
        kg = display_to_kg(value, unit)
        goal_kg = display_to_kg(goal, unit)
        if not 20 <= kg <= 400 or not 20 <= goal_kg <= 400:
            raise ValueError("请输入合理的体重和目标体重")
        key = self.current_date.isoformat()
        entry = next((item for item in self.weight_history if item.date == key), None)
        if entry is None:
            entry = WeightEntry(id=f"weight:{key}", date=key, kg=round(kg, 3))
            self.weight_history.append(entry)
        else:
            entry.kg = round(kg, 3)
        self.touch_item(entry)
        if self.health_profile.get("start_kg") is None:
            self.health_profile["start_kg"] = round(kg, 3)
        self.health_profile["current_kg"] = round(kg, 3)
        self.health_profile["goal_kg"] = round(goal_kg, 3)
        self.health_profile["unit"] = unit
        self.touch_profile()
        self.weight_history.sort(key=lambda item: item.date)
        self.refresh_daily_view()
        self.schedule_save()

    def update_stair_plan(
        self, target_rounds: int, weekdays: list[int], floors: int, steps_per_floor: int
    ) -> None:
        template = self.stair_template
        if not template:
            return
        template.target_rounds = max(1, min(99, int(target_rounds)))
        template.weekdays = sorted({int(value) for value in weekdays if 0 <= int(value) <= 6})
        self.touch_item(template)
        self.health_profile["floors"] = max(1, min(100, int(floors)))
        self.health_profile["steps_per_floor"] = max(1, min(100, int(steps_per_floor)))
        self.touch_profile()
        record = self.current_daily_record
        if record and record.completed_rounds == 0:
            record.target_rounds = (
                template.target_rounds if self.current_date.weekday() in template.weekdays else 0
            )
            record.completed = record.target_rounds == 0
            self.touch_item(record)
        self.refresh_daily_view()
        self.schedule_save()

    def record_deletion(self, kind: str, item_id: str) -> None:
        tombstones = self.sync_config.setdefault(
            "tombstones", {"tasks": {}, "important_events": {}}
        )
        values = tombstones.setdefault(kind, {})
        values[str(item_id)] = make_tombstone(self.device_id)

    def _on_focus_in(self, event=None) -> None:
        if event is not None and event.widget is not self.root:
            return
        self.refresh_date_state()
        if self.sync_enabled:
            self.request_sync()

    def _update_sync_indicator(self) -> None:
        if not hasattr(self, "sync_button"):
            return
        if not self.sync_enabled:
            title = "同步已暂停" if self.sync_config.get("folder") else "同步未配置"
            color = MUTED
        elif self.sync_status in ("queued", "syncing"):
            color, title = ACCENT, "正在同步"
        elif self.sync_status == "error":
            color, title = "#C94444", "同步失败，点击重试"
        elif not self.sync_config.get("last_success_at"):
            color, title = ACCENT, "等待首次同步"
        else:
            color, title = TEXT, "已同步，点击立即同步"
        self.sync_button.configure(fg=color)
        self.sync_button.tooltip_text = title

    def open_sync_settings(self) -> None:
        if self.sync_dialog and self.sync_dialog.exists():
            self.sync_dialog.show()
            return
        self.sync_dialog = SyncSettingsDialog(self)

    def set_sync_configuration(self, folder: str, enabled: bool) -> None:
        folder = str(Path(folder).resolve()) if folder else ""
        changed_source = folder != str(self.sync_config.get("folder", ""))
        first_enable = enabled and not self.sync_enabled
        if enabled and not folder:
            raise ValueError("请先选择同步文件夹")
        if enabled and not Path(folder).is_dir():
            raise OSError(f"同步文件夹不可用：{folder}")
        if changed_source or first_enable:
            self.save()
            self.store.backup_for_sync()
        self.sync_config["folder"] = folder
        self.sync_config["enabled"] = bool(enabled)
        self.sync_generation += 1
        self.sync_status = "idle"
        self.save()
        self._update_sync_indicator()
        if self.sync_enabled:
            self.request_sync(manual=True)

    def disconnect_sync(self) -> None:
        self.sync_config["enabled"] = False
        self.sync_config["folder"] = ""
        self.sync_generation += 1
        self.sync_status = "idle"
        self.save()
        self._update_sync_indicator()

    def request_sync(self, manual: bool = False) -> None:
        if not self.sync_enabled:
            if manual:
                self.open_sync_settings()
            return
        if self.sync_running:
            self.sync_pending = True
            return
        if self.sync_job:
            try:
                self.root.after_cancel(self.sync_job)
            except tk.TclError:
                pass
        self.sync_status = "queued"
        self._update_sync_indicator()
        self.sync_job = self.root.after(0 if manual else 1200, self._start_sync)

    def _sync_snapshot(self) -> dict:
        snapshot = deepcopy(self.data)
        snapshot["tasks"] = [asdict(task) for task in self.tasks]
        snapshot["important_events"] = [asdict(event) for event in self.events]
        snapshot["daily_templates"] = [asdict(item) for item in self.daily_templates]
        snapshot["daily_records"] = [asdict(item) for item in self.daily_records]
        snapshot["weight_history"] = [asdict(item) for item in self.weight_history]
        snapshot["health_profile"] = deepcopy(self.health_profile)
        snapshot["dismissed_alert_dates"] = sorted(self.dismissed_alert_dates)
        return snapshot

    def _start_sync(self) -> None:
        self.sync_job = None
        if not self.sync_enabled or self.sync_running or self.sync_closing:
            return
        self.sync_running = True
        self.sync_status = "syncing"
        self._update_sync_indicator()
        folder = Path(str(self.sync_config["folder"]))
        device_id = self.device_id
        snapshot = self._sync_snapshot()
        generation = self.sync_generation

        def worker() -> None:
            try:
                result, warnings = SyncEngine(folder, device_id).sync(snapshot)
                error = None
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                result, warnings, error = None, [], str(exc)
            self.sync_results.put((result, warnings, error, generation))

        threading.Thread(target=worker, name="StickyTodoSync", daemon=True).start()
        self._poll_sync_result()

    def _poll_sync_result(self) -> None:
        self.sync_poll_job = None
        if self.sync_closing:
            return
        try:
            result, warnings, error, generation = self.sync_results.get_nowait()
        except queue.Empty:
            if self.sync_running:
                self.sync_poll_job = self.root.after(50, self._poll_sync_result)
            return
        self._finish_sync(result, warnings, error, generation)

    def _finish_sync(
        self, result: dict | None, warnings: list[str], error: str | None,
        generation: int,
    ) -> None:
        self.sync_running = False
        if self.sync_closing:
            return
        if generation != self.sync_generation or not self.sync_enabled:
            self.sync_pending = False
            self.sync_status = "idle"
            self._update_sync_indicator()
            if self.sync_enabled:
                self.request_sync()
            return
        if error:
            self.sync_status = "error"
            self._update_sync_indicator()
            self.show_status(f"同步失败：{error}")
        elif result is not None:
            before = json.dumps(
                {
                    "tasks": [asdict(task) for task in self.tasks if not task_is_blank(task)],
                    "events": [asdict(event) for event in self.events],
                    "daily_templates": [asdict(item) for item in self.daily_templates],
                    "daily_records": [asdict(item) for item in self.daily_records],
                    "weights": [asdict(item) for item in self.weight_history],
                    "health_profile": self.health_profile,
                    "dismissed": sorted(self.dismissed_alert_dates),
                }, ensure_ascii=False, sort_keys=True,
            )
            self.data["tasks"] = result["tasks"]
            self.data["important_events"] = result["important_events"]
            self.data["daily_templates"] = result["daily_templates"]
            self.data["daily_records"] = result["daily_records"]
            self.data["weight_history"] = result["weight_history"]
            self.data["health_profile"] = result["health_profile"]
            self.data["dismissed_alert_dates"] = result["dismissed_alert_dates"]
            self.sync_config["tombstones"] = result["tombstones"]
            self.sync_config["last_success_at"] = utc_now()
            self.events = self._parse_events(result["important_events"])
            self.daily_templates = self._parse_daily_templates(result["daily_templates"])
            self.daily_records = self._parse_daily_records(result["daily_records"])
            self.weight_history = self._parse_weight_history(result["weight_history"])
            self.health_profile = result["health_profile"]
            self.ensure_daily_record(self.current_date)
            self.dismissed_alert_dates = set(result["dismissed_alert_dates"])
            self._load_rows()
            if self.save_job:
                try:
                    self.root.after_cancel(self.save_job)
                except tk.TclError:
                    pass
                self.save_job = None
            after = json.dumps(
                {
                    "tasks": [asdict(task) for task in self.tasks if not task_is_blank(task)],
                    "events": [asdict(event) for event in self.events],
                    "daily_templates": [asdict(item) for item in self.daily_templates],
                    "daily_records": [asdict(item) for item in self.daily_records],
                    "weights": [asdict(item) for item in self.weight_history],
                    "health_profile": self.health_profile,
                    "dismissed": sorted(self.dismissed_alert_dates),
                }, ensure_ascii=False, sort_keys=True,
            )
            self.sync_status = "idle"
            self._update_sync_indicator()
            self.save(schedule_sync=False)
            self._update_alerts()
            self.refresh_daily_view()
            if self.calendar_popup and self.calendar_popup.exists():
                self.calendar_popup.refresh()
            message = "同步完成" if before == after else "已合并其他设备的更新"
            if warnings:
                message += f"；跳过 {len(warnings)} 个异常文件"
            self.show_status(message)
        if self.sync_pending:
            self.sync_pending = False
            self.request_sync()

    def _load_rows(self) -> None:
        tasks = []
        for i, raw in enumerate(self.data["tasks"]):
            try:
                tasks.append(
                    Task(
                        id=str(raw.get("id") or uuid.uuid4().hex),
                        order=i,
                        text=str(raw.get("text", "")),
                        duration=str(raw.get("duration", "")),
                        completed=bool(raw.get("completed", False)),
                        completed_on=(
                            str(raw.get("completed_on"))
                            if raw.get("completed_on")
                            else None
                        ),
                        updated_at=str(raw.get("updated_at", "")),
                        updated_by=str(raw.get("updated_by", "")),
                    )
                )
            except (TypeError, AttributeError):
                continue
        if not tasks:
            tasks = [Task.new(0)]
        while len(tasks) < 3:
            tasks.append(Task.new(len(tasks)))
        kept = purge_expired_completed_tasks(tasks, self.current_date)
        kept_ids = {task.id for task in kept}
        for task in tasks:
            if task.id not in kept_ids and not task_is_blank(task):
                self.record_deletion("tasks", task.id)
        self.tasks = normalize_task_order(kept)
        self.rebuild_rows()

    def rebuild_rows(self, focus_index: int | None = None) -> None:
        self.tasks = normalize_task_order(self.tasks)
        for row in self.rows:
            row.destroy()
        self.rows = []
        today_events = events_for_date(self.events, self.current_date)
        display_items: list[tuple[Task | ImportantEvent, bool]] = [
            (event, True) for event in today_events
        ] + [(task, False) for task in self.tasks]
        for i, (task, important) in enumerate(display_items):
            if not important:
                task.order = i - len(today_events)
            row = TaskRow(self, self.rows_frame, task, i, important=important)
            row.frame.pack(fill="x")
            self.rows.append(row)
        if focus_index is not None and self.rows:
            index = min(len(today_events) + focus_index, len(self.rows) - 1)
            self.root.after_idle(self.rows[index].text_entry.focus_set)
        self.schedule_save()

    def add_task(self, focus: bool = False) -> None:
        self.tasks.append(Task.new(len(self.tasks)))
        self.rebuild_rows(len(self.tasks) - 1 if focus else None)
        self.root.after_idle(lambda: self.canvas.yview_moveto(1.0))

    def select_row(self, row: TaskRow) -> None:
        self.selected_row = row

    def start_task_drag(self, row: TaskRow, _event=None) -> None:
        if row.important or task_is_blank(row.task):
            return
        self.dragged_task_row = row
        self.drag_target_row = row
        self.drag_insert_after = False
        row.frame.configure(highlightthickness=2, highlightbackground=ACCENT)
        row.drag_handle.configure(text="↕", fg=ACCENT)
        try:
            self.root.grab_set()
        except tk.TclError:
            pass

    def drag_task(self, event) -> None:
        if not self.dragged_task_row:
            return
        canvas_top = self.canvas.winfo_rooty()
        canvas_bottom = canvas_top + self.canvas.winfo_height()
        if event.y_root < canvas_top + 24:
            self.canvas.yview_scroll(-1, "units")
            self.root.update_idletasks()
        elif event.y_root > canvas_bottom - 24:
            self.canvas.yview_scroll(1, "units")
            self.root.update_idletasks()

        candidates = [
            row for row in self.rows
            if not row.important and not task_is_blank(row.task)
        ]
        if not candidates:
            return
        pointer_y = event.y_root
        target = candidates[-1]
        insert_after = True
        for row in candidates:
            top = row.frame.winfo_rooty()
            midpoint = top + row.frame.winfo_height() // 2
            if pointer_y < midpoint:
                target, insert_after = row, False
                break
            if pointer_y <= top + row.frame.winfo_height():
                target, insert_after = row, True
                break
        self._set_drag_target(target, insert_after)

    def _set_drag_target(self, row: TaskRow, insert_after: bool) -> None:
        previous = self.drag_target_row
        if previous and previous is not self.dragged_task_row and previous is not row:
            previous.frame.configure(highlightthickness=0)
            previous.update_drag_handle()
        self.drag_target_row = row
        self.drag_insert_after = insert_after
        if row is not self.dragged_task_row:
            row.frame.configure(highlightthickness=1, highlightbackground=ACCENT)
            row.drag_handle.configure(text="↓" if insert_after else "↑", fg=ACCENT)

    def end_task_drag(self, _event=None) -> None:
        dragged = self.dragged_task_row
        if not dragged:
            return
        target = self.drag_target_row
        old_order = [task.id for task in self.tasks]
        old_positions = {task.id: task.order for task in self.tasks}
        scroll_position = self.canvas.yview()[0] if self.canvas.winfo_exists() else 0.0
        if target:
            self.tasks = reorder_active_task(
                self.tasks, dragged.task.id, target.task.id, self.drag_insert_after
            )
        self._clear_task_drag()
        if [task.id for task in self.tasks] != old_order:
            for task in self.tasks:
                if old_positions.get(task.id) != task.order and not task_is_blank(task):
                    self.touch_item(task)
            self.rebuild_rows()
            self.root.after_idle(lambda: self.canvas.yview_moveto(scroll_position))
        else:
            self.schedule_save()

    def _clear_task_drag(self) -> None:
        for row in self.rows:
            row.frame.configure(highlightthickness=0)
            row.update_drag_handle()
            row.drag_handle.configure(fg=MUTED)
        self.dragged_task_row = None
        self.drag_target_row = None
        self.drag_insert_after = False
        try:
            self.root.grab_release()
        except tk.TclError:
            pass

    def delete_selected(self) -> None:
        if self.selected_row and self.selected_row in self.rows:
            self.delete_row(self.selected_row)

    def delete_row(self, row: TaskRow) -> None:
        if row not in self.rows:
            return
        if row.important:
            self.record_deletion("important_events", row.task.id)
            self.events = [event for event in self.events if event.id != row.task.id]
            focus_index = 0
        else:
            focus_index = next(
                (i for i, task in enumerate(self.tasks) if task.id == row.task.id), 0
            )
            if not task_is_blank(row.task) or row.task.updated_at:
                self.record_deletion("tasks", row.task.id)
            self.tasks = [task for task in self.tasks if task.id != row.task.id]
            self.tasks = normalize_task_order(self.tasks)
        self.selected_row = None
        self.rebuild_rows(min(focus_index, len(self.tasks) - 1))
        self.calendar_changed()

    def cleanup_blank_rows(self) -> None:
        focus = self.root.focus_get()
        kept = []
        for i, task in enumerate(self.tasks):
            row = next(
                (candidate for candidate in self.rows if not candidate.important and candidate.task.id == task.id),
                None,
            )
            is_focused = row and focus in (row.text_entry, row.duration_entry)
            is_last = i == len(self.tasks) - 1
            if (
                i < 3
                or task.text.strip()
                or task.duration.strip()
                or task.completed
                or is_focused
                or is_last
            ):
                kept.append(task)
        kept = normalize_task_order(kept)
        if [task.id for task in kept] != [task.id for task in self.tasks]:
            kept_ids = {task.id for task in kept}
            for task in self.tasks:
                if task.id not in kept_ids and task.updated_at:
                    self.record_deletion("tasks", task.id)
            self.tasks = kept
            self.rebuild_rows()

    def show_menu(self, event, row: TaskRow | None = None) -> None:
        if row:
            self.selected_row = row
        self.menu.entryconfigure("删除当前任务", state="normal" if self.selected_row else "disabled")
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def toggle_calendar(self) -> None:
        if self.calendar_popup and self.calendar_popup.exists():
            self.calendar_popup.close()
            return
        self.calendar_popup = CalendarPopup(self)

    def open_appearance_settings(self) -> None:
        if self.appearance_dialog and self.appearance_dialog.exists():
            self.appearance_dialog.show()
            return
        self.appearance_dialog = AppearanceDialog(self)

    def open_weight_dialog(self) -> None:
        if self.weight_dialog and self.weight_dialog.exists():
            self.weight_dialog.show()
            return
        self.weight_dialog = WeightDialog(self)

    def open_plan_dialog(self) -> None:
        if self.plan_dialog and self.plan_dialog.exists():
            self.plan_dialog.show()
            return
        self.plan_dialog = PlanDialog(self)

    def open_history_dialog(self) -> None:
        if self.history_dialog and self.history_dialog.exists():
            self.history_dialog.show()
            return
        self.history_dialog = HistoryDialog(self)

    def apply_appearance(self, theme_name: str, font_family: str) -> None:
        installed_fonts = set(tkfont.families(self.root))
        if font_family not in installed_fonts:
            font_family = self.font_family
        self.theme_name = apply_theme_palette(theme_name)
        self.font_family = font_family
        self.data["settings"]["theme"] = self.theme_name
        self.data["settings"]["font_family"] = self.font_family

        if self.calendar_popup and self.calendar_popup.exists():
            self.calendar_popup.close()
        if self.status_job:
            self.root.after_cancel(self.status_job)
            self.status_job = None
        was_docked = self.is_docked and self.dock_edge in ("left", "right")
        dock_edge = self.dock_edge
        dock_area = self.dock_work_area
        try:
            self.canvas.unbind_all("<MouseWheel>")
        except (AttributeError, tk.TclError):
            pass
        for child in self.root.winfo_children():
            child.destroy()
        self.rows = []
        self.selected_row = None
        self.normal_font.configure(family=self.font_family)
        self.small_font.configure(family=self.font_family)
        self.strike_font.configure(family=self.font_family)
        self.small_strike_font.configure(family=self.font_family)
        self.root.configure(bg=BORDER)
        self._build_ui()
        self._update_sync_indicator()
        self.rebuild_rows()
        self.refresh_date_state(force=True)
        if was_docked and dock_edge:
            self.root.after_idle(
                lambda: self.dock(dock_edge, remember=False, work_area=dock_area)
            )
        self.schedule_save()

    def import_data(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="导入桌面待办便签数据",
            filetypes=(("JSON 数据文件", "*.json"), ("所有文件", "*.*")),
        )
        if not selected:
            return
        try:
            imported = self.store.load_external(Path(selected))
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            messagebox.showerror("无法导入", f"文件不是有效的待办便签数据：\n{exc}", parent=self.root)
            return
        if not messagebox.askyesno(
            "确认导入",
            "导入会替换当前任务、日历事项、每日任务、体重记录和外观设置。\n"
            "窗口位置与开机启动设置不会改变，当前数据会先自动备份。",
            parent=self.root,
        ):
            return
        self.save()
        try:
            backup = self.store.backup_for_import()
        except OSError as exc:
            messagebox.showerror("无法导入", f"备份当前数据失败：\n{exc}", parent=self.root)
            return

        imported_task_ids = {
            str(item.get("id")) for item in imported["tasks"] if isinstance(item, dict)
        }
        imported_event_ids = {
            str(item.get("id"))
            for item in imported.get("important_events", []) if isinstance(item, dict)
        }
        for task in self.tasks:
            if not task_is_blank(task) and task.id not in imported_task_ids:
                self.record_deletion("tasks", task.id)
        for event in self.events:
            if event.id not in imported_event_ids:
                self.record_deletion("important_events", event.id)
        for kind, current_items, imported_key in (
            ("daily_templates", self.daily_templates, "daily_templates"),
            ("daily_records", self.daily_records, "daily_records"),
            ("weight_history", self.weight_history, "weight_history"),
        ):
            imported_ids = {
                str(item.get("id")) for item in imported.get(imported_key, [])
                if isinstance(item, dict)
            }
            for item in current_items:
                if item.id not in imported_ids:
                    self.record_deletion(kind, item.id)
        self.data["tasks"] = imported["tasks"]
        self.data["important_events"] = imported.get("important_events", [])
        self.data["daily_templates"] = imported.get("daily_templates", [])
        self.data["daily_records"] = imported.get("daily_records", [])
        self.data["weight_history"] = imported.get("weight_history", [])
        self.data["health_profile"] = imported.get("health_profile", self.health_profile)
        self.data["dismissed_alert_dates"] = imported.get("dismissed_alert_dates", [])
        imported_settings = imported.get("settings", {})
        imported_theme = str(imported_settings.get("theme", self.theme_name))
        imported_font = str(imported_settings.get("font_family", self.font_family))
        self.events = self._parse_events(self.data["important_events"])
        self.daily_templates = self._parse_daily_templates(self.data["daily_templates"])
        self.daily_records = self._parse_daily_records(self.data["daily_records"])
        self.weight_history = self._parse_weight_history(self.data["weight_history"])
        self.health_profile = self.data["health_profile"]
        self.ensure_daily_record(self.current_date)
        self.dismissed_alert_dates = {
            str(value) for value in self.data["dismissed_alert_dates"]
        }
        self._load_rows()
        for task in self.tasks:
            if not task_is_blank(task):
                self.touch_item(task)
        for event in self.events:
            self.touch_item(event)
        for collection in (self.daily_templates, self.daily_records, self.weight_history):
            for item in collection:
                self.touch_item(item)
        self.touch_profile()
        self.apply_appearance(imported_theme, imported_font)
        self.save()
        backup_text = f"\n原数据备份：{backup.name}" if backup else ""
        messagebox.showinfo("导入完成", f"任务、日历和每日记录已导入。{backup_text}", parent=self.root)

    def calendar_changed(self, rebuild: bool = False) -> None:
        if rebuild:
            self.rebuild_rows()
        self._update_alerts()
        if self.calendar_popup and self.calendar_popup.exists():
            self.calendar_popup.refresh()
        self.schedule_save()

    def add_important_event(self, event_date: date, text: str) -> bool:
        clean = text.strip()
        if not clean:
            return False
        event = ImportantEvent.new(event_date.isoformat(), clean)
        self.touch_item(event)
        self.events.append(event)
        self.calendar_changed(rebuild=event_date == self.current_date)
        return True

    def delete_important_event(self, event_id: str) -> None:
        was_today = any(
            event.id == event_id and event.date == self.current_date.isoformat()
            for event in self.events
        )
        if any(event.id == event_id for event in self.events):
            self.record_deletion("important_events", event_id)
        self.events = [event for event in self.events if event.id != event_id]
        self.calendar_changed(rebuild=was_today)

    def toggle_important_event(self, event_id: str) -> None:
        for event in self.events:
            if event.id == event_id:
                event.completed = not event.completed
                self.touch_item(event)
                break
        self.calendar_changed(rebuild=True)

    def dismiss_today_alert(self) -> None:
        self.dismissed_alert_dates.add(self.current_date.isoformat())
        self._update_alerts()
        self.schedule_save()

    def _update_alerts(self) -> None:
        visible = alert_visible(
            self.events, self.current_date, self.dismissed_alert_dates
        )
        if visible:
            if not self.alert_button.winfo_ismapped():
                self.alert_button.pack(side="left", padx=(4, 0), pady=(3, 0))
            if not self.dock_alert.winfo_ismapped():
                self.dock_alert.pack(pady=(0, 4), before=self.dock_arrow)
        else:
            self.alert_button.pack_forget()
            self.dock_alert.pack_forget()

    def refresh_date_state(self, force: bool = False) -> None:
        today = date.today()
        changed = today != self.current_date
        if changed:
            self.current_date = today
            self.ensure_daily_record(today)
        if force or changed:
            self.date_var.set(format_date_cn(today))
            if changed:
                kept = purge_expired_completed_tasks(self.tasks, today)
                kept_ids = {task.id for task in kept}
                for task in self.tasks:
                    if task.id not in kept_ids and not task_is_blank(task):
                        self.record_deletion("tasks", task.id)
                self.tasks = normalize_task_order(kept)
                self.rebuild_rows()
            self._update_alerts()
            if self.calendar_popup and self.calendar_popup.exists():
                self.calendar_popup.refresh()
            self.refresh_daily_view()
        if changed:
            self._schedule_midnight_refresh()

    def _schedule_midnight_refresh(self) -> None:
        if self.midnight_job:
            self.root.after_cancel(self.midnight_job)
        self.midnight_job = self.root.after(
            milliseconds_until_next_midnight(), self._midnight_refresh
        )

    def _midnight_refresh(self) -> None:
        self.midnight_job = None
        self.refresh_date_state(force=True)
        self._schedule_midnight_refresh()

    def toggle_topmost(self) -> None:
        set_window_topmost(self.root, self.top_var.get())
        self.data["settings"]["always_on_top"] = self.top_var.get()
        self.schedule_save()

    def toggle_autostart(self) -> None:
        if not is_packaged_runtime():
            self.auto_var.set(False)
            self.show_status("源码模式不会注册开机启动，请使用打包后的应用。")
            return
        try:
            AutostartManager.set_enabled(self.auto_var.get())
        except OSError as exc:
            self.auto_var.set(AutostartManager.enabled())
            self.show_status(f"开机启动设置失败：{exc}")
        self.data["settings"]["autostart"] = self.auto_var.get()
        self.data["settings"]["autostart_initialized"] = True
        self.schedule_save()

    def _initialize_autostart(self) -> None:
        if not is_packaged_runtime():
            return
        settings = self.data["settings"]
        desired = bool(settings.get("autostart", True))
        try:
            AutostartManager.set_enabled(desired)
            self.auto_var.set(desired)
            settings["autostart_initialized"] = True
            self.schedule_save()
        except OSError as exc:
            self.auto_var.set(AutostartManager.enabled())
            self.show_status(f"无法设置开机启动：{exc}")

    def start_drag(self, event) -> None:
        self._cancel_window_animation()
        if self.dock_edge:
            self.dock_edge = None
            self._update_dock_button()
        self.drag_origin = (event.x_root, event.y_root, self.root.winfo_x(), self.root.winfo_y())
        try:
            self.root.grab_set()
        except tk.TclError:
            pass

    def drag(self, event) -> None:
        if not self.drag_origin:
            return
        sx, sy, wx, wy = self.drag_origin
        new_x, new_y = wx + event.x_root - sx, wy + event.y_root - sy
        set_native_window_position(self.root, new_x, new_y)

    def end_drag(self, event=None) -> None:
        if not self.drag_origin:
            return
        self.drag_origin = None
        try:
            if self.root.grab_current() is self.root:
                self.root.grab_release()
        except tk.TclError:
            pass
        x, y = self.root.winfo_x(), self.root.winfo_y()
        width, height = self.root.winfo_width(), self.root.winfo_height()
        point_x = getattr(event, "x_root", x + width // 2)
        point_y = getattr(event, "y_root", y + height // 2)
        area = work_area_for_point(point_x, point_y)
        left, top, right, bottom = area
        edge = choose_dock_edge(x, width, left, right)
        if edge:
            self.dock(edge, work_area=area)
        else:
            target_x, target_y, width, height = clamp_window_to_work_area(
                x, y, width, height, area
            )
            if (target_x, target_y) != (x, y) and not self.wayland_mode:
                self._animate_window_to(x, y, target_x, target_y, width, height)
            else:
                set_native_window_bounds(self.root, width, height, target_x, target_y)
                self.schedule_save()

    def _animate_window_to(
        self, start_x: int, start_y: int, target_x: int, target_y: int,
        width: int, height: int,
    ) -> None:
        self._cancel_window_animation()
        self.window_animation_serial += 1
        serial = self.window_animation_serial
        self.window_animation_target = (target_x, target_y, width, height)
        total_steps = 9

        def advance(step: int) -> None:
            if serial != self.window_animation_serial or not self.window_animation_target:
                return
            next_x, next_y = window_animation_position(
                (start_x, start_y), (target_x, target_y), step, total_steps
            )
            set_native_window_position(self.root, next_x, next_y)
            if step < total_steps:
                self.window_animation_job = self.root.after(16, advance, step + 1)
                return
            self.window_animation_job = None
            self.window_animation_target = None
            set_native_window_bounds(self.root, width, height, target_x, target_y)
            self.schedule_save()

        self.window_animation_job = self.root.after(16, advance, 1)

    def _cancel_window_animation(self) -> None:
        self.window_animation_serial += 1
        if self.window_animation_job:
            try:
                self.root.after_cancel(self.window_animation_job)
            except tk.TclError:
                pass
        self.window_animation_job = None
        self.window_animation_target = None

    def start_resize(self, event) -> None:
        self._cancel_window_animation()
        self.resize_origin = (
            event.x_root, event.y_root, self.root.winfo_width(), self.root.winfo_height()
        )

    def resize(self, event) -> None:
        if not self.resize_origin:
            return
        sx, sy, w, h = self.resize_origin
        self.root.geometry(
            f"{max(MIN_W, w + event.x_root - sx)}x{max(MIN_H, h + event.y_root - sy)}"
        )
        self.schedule_save()

    def _update_dock_button(self) -> None:
        if not hasattr(self, "dock_button"):
            return
        if self.dock_edge == "right":
            self.dock_button.configure(text="▶")
        else:
            self.dock_button.configure(text="◀")

    def _show_wayland_notice_once(self) -> None:
        if not self.wayland_mode:
            return
        settings = self.data["settings"]
        if settings.get("wayland_notice_shown"):
            return
        settings["wayland_notice_shown"] = True
        self.show_status("Wayland 会限制窗口定位：便签仍会收起，但标签位置由桌面系统决定。")
        if hasattr(self, "dock_icon"):
            self.dock_icon.configure(text="Wayland\n位置\n受限", fg=ACCENT)
            self.root.after(4200, self._restore_dock_icon)
        self.schedule_save()

    def _restore_dock_icon(self) -> None:
        try:
            self.dock_icon.configure(text="✓\n待\n办", fg=TEXT)
        except tk.TclError:
            pass

    def collapse_to_edge(self) -> None:
        edge = self.dock_edge
        if edge not in ("left", "right"):
            x = self.root.winfo_x()
            area = work_area_for_point(
                x + self.root.winfo_width() // 2,
                self.root.winfo_y() + self.root.winfo_height() // 2,
            )
            left, _top, right, _bottom = area
            edge = "left" if x + self.root.winfo_width() // 2 < (left + right) // 2 else "right"
        else:
            area = work_area_for_point(
                self.root.winfo_x() + self.root.winfo_width() // 2,
                self.root.winfo_y() + self.root.winfo_height() // 2,
            )
        self.dock(edge, work_area=area)

    def dock(
        self,
        edge: str,
        remember: bool = True,
        work_area: tuple[int, int, int, int] | None = None,
    ) -> None:
        self._cancel_window_animation()
        self._show_wayland_notice_once()
        if edge not in ("left", "right"):
            return
        if remember and not self.is_docked:
            self.data["window"].update(
                {
                    "width": self.root.winfo_width(),
                    "height": self.root.winfo_height(),
                    "x": self.root.winfo_x(),
                    "y": self.root.winfo_y(),
                }
            )
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if work_area is None:
            width = self.root.winfo_width()
            height = self.root.winfo_height()
            work_area = work_area_for_point(x + width // 2, y + height // 2)
        dock_x, dock_y, dock_width, dock_height = dock_window_bounds(
            edge, y, work_area
        )
        self.dock_work_area = work_area
        self.dock_bounds_target = (dock_x, dock_y, dock_width, dock_height)
        self.dock_edge, self.is_docked = edge, True
        self.data["window"]["dock_edge"] = edge
        self.data["window"]["is_docked"] = True
        self.full_view.pack_forget()
        self.root.minsize(DOCK_WIDTH, 90)
        self.dock_arrow.configure(text="›" if edge == "left" else "‹")
        self.dock_view.pack(fill="both", expand=True, padx=1, pady=1)
        set_native_window_bounds(
            self.root, dock_width, dock_height, dock_x, dock_y
        )
        set_window_topmost(self.root, True)
        self.root.after(40, self._verify_docked_bounds)
        self.root.after(220, self._verify_docked_bounds)
        self.schedule_save()

    def _verify_docked_bounds(self) -> None:
        if not self.is_docked or not self.dock_bounds_target:
            return
        x, y, width, height = self.dock_bounds_target
        set_native_window_bounds(self.root, width, height, x, y)

    def expand_from_edge(self) -> None:
        if not self.is_docked or self.dock_edge not in ("left", "right"):
            return
        edge = self.dock_edge
        current_x, current_y = self.root.winfo_x(), self.root.winfo_y()
        area = self.dock_work_area or work_area_for_point(current_x, current_y)
        left, top, right, bottom = area
        width = max(MIN_W, int(self.data["window"].get("width") or DEFAULT_W))
        height = max(MIN_H, int(self.data["window"].get("height") or DEFAULT_H))
        height = min(height, bottom - top)
        y = min(max(top, current_y), max(top, bottom - height))
        x = left if edge == "left" else right - width
        self.dock_view.pack_forget()
        self.root.minsize(MIN_W, MIN_H)
        self.full_view.pack(fill="both", expand=True, padx=1, pady=1)
        x, y, width, height = clamp_window_to_work_area(x, y, width, height, area)
        set_native_window_bounds(self.root, width, height, x, y)
        self.is_docked = False
        self.dock_bounds_target = None
        self.data["window"]["is_docked"] = False
        set_window_topmost(self.root, self.top_var.get())
        self._update_dock_button()
        self.schedule_save()

    def schedule_save(self) -> None:
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(350, self.save)

    def save(self, schedule_sync: bool = True) -> None:
        pending_save = self.save_job
        self.save_job = None
        if pending_save:
            try:
                self.root.after_cancel(pending_save)
            except tk.TclError:
                pass
        self.data["tasks"] = [asdict(task) for task in self.tasks]
        self.data["important_events"] = [asdict(event) for event in self.events]
        self.data["daily_templates"] = [asdict(item) for item in self.daily_templates]
        self.data["daily_records"] = [asdict(item) for item in self.daily_records]
        self.data["weight_history"] = [asdict(item) for item in self.weight_history]
        self.data["health_profile"] = deepcopy(self.health_profile)
        self.data["dismissed_alert_dates"] = sorted(self.dismissed_alert_dates)
        if not self.is_docked and not self.drag_origin and not self.window_animation_target:
            self.data["window"].update(
                {
                    "width": self.root.winfo_width(),
                    "height": self.root.winfo_height(),
                    "x": self.root.winfo_x(),
                    "y": self.root.winfo_y(),
                }
            )
        self.data["window"]["dock_edge"] = self.dock_edge
        self.data["window"]["is_docked"] = self.is_docked
        self.data["settings"]["always_on_top"] = self.top_var.get()
        self.data["settings"]["autostart"] = self.auto_var.get()
        self.data["settings"]["theme"] = self.theme_name
        self.data["settings"]["font_family"] = self.font_family
        self.data["settings"]["active_tab"] = self.active_tab
        self.store.save(self.data)
        if schedule_sync and self.sync_enabled and not self.sync_closing:
            self.request_sync()

    def show(self) -> None:
        self.root.after(0, self._show_on_ui_thread)

    def _show_on_ui_thread(self) -> None:
        if self.is_docked:
            self.expand_from_edge()
        self.root.deiconify()
        self.root.lift()
        old = self.root.attributes("-topmost")
        set_window_topmost(self.root, True)
        self.root.after(200, lambda: set_window_topmost(self.root, bool(old)))
        self.root.focus_force()

    def close(self) -> None:
        self.sync_closing = True
        if self.calendar_popup and self.calendar_popup.exists():
            self.calendar_popup.close()
        if self.appearance_dialog and self.appearance_dialog.exists():
            self.appearance_dialog.close()
        if self.sync_dialog and self.sync_dialog.exists():
            self.sync_dialog.close()
        for dialog in (self.weight_dialog, self.plan_dialog, self.history_dialog):
            if dialog and dialog.exists():
                dialog.close()
        if self.window_animation_target:
            target = self.window_animation_target
            self._cancel_window_animation()
            set_native_window_bounds(self.root, target[2], target[3], target[0], target[1])
        for attribute in (
            "save_job", "status_job", "midnight_job", "sync_job", "sync_poll_job",
            "native_style_job",
        ):
            job = getattr(self, attribute, None)
            if job:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attribute, None)
        self.save()
        self.root.destroy()


class WeightDialog:
    WIDTH, HEIGHT = 390, 285

    def __init__(self, app: StickyTodoApp):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title("记录体重")
        self.top.configure(bg=PAPER_LIGHT)
        self.top.resizable(False, False)
        self.top.transient(app.root)
        set_window_topmost(self.top, True)
        unit = str(app.health_profile.get("unit", "公斤"))
        current = app.health_profile.get("current_kg")
        goal = app.health_profile.get("goal_kg")
        self.unit_var = tk.StringVar(value=unit)
        self.last_unit = unit
        self.current_var = tk.StringVar(
            value=f"{kg_to_display(float(current), unit):.1f}" if current is not None else ""
        )
        self.goal_var = tk.StringVar(
            value=f"{kg_to_display(float(goal), unit):.1f}" if goal is not None else ""
        )
        self._build()
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda _e: self.close())
        self._position()

    def exists(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def show(self) -> None:
        if self.exists():
            self.top.lift()
            self.top.focus_force()

    def _build(self) -> None:
        card = tk.Frame(self.top, bg=PAPER_LIGHT, padx=24, pady=20)
        card.pack(fill="both", expand=True)
        tk.Label(
            card, text="体重目标", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.app.font_family, 12, "bold"), anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        tk.Label(card, text="当前体重", bg=PAPER_LIGHT, fg=TEXT, font=self.app.normal_font).grid(
            row=1, column=0, sticky="w", pady=6
        )
        current_entry = tk.Entry(
            card, textvariable=self.current_var, width=16, justify="center",
            bg=PAPER, fg=TEXT, insertbackground=TEXT, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER, font=self.app.normal_font,
        )
        current_entry.grid(row=1, column=1, sticky="ew", pady=6, ipady=5)
        tk.Label(card, text="目标体重", bg=PAPER_LIGHT, fg=TEXT, font=self.app.normal_font).grid(
            row=2, column=0, sticky="w", pady=6
        )
        tk.Entry(
            card, textvariable=self.goal_var, width=16, justify="center",
            bg=PAPER, fg=TEXT, insertbackground=TEXT, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER, font=self.app.normal_font,
        ).grid(row=2, column=1, sticky="ew", pady=6, ipady=5)
        tk.Label(card, text="显示单位", bg=PAPER_LIGHT, fg=TEXT, font=self.app.normal_font).grid(
            row=3, column=0, sticky="w", pady=6
        )
        unit_box = ttk.Combobox(
            card, textvariable=self.unit_var, values=("公斤", "斤"),
            state="readonly", width=14, font=self.app.normal_font,
        )
        unit_box.grid(row=3, column=1, sticky="ew", pady=6)
        unit_box.bind("<<ComboboxSelected>>", self._convert_unit)
        card.columnconfigure(1, weight=1)
        actions = tk.Frame(card, bg=PAPER_LIGHT)
        actions.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(18, 0))
        tk.Button(
            actions, text="取消", command=self.close, relief="flat", bd=0,
            bg=PAPER_DEEP, fg=TEXT, font=self.app.normal_font, padx=18, pady=6,
        ).pack(side="right")
        tk.Button(
            actions, text="保存", command=self.apply, relief="flat", bd=0,
            bg=ACCENT, fg="white", font=self.app.normal_font, padx=18, pady=6,
        ).pack(side="right", padx=(0, 8))
        current_entry.focus_set()

    def _convert_unit(self, _event=None) -> None:
        new_unit = self.unit_var.get()
        if new_unit == self.last_unit:
            return
        for variable in (self.current_var, self.goal_var):
            try:
                kg = display_to_kg(float(variable.get()), self.last_unit)
                variable.set(f"{kg_to_display(kg, new_unit):.1f}")
            except ValueError:
                pass
        self.last_unit = new_unit

    def apply(self) -> None:
        try:
            self.app.save_weight(
                float(self.current_var.get()), float(self.goal_var.get()), self.unit_var.get()
            )
        except ValueError as exc:
            messagebox.showerror("无法保存", str(exc), parent=self.top)
            return
        self.close()
        self.app.show_status("体重记录已保存")

    def _position(self) -> None:
        self.app.root.update_idletasks()
        x = self.app.root.winfo_rootx() + max(20, (self.app.root.winfo_width() - self.WIDTH) // 2)
        y = self.app.root.winfo_rooty() + 50
        left, top, right, bottom = work_area_for_point(x, y)
        set_native_window_bounds(
            self.top, self.WIDTH, self.HEIGHT,
            min(max(left, x), max(left, right - self.WIDTH)),
            min(max(top, y), max(top, bottom - self.HEIGHT)),
        )

    def close(self) -> None:
        if self.exists():
            self.top.destroy()
        if self.app.weight_dialog is self:
            self.app.weight_dialog = None


class PlanDialog:
    WIDTH, HEIGHT = 430, 430
    WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")

    def __init__(self, app: StickyTodoApp):
        self.app = app
        template = app.stair_template
        self.top = tk.Toplevel(app.root)
        self.top.title("调整爬楼计划")
        self.top.configure(bg=PAPER_LIGHT)
        self.top.resizable(False, False)
        self.top.transient(app.root)
        set_window_topmost(self.top, True)
        self.target_var = tk.IntVar(value=template.target_rounds if template else 3)
        self.floor_var = tk.IntVar(value=int(app.health_profile.get("floors", 5)))
        self.steps_var = tk.IntVar(value=int(app.health_profile.get("steps_per_floor", 12)))
        selected = set(template.weekdays if template else range(5))
        self.weekday_vars = [tk.BooleanVar(value=index in selected) for index in range(7)]
        self._build()
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda _e: self.close())
        self._position()

    def exists(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def show(self) -> None:
        if self.exists():
            self.top.lift()
            self.top.focus_force()

    def _build(self) -> None:
        card = tk.Frame(self.top, bg=PAPER_LIGHT, padx=24, pady=18)
        card.pack(fill="both", expand=True)
        tk.Label(
            card, text="爬楼计划", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.app.font_family, 12, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            card, text="首周推荐3趟；每周建议最多增加1趟，且需要你确认。",
            bg=PAPER_LIGHT, fg=MUTED, font=self.app.small_font, anchor="w",
        ).pack(fill="x", pady=(4, 14))
        grid = tk.Frame(card, bg=PAPER_LIGHT)
        grid.pack(fill="x")
        for row, (label, variable) in enumerate((
            ("每日目标（趟）", self.target_var),
            ("每趟楼层", self.floor_var),
            ("每层台阶", self.steps_var),
        )):
            tk.Label(grid, text=label, bg=PAPER_LIGHT, fg=TEXT, font=self.app.normal_font).grid(
                row=row, column=0, sticky="w", pady=6
            )
            tk.Spinbox(
                grid, from_=1, to=99, textvariable=variable, width=8,
                justify="center", bg=PAPER, fg=TEXT, buttonbackground=PAPER_DEEP,
                relief="flat", font=self.app.normal_font,
            ).grid(row=row, column=1, sticky="e", pady=6)
        grid.columnconfigure(1, weight=1)
        tk.Label(
            card, text="运动日", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.app.font_family, 10, "bold"), anchor="w",
        ).pack(fill="x", pady=(13, 5))
        weekday_row = tk.Frame(card, bg=PAPER_LIGHT)
        weekday_row.pack(fill="x")
        for index, text in enumerate(self.WEEKDAYS):
            tk.Checkbutton(
                weekday_row, text=text, variable=self.weekday_vars[index],
                bg=PAPER_LIGHT, fg=TEXT, activebackground=PAPER_LIGHT,
                selectcolor=PAPER, font=self.app.small_font, padx=3,
            ).pack(side="left")
        tk.Label(
            card,
            text="出现胸部不适、眩晕、异常气短、心跳异常或明显疼痛时，"
                 "请停止运动并寻求专业医疗建议。",
            bg=STATUS_BG, fg=STATUS_FG, font=self.app.small_font,
            justify="left", wraplength=365, padx=9, pady=7,
        ).pack(fill="x", pady=(14, 0))
        actions = tk.Frame(card, bg=PAPER_LIGHT)
        actions.pack(fill="x", side="bottom", pady=(14, 0))
        tk.Button(
            actions, text="取消", command=self.close, relief="flat", bd=0,
            bg=PAPER_DEEP, fg=TEXT, font=self.app.normal_font, padx=18, pady=6,
        ).pack(side="right")
        tk.Button(
            actions, text="应用", command=self.apply, relief="flat", bd=0,
            bg=ACCENT, fg="white", font=self.app.normal_font, padx=18, pady=6,
        ).pack(side="right", padx=(0, 8))

    def apply(self) -> None:
        weekdays = [index for index, variable in enumerate(self.weekday_vars) if variable.get()]
        if not weekdays:
            messagebox.showerror("无法保存", "请至少选择一个运动日", parent=self.top)
            return
        try:
            self.app.update_stair_plan(
                self.target_var.get(), weekdays, self.floor_var.get(), self.steps_var.get()
            )
        except (ValueError, tk.TclError):
            messagebox.showerror("无法保存", "请输入有效的正整数", parent=self.top)
            return
        self.close()
        self.app.show_status("每日运动计划已更新")

    def _position(self) -> None:
        self.app.root.update_idletasks()
        x = self.app.root.winfo_rootx() + max(20, (self.app.root.winfo_width() - self.WIDTH) // 2)
        y = self.app.root.winfo_rooty() + 35
        left, top, right, bottom = work_area_for_point(x, y)
        set_native_window_bounds(
            self.top, self.WIDTH, self.HEIGHT,
            min(max(left, x), max(left, right - self.WIDTH)),
            min(max(top, y), max(top, bottom - self.HEIGHT)),
        )

    def close(self) -> None:
        if self.exists():
            self.top.destroy()
        if self.app.plan_dialog is self:
            self.app.plan_dialog = None


class HistoryDialog:
    WIDTH, HEIGHT = 500, 440

    def __init__(self, app: StickyTodoApp):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title("每日任务历史")
        self.top.configure(bg=PAPER_LIGHT)
        self.top.resizable(False, False)
        self.top.transient(app.root)
        set_window_topmost(self.top, True)
        self._build()
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda _e: self.close())
        self._position()

    def exists(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def show(self) -> None:
        if self.exists():
            self.top.lift()
            self.top.focus_force()

    def _build(self) -> None:
        card = tk.Frame(self.top, bg=PAPER_LIGHT, padx=20, pady=16)
        card.pack(fill="both", expand=True)
        tk.Label(
            card, text="最近记录", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.app.font_family, 12, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 8))
        text = tk.Text(
            card, bg=PAPER, fg=TEXT, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER,
            font=self.app.small_font, wrap="word", padx=10, pady=8,
        )
        text.pack(fill="both", expand=True)
        template = self.app.stair_template
        floors = int(self.app.health_profile.get("floors", 5))
        steps = int(self.app.health_profile.get("steps_per_floor", 12))
        for record in sorted(self.app.daily_records, key=lambda item: item.date, reverse=True)[:30]:
            if template and record.template_id != template.id:
                continue
            if record.target_rounds == 0:
                line = f"{record.date}  恢复日\n"
            else:
                feedback = record.effort or "未评价"
                warning = " · 有不适" if record.discomfort else ""
                line = (
                    f"{record.date}  {record.completed_rounds}/{record.target_rounds}趟  "
                    f"{steps_for_rounds(record.completed_rounds, floors, steps)}级  "
                    f"{feedback}{warning}\n"
                )
            text.insert("end", line)
        text.insert("end", "\n体重记录\n")
        unit = str(self.app.health_profile.get("unit", "公斤"))
        for entry in sorted(self.app.weight_history, key=lambda item: item.date, reverse=True)[:30]:
            text.insert("end", f"{entry.date}  {kg_to_display(entry.kg, unit):.1f}{unit}\n")
        text.configure(state="disabled")
        tk.Button(
            card, text="关闭", command=self.close, relief="flat", bd=0,
            bg=PAPER_DEEP, fg=TEXT, font=self.app.normal_font, padx=18, pady=6,
        ).pack(side="right", pady=(10, 0))

    def _position(self) -> None:
        self.app.root.update_idletasks()
        x = self.app.root.winfo_rootx() + max(20, (self.app.root.winfo_width() - self.WIDTH) // 2)
        y = self.app.root.winfo_rooty() + 35
        left, top, right, bottom = work_area_for_point(x, y)
        set_native_window_bounds(
            self.top, self.WIDTH, self.HEIGHT,
            min(max(left, x), max(left, right - self.WIDTH)),
            min(max(top, y), max(top, bottom - self.HEIGHT)),
        )

    def close(self) -> None:
        if self.exists():
            self.top.destroy()
        if self.app.history_dialog is self:
            self.app.history_dialog = None


class AppearanceDialog:
    WIDTH, HEIGHT = 390, 410

    def __init__(self, app: StickyTodoApp):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.withdraw()
        self.top.title("外观设置")
        self.top.configure(bg=PAPER_LIGHT)
        self.top.resizable(False, False)
        self.top.transient(app.root)
        set_window_topmost(self.top, True)
        self.theme_var = tk.StringVar(value=app.theme_name)
        self.font_var = tk.StringVar(value=app.font_family)
        self._build()
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda _e: self.close())
        self.top.deiconify()
        self._position()
        self.show()

    def exists(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def show(self) -> None:
        if self.exists():
            self.top.deiconify()
            self.top.lift()
            self.top.focus_force()

    def _build(self) -> None:
        card = tk.Frame(self.top, bg=PAPER_LIGHT, padx=22, pady=18)
        card.pack(fill="both", expand=True)
        tk.Label(
            card, text="选择颜色主题", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.app.font_family, 11, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, 8))
        themes = tk.Frame(card, bg=PAPER_LIGHT)
        themes.pack(fill="x")
        for name, palette in THEME_PALETTES.items():
            row = tk.Frame(themes, bg=PAPER_LIGHT, height=42)
            row.pack(fill="x", pady=2)
            swatch = tk.Label(
                row, text="", width=3, height=1, bg=palette["paper"],
                highlightthickness=1, highlightbackground=palette["border"],
            )
            swatch.pack(side="left", padx=(0, 10), ipady=4)
            tk.Radiobutton(
                row, text=name, variable=self.theme_var, value=name,
                bg=PAPER_LIGHT, fg=TEXT, activebackground=PAPER_LIGHT,
                activeforeground=TEXT, selectcolor=PAPER_LIGHT,
                font=self.app.normal_font, anchor="w", cursor="hand2",
            ).pack(side="left", fill="x", expand=True)

        tk.Label(
            card, text="字体", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.app.font_family, 11, "bold"), anchor="w",
        ).pack(fill="x", pady=(16, 7))
        families = sorted(set(tkfont.families(self.app.root)), key=str.casefold)
        if self.app.font_family not in families:
            families.insert(0, self.app.font_family)
        font_box = ttk.Combobox(
            card, textvariable=self.font_var, values=families, state="readonly",
            font=self.app.normal_font, height=12,
        )
        font_box.pack(fill="x", ipady=3)

        actions = tk.Frame(card, bg=PAPER_LIGHT)
        actions.pack(fill="x", pady=(20, 0))
        tk.Button(
            actions, text="取消", command=self.close, relief="flat", bd=0,
            bg=PAPER_DEEP, fg=TEXT, activebackground=HEADER_HOVER,
            font=self.app.normal_font, cursor="hand2", padx=18, pady=6,
        ).pack(side="right")
        tk.Button(
            actions, text="应用", command=self.apply, relief="flat", bd=0,
            bg=ACCENT, fg="white", activebackground=HEADER_HOVER,
            activeforeground=TEXT, font=self.app.normal_font, cursor="hand2",
            padx=18, pady=6,
        ).pack(side="right", padx=(0, 8))

    def _position(self) -> None:
        self.app.root.update_idletasks()
        x = self.app.root.winfo_rootx() + max(20, (self.app.root.winfo_width() - self.WIDTH) // 2)
        y = self.app.root.winfo_rooty() + 45
        left, top, right, bottom = work_area_for_point(x, y)
        x = min(max(left, x), max(left, right - self.WIDTH))
        y = min(max(top, y), max(top, bottom - self.HEIGHT))
        set_native_window_bounds(self.top, self.WIDTH, self.HEIGHT, x, y)

    def apply(self) -> None:
        theme_name, font_family = self.theme_var.get(), self.font_var.get()
        self.close()
        self.app.root.after_idle(
            lambda: self.app.apply_appearance(theme_name, font_family)
        )

    def close(self) -> None:
        if self.exists():
            self.top.destroy()
        if self.app.appearance_dialog is self:
            self.app.appearance_dialog = None


class SyncSettingsDialog:
    WIDTH, HEIGHT = 470, 285

    def __init__(self, app: StickyTodoApp):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.withdraw()
        self.top.title("同步设置")
        self.top.configure(bg=PAPER_LIGHT)
        self.top.resizable(False, False)
        self.top.transient(app.root)
        set_window_topmost(self.top, True)
        self.folder_var = tk.StringVar(value=str(app.sync_config.get("folder", "")))
        self.enabled_var = tk.BooleanVar(value=bool(app.sync_config.get("enabled", False)))
        self._build()
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda _e: self.close())
        self.top.deiconify()
        self._position()
        self.show()

    def exists(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def show(self) -> None:
        if self.exists():
            self.top.deiconify()
            self.top.lift()
            self.top.focus_force()

    def _build(self) -> None:
        card = tk.Frame(self.top, bg=PAPER_LIGHT, padx=22, pady=18)
        card.pack(fill="both", expand=True)
        tk.Label(
            card, text="跨设备云盘同步", bg=PAPER_LIGHT, fg=TEXT,
            font=(self.app.font_family, 12, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            card,
            text="请选择 OneDrive、Dropbox、坚果云等客户端正在同步的文件夹。\n"
                 "程序不会读取或保存云盘账号密码。",
            bg=PAPER_LIGHT, fg=MUTED, font=self.app.small_font,
            justify="left", anchor="w",
        ).pack(fill="x", pady=(5, 14))

        path_row = tk.Frame(card, bg=PAPER_LIGHT)
        path_row.pack(fill="x")
        self.path_entry = tk.Entry(
            path_row, textvariable=self.folder_var, state="readonly",
            readonlybackground=PAPER, fg=TEXT, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER,
            font=self.app.small_font,
        )
        self.path_entry.pack(side="left", fill="x", expand=True, ipady=6)
        tk.Button(
            path_row, text="选择…", command=self.choose_folder,
            relief="flat", bd=0, bg=PAPER_DEEP, fg=TEXT,
            activebackground=HEADER_HOVER, font=self.app.small_font,
            cursor="hand2", padx=12, pady=6,
        ).pack(side="left", padx=(8, 0))

        tk.Checkbutton(
            card, text="启用自动同步", variable=self.enabled_var,
            bg=PAPER_LIGHT, fg=TEXT, activebackground=PAPER_LIGHT,
            selectcolor=PAPER, font=self.app.normal_font,
        ).pack(anchor="w", pady=(13, 6))
        last = self.app.sync_config.get("last_success_at")
        last_text = f"上次成功：{last}" if last else "尚未完成过同步"
        tk.Label(
            card, text=last_text, bg=PAPER_LIGHT, fg=MUTED,
            font=self.app.small_font, anchor="w",
        ).pack(fill="x")

        actions = tk.Frame(card, bg=PAPER_LIGHT)
        actions.pack(fill="x", side="bottom", pady=(15, 0))
        tk.Button(
            actions, text="断开", command=self.disconnect, relief="flat", bd=0,
            bg=PAPER_LIGHT, fg=ACCENT, activebackground=HEADER_HOVER,
            font=self.app.small_font, cursor="hand2", padx=10, pady=6,
        ).pack(side="left")
        tk.Button(
            actions, text="取消", command=self.close, relief="flat", bd=0,
            bg=PAPER_DEEP, fg=TEXT, activebackground=HEADER_HOVER,
            font=self.app.normal_font, cursor="hand2", padx=18, pady=6,
        ).pack(side="right")
        tk.Button(
            actions, text="保存", command=self.apply, relief="flat", bd=0,
            bg=ACCENT, fg="white", activebackground=HEADER_HOVER,
            activeforeground=TEXT, font=self.app.normal_font, cursor="hand2",
            padx=18, pady=6,
        ).pack(side="right", padx=(0, 8))

    def choose_folder(self) -> None:
        selected = filedialog.askdirectory(
            parent=self.top, title="选择云盘同步文件夹",
            initialdir=self.folder_var.get() or str(Path.home()),
        )
        if selected:
            self.folder_var.set(selected)
            self.enabled_var.set(True)

    def apply(self) -> None:
        try:
            self.app.set_sync_configuration(
                self.folder_var.get(), self.enabled_var.get()
            )
        except (OSError, ValueError) as exc:
            messagebox.showerror("无法保存同步设置", str(exc), parent=self.top)
            return
        self.close()
        self.app.show_status("同步设置已保存")

    def disconnect(self) -> None:
        self.app.disconnect_sync()
        self.close()
        self.app.show_status("已断开同步，本地数据保持不变")

    def _position(self) -> None:
        self.app.root.update_idletasks()
        x = self.app.root.winfo_rootx() + max(20, (self.app.root.winfo_width() - self.WIDTH) // 2)
        y = self.app.root.winfo_rooty() + 45
        left, top, right, bottom = work_area_for_point(x, y)
        x = min(max(left, x), max(left, right - self.WIDTH))
        y = min(max(top, y), max(top, bottom - self.HEIGHT))
        set_native_window_bounds(self.top, self.WIDTH, self.HEIGHT, x, y)

    def close(self) -> None:
        if self.exists():
            self.top.destroy()
        if self.app.sync_dialog is self:
            self.app.sync_dialog = None


class CalendarPopup:
    WIDTH, HEIGHT = 360, 490

    def __init__(self, app: StickyTodoApp):
        self.app = app
        self.selected_date = app.current_date
        self.view_year = self.selected_date.year
        self.view_month = self.selected_date.month
        self.top = tk.Toplevel(app.root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.configure(bg=BORDER)
        set_window_topmost(self.top, True)
        self.top.transient(app.root)
        self._build()
        self._position()
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()
        self.top.bind("<Escape>", lambda _e: self.close())
        self.top.bind("<FocusOut>", lambda _e: self.top.after(120, self._close_if_outside))

    def exists(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def _build(self) -> None:
        self.card = tk.Frame(self.top, bg=PAPER_LIGHT)
        self.card.pack(fill="both", expand=True, padx=1, pady=1)
        header = tk.Frame(self.card, bg=PAPER_DEEP, height=48)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Button(
            header, text="‹", command=lambda: self.change_month(-1), relief="flat",
            bd=0, bg=PAPER_DEEP, activebackground=HEADER_HOVER, fg=TEXT,
            font=("Segoe UI", 16), cursor="hand2", width=3,
        ).pack(side="left")
        self.month_var = tk.StringVar()
        tk.Label(
            header, textvariable=self.month_var, bg=PAPER_DEEP, fg=TEXT,
            font=(self.app.font_family, 12, "bold"),
        ).pack(side="left", expand=True)
        self.close_button = tk.Button(
            header, text="×", command=self.close, relief="flat", bd=0,
            bg=PAPER_DEEP, activebackground=HEADER_HOVER, fg=MUTED,
            activeforeground=ACCENT, font=("Segoe UI", 14), cursor="hand2",
            width=2, padx=2,
        )
        self.close_button.pack(side="right", padx=(0, 4))
        tk.Button(
            header, text="今天", command=self.go_today, relief="flat", bd=0,
            bg=PAPER_DEEP, activebackground=HEADER_HOVER, fg=MUTED,
            font=self.app.small_font, cursor="hand2", padx=5,
        ).pack(side="right")
        tk.Button(
            header, text="›", command=lambda: self.change_month(1), relief="flat",
            bd=0, bg=PAPER_DEEP, activebackground=HEADER_HOVER, fg=TEXT,
            font=("Segoe UI", 16), cursor="hand2", width=3,
        ).pack(side="right")

        weekdays = tk.Frame(self.card, bg=PAPER_LIGHT)
        weekdays.pack(fill="x", padx=10, pady=(8, 0))
        for name in ("一", "二", "三", "四", "五", "六", "日"):
            tk.Label(
                weekdays, text=name, bg=PAPER_LIGHT, fg=MUTED,
                font=self.app.small_font, width=5,
            ).pack(side="left", expand=True)
        self.days_frame = tk.Frame(self.card, bg=PAPER_LIGHT)
        self.days_frame.pack(fill="x", padx=10, pady=(2, 8))
        divider = tk.Frame(self.card, bg=BORDER, height=1)
        divider.pack(fill="x", padx=12)
        self.selected_var = tk.StringVar()
        tk.Label(
            self.card, textvariable=self.selected_var, bg=PAPER_LIGHT, fg=TEXT,
            anchor="w", font=(self.app.font_family, 10, "bold"),
        ).pack(fill="x", padx=14, pady=(8, 3))
        self.events_frame = tk.Frame(self.card, bg=PAPER_LIGHT, height=82)
        self.events_frame.pack(fill="both", expand=True, padx=12)
        self.events_frame.pack_propagate(False)
        add_row = tk.Frame(self.card, bg=PAPER_LIGHT)
        add_row.pack(fill="x", padx=12, pady=(7, 12))
        self.new_event_var = tk.StringVar()
        self.new_event_entry = tk.Entry(
            add_row, textvariable=self.new_event_var, relief="flat", bd=0,
            bg="#FFFFFF", fg=TEXT, insertbackground=TEXT, font=self.app.normal_font,
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT,
        )
        self.new_event_entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.new_event_entry.bind("<Return>", lambda _e: self.add_event())
        tk.Button(
            add_row, text="＋", command=self.add_event, relief="flat", bd=0,
            bg=ACCENT, fg="white", activebackground="#B94F3B",
            activeforeground="white", font=("Segoe UI", 13), cursor="hand2", width=3,
        ).pack(side="right", padx=(7, 0), ipady=2)
        self.refresh()

    def _position(self) -> None:
        self.app.root.update_idletasks()
        x = self.app.root.winfo_rootx() + 45
        y = self.app.root.winfo_rooty() + 58
        left, top, right, bottom = work_area_for_point(x, y)
        x = min(max(left, x), max(left, right - self.WIDTH))
        if y + self.HEIGHT > bottom:
            y = max(top, self.app.root.winfo_rooty() - self.HEIGHT)
        set_native_window_bounds(self.top, self.WIDTH, self.HEIGHT, x, y)

    def _close_if_outside(self) -> None:
        if not self.exists():
            return
        focused = self.top.focus_get()
        if focused is None or focused.winfo_toplevel() != self.top:
            self.close()

    def close(self) -> None:
        if self.exists():
            self.top.destroy()
        if self.app.calendar_popup is self:
            self.app.calendar_popup = None

    def change_month(self, delta: int) -> None:
        month_index = self.view_year * 12 + self.view_month - 1 + delta
        self.view_year, month_zero = divmod(month_index, 12)
        self.view_month = month_zero + 1
        self.refresh()

    def go_today(self) -> None:
        self.selected_date = date.today()
        self.view_year, self.view_month = self.selected_date.year, self.selected_date.month
        self.refresh()

    def select_day(self, day: int) -> None:
        self.selected_date = date(self.view_year, self.view_month, day)
        self.refresh()

    def refresh(self) -> None:
        if not self.exists():
            return
        self.month_var.set(f"{self.view_year}年 {self.view_month}月")
        self.selected_var.set(f"{format_date_cn(self.selected_date)} 的重要事项")
        for child in self.days_frame.winfo_children():
            child.destroy()
        event_dates = {event.date for event in self.app.events}
        weeks = calendar.Calendar(firstweekday=0).monthdayscalendar(
            self.view_year, self.view_month
        )
        for row, week in enumerate(weeks):
            self.days_frame.grid_rowconfigure(row, weight=1)
            for column, day in enumerate(week):
                self.days_frame.grid_columnconfigure(column, weight=1)
                if not day:
                    tk.Label(self.days_frame, text="", bg=PAPER_LIGHT).grid(
                        row=row, column=column, sticky="nsew"
                    )
                    continue
                value = date(self.view_year, self.view_month, day)
                selected = value == self.selected_date
                today = value == self.app.current_date
                has_event = value.isoformat() in event_dates
                background = ACCENT if selected else (TODAY_BG if today else PAPER_LIGHT)
                foreground = "white" if selected else (ACCENT if has_event else TEXT)
                text = f"{day}\n{'•' if has_event else ' '}"
                tk.Button(
                    self.days_frame, text=text, command=lambda d=day: self.select_day(d),
                    relief="flat", bd=0, bg=background, fg=foreground,
                    activebackground=HEADER_HOVER, activeforeground=TEXT,
                    font=("Segoe UI", 9), cursor="hand2", height=2,
                ).grid(row=row, column=column, sticky="nsew", padx=1, pady=1)
        self._refresh_events()

    def _refresh_events(self) -> None:
        for child in self.events_frame.winfo_children():
            child.destroy()
        selected_events = events_for_date(self.app.events, self.selected_date)
        if not selected_events:
            tk.Label(
                self.events_frame, text="暂无重要事项", bg=PAPER_LIGHT, fg=MUTED,
                font=self.app.small_font,
            ).pack(anchor="w", pady=8)
            return
        for event in selected_events[:3]:
            row = tk.Frame(self.events_frame, bg=PAPER_LIGHT)
            row.pack(fill="x", pady=1)
            tk.Button(
                row, text="✓" if event.completed else "○",
                command=lambda event_id=event.id: self.app.toggle_important_event(event_id),
                relief="flat", bd=0, bg=PAPER_LIGHT,
                fg=ACCENT if event.completed else TEXT, cursor="hand2", width=2,
            ).pack(side="left")
            label_font = self.app.small_strike_font if event.completed else self.app.small_font
            tk.Label(
                row, text=event.text, bg=PAPER_LIGHT,
                fg=MUTED if event.completed else TEXT, font=label_font, anchor="w",
            ).pack(side="left", fill="x", expand=True)
            tk.Button(
                row, text="×", command=lambda event_id=event.id: self.app.delete_important_event(event_id),
                relief="flat", bd=0, bg=PAPER_LIGHT, fg=MUTED,
                activeforeground=ACCENT, cursor="hand2", width=2,
            ).pack(side="right")
        if len(selected_events) > 3:
            tk.Label(
                self.events_frame, text=f"还有 {len(selected_events) - 3} 项…",
                bg=PAPER_LIGHT, fg=MUTED, font=self.app.small_font,
            ).pack(anchor="w", padx=5)

    def add_event(self) -> None:
        if self.app.add_important_event(self.selected_date, self.new_event_var.get()):
            self.new_event_var.set("")
            self.refresh()
        else:
            self.new_event_entry.focus_set()


def main() -> int:
    root = tk.Tk()
    root.withdraw()
    instance = SingleInstance()
    if not instance.acquire():
        root.destroy()
        return 0
    app = StickyTodoApp(root, DataStore())
    instance.on_show = app.show
    root.deiconify()
    try:
        root.mainloop()
    finally:
        instance.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
