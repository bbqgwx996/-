import json
import os
import tempfile
import time
import unittest
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.sticky_todo import (
    DATA_VERSION,
    COMPLETE_COLUMN_WIDTH,
    THEME_PALETTES,
    DataStore,
    ImportantEvent,
    DailyRecord,
    DailyTemplate,
    Task,
    alert_visible,
    apply_theme_palette,
    clamp_window_to_work_area,
    choose_dock_edge,
    dock_window_bounds,
    default_font_family,
    events_for_date,
    format_date_cn,
    geometry_string,
    milliseconds_until_next_midnight,
    normalize_task_order,
    purge_expired_completed_tasks,
    reorder_active_task,
    task_is_blank,
    steps_for_rounds,
    kg_to_display,
    display_to_kg,
    weight_goal_progress,
    weekly_stair_recommendation,
    StickyTodoApp,
    set_native_window_bounds,
    window_animation_position,
)


class DataStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "nested" / "data.json"
        self.store = DataStore(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_file_returns_three_blank_tasks(self):
        data = self.store.load()
        self.assertEqual(DATA_VERSION, data["version"])
        self.assertEqual(3, len(data["tasks"]))
        self.assertTrue(all(not task["text"] for task in data["tasks"]))
        self.assertEqual("奶油黄", data["settings"]["theme"])
        self.assertEqual(default_font_family(), data["settings"]["font_family"])

    def test_old_data_receives_appearance_defaults(self):
        self.path.parent.mkdir(parents=True)
        legacy = self.store.defaults()
        legacy["settings"].pop("theme")
        legacy["settings"].pop("font_family")
        self.path.write_text(json.dumps(legacy), encoding="utf-8")
        loaded = self.store.load()
        self.assertEqual("奶油黄", loaded["settings"]["theme"])
        self.assertEqual(default_font_family(), loaded["settings"]["font_family"])

    def test_atomic_round_trip_preserves_unicode_and_state(self):
        data = self.store.defaults()
        data["tasks"] = [
            {
                "id": "abc",
                "order": 0,
                "text": "整理会议记录",
                "duration": "30分钟",
                "completed": True,
            }
        ]
        self.store.save(data)
        loaded = self.store.load()
        self.assertEqual("整理会议记录", loaded["tasks"][0]["text"])
        self.assertTrue(loaded["tasks"][0]["completed"])
        self.assertFalse(self.path.with_suffix(".tmp").exists())

    def test_corrupt_file_falls_back_to_defaults(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken", encoding="utf-8")
        self.assertEqual(3, len(self.store.load()["tasks"]))

    def test_external_import_is_strict_and_backup_is_created(self):
        data = self.store.defaults()
        data["tasks"][0]["text"] = "可迁移任务"
        source = Path(self.temp.name) / "windows-data.json"
        source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        imported = self.store.load_external(source)
        self.assertEqual("可迁移任务", imported["tasks"][0]["text"])

        self.store.save(self.store.defaults())
        backup = self.store.backup_for_import()
        self.assertIsNotNone(backup)
        self.assertTrue(backup.exists())

        broken = Path(self.temp.name) / "broken-import.json"
        broken.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.load_external(broken)

    def test_unsupported_version_falls_back_to_defaults(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"version": 999, "tasks": []}), encoding="utf-8")
        self.assertEqual(DATA_VERSION, self.store.load()["version"])

    def test_v1_data_migrates_and_enables_autostart_once(self):
        self.path.parent.mkdir(parents=True)
        legacy = {
            "version": 1,
            "tasks": [{"id": "old", "order": 0, "text": "保留任务", "duration": "1小时", "completed": False}],
            "window": {"width": 500, "height": 400, "x": 20, "y": 30},
            "settings": {"always_on_top": True, "autostart": False},
        }
        self.path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        loaded = self.store.load()
        self.assertEqual(DATA_VERSION, loaded["version"])
        self.assertEqual("保留任务", loaded["tasks"][0]["text"])
        self.assertTrue(loaded["settings"]["autostart"])
        self.assertFalse(loaded["settings"]["autostart_initialized"])

    def test_v2_data_migrates_without_changing_user_autostart_choice(self):
        self.path.parent.mkdir(parents=True)
        legacy = self.store.defaults()
        legacy["version"] = 2
        legacy.pop("important_events")
        legacy.pop("dismissed_alert_dates")
        legacy["settings"]["autostart"] = False
        legacy["settings"]["autostart_initialized"] = True
        self.path.write_text(json.dumps(legacy), encoding="utf-8")
        loaded = self.store.load()
        self.assertEqual(DATA_VERSION, loaded["version"])
        self.assertFalse(loaded["settings"]["autostart"])
        self.assertTrue(loaded["settings"]["autostart_initialized"])
        self.assertEqual([], loaded["important_events"])
        self.assertEqual([], loaded["dismissed_alert_dates"])

    def test_v3_completed_task_receives_migration_date(self):
        self.path.parent.mkdir(parents=True)
        legacy = self.store.defaults()
        legacy["version"] = 3
        legacy["tasks"][0]["completed"] = True
        legacy["tasks"][0].pop("completed_on", None)
        self.path.write_text(json.dumps(legacy), encoding="utf-8")
        loaded = self.store.load()
        self.assertEqual(date.today().isoformat(), loaded["tasks"][0]["completed_on"])
        self.assertIsNone(loaded["tasks"][1]["completed_on"])

    def test_v4_data_receives_sync_metadata_and_local_device_id(self):
        self.path.parent.mkdir(parents=True)
        legacy = self.store.defaults()
        legacy["version"] = 4
        legacy.pop("sync", None)
        for task in legacy["tasks"]:
            task.pop("updated_at", None)
            task.pop("updated_by", None)
        self.path.write_text(json.dumps(legacy), encoding="utf-8")
        loaded = self.store.load()
        self.assertEqual(DATA_VERSION, loaded["version"])
        self.assertFalse(loaded["sync"]["enabled"])
        self.assertTrue(loaded["sync"]["device_id"])
        self.assertTrue(all(task["updated_at"] for task in loaded["tasks"]))
        self.assertTrue(all(task["updated_by"] == loaded["sync"]["device_id"] for task in loaded["tasks"]))

    def test_v5_data_receives_default_daily_plan_without_losing_tasks(self):
        self.path.parent.mkdir(parents=True)
        legacy = self.store.defaults()
        legacy["version"] = 5
        legacy["tasks"][0]["text"] = "保留的待办"
        for key in ("daily_templates", "daily_records", "weight_history", "health_profile"):
            legacy.pop(key, None)
        self.path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        loaded = self.store.load()
        self.assertEqual(DATA_VERSION, loaded["version"])
        self.assertEqual("保留的待办", loaded["tasks"][0]["text"])
        self.assertEqual(3, loaded["daily_templates"][0]["target_rounds"])
        self.assertEqual([0, 1, 2, 3, 4], loaded["daily_templates"][0]["weekdays"])
        self.assertEqual(5, loaded["health_profile"]["floors"])
        self.assertEqual(12, loaded["health_profile"]["steps_per_floor"])

    def test_sync_backup_uses_separate_name(self):
        self.store.save(self.store.defaults())
        backup = self.store.backup_for_sync()
        self.assertIsNotNone(backup)
        self.assertTrue(backup.name.startswith("data.before-sync-"))
        self.assertEqual(self.path.read_bytes(), backup.read_bytes())


class DockingTests(unittest.TestCase):
    def test_detects_left_and_right_snap_zones(self):
        self.assertEqual("left", choose_dock_edge(5, 430, 0, 1920))
        self.assertEqual("right", choose_dock_edge(1490, 430, 0, 1920))
        self.assertIsNone(choose_dock_edge(400, 430, 0, 1920))

    def test_supports_negative_monitor_coordinates(self):
        self.assertEqual("left", choose_dock_edge(-1910, 430, -1920, 0))
        self.assertEqual("right", choose_dock_edge(-430, 430, -1920, 0))

    def test_geometry_string_handles_zero_and_negative_coordinates(self):
        self.assertEqual("34x138+0+120", geometry_string(34, 138, 0, 120))
        self.assertEqual("34x138-1920-40", geometry_string(34, 138, -1920, -40))

    def test_left_and_right_dock_bounds_are_exact(self):
        area = (0, 0, 1920, 1040)
        self.assertEqual((0, 100, 34, 138), dock_window_bounds("left", 100, area))
        self.assertEqual((1886, 100, 34, 138), dock_window_bounds("right", 100, area))

    def test_dock_vertical_position_stays_fully_visible(self):
        area = (0, 0, 1920, 1040)
        self.assertEqual(0, dock_window_bounds("left", -500, area)[1])
        self.assertEqual(902, dock_window_bounds("right", 5000, area)[1])

    def test_clamp_recovers_windows_dragged_beyond_every_edge(self):
        area = (0, 0, 1920, 1040)
        self.assertEqual((0, 0, 430, 360), clamp_window_to_work_area(-900, -500, 430, 360, area))
        self.assertEqual((1490, 680, 430, 360), clamp_window_to_work_area(4000, 3000, 430, 360, area))

    def test_clamp_supports_negative_monitor_work_area(self):
        area = (-1920, -200, 0, 880)
        self.assertEqual(
            (-1920, -200, 430, 360),
            clamp_window_to_work_area(-2500, -500, 430, 360, area),
        )


class TaskTests(unittest.TestCase):
    def test_new_task_has_unique_id_and_order(self):
        first, second = Task.new(1), Task.new(2)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(1, first.order)
        self.assertFalse(first.completed)

    def test_default_rows_have_contiguous_order(self):
        tasks = DataStore.defaults()["tasks"]
        self.assertEqual([0, 1, 2], [task["order"] for task in tasks])

    def test_completed_tasks_are_removed_only_after_calendar_day_changes(self):
        today = date(2026, 8, 2)
        yesterday = Task.new(0)
        yesterday.completed, yesterday.completed_on = True, "2026-08-01"
        completed_today = Task.new(1)
        completed_today.completed, completed_today.completed_on = True, "2026-08-02"
        incomplete = Task.new(2)
        incomplete.completed_on = "2026-08-01"
        kept = purge_expired_completed_tasks([yesterday, completed_today, incomplete], today)
        self.assertEqual([completed_today.id, incomplete.id], [task.id for task in kept])

    def test_future_or_invalid_completion_date_is_not_deleted(self):
        future = Task.new(0)
        future.completed, future.completed_on = True, "2026-08-03"
        invalid = Task.new(1)
        invalid.completed, invalid.completed_on = True, "not-a-date"
        kept = purge_expired_completed_tasks([future, invalid], date(2026, 8, 2))
        self.assertEqual(2, len(kept))

    def test_normalize_moves_blank_rows_to_bottom(self):
        blank_a = Task.new(0)
        active_a = Task.new(1)
        active_a.text = "A"
        blank_b = Task.new(2)
        active_b = Task.new(3)
        active_b.duration = "30分钟"
        normalized = normalize_task_order([blank_a, active_a, blank_b, active_b])
        self.assertEqual([active_a.id, active_b.id, blank_a.id, blank_b.id], [t.id for t in normalized])
        self.assertEqual(list(range(4)), [t.order for t in normalized])

    def test_completed_empty_task_is_draggable_not_blank(self):
        task = Task.new(0)
        task.completed = True
        self.assertFalse(task_is_blank(task))

    def test_reorder_active_tasks_up_down_and_same_position(self):
        tasks = []
        for name in ("A", "B", "C"):
            task = Task.new(len(tasks))
            task.text = name
            tasks.append(task)
        blank = Task.new(3)
        tasks.append(blank)
        moved_down = reorder_active_task(tasks, tasks[0].id, tasks[2].id, True)
        self.assertEqual(["B", "C", "A", ""], [task.text for task in moved_down])
        moved_up = reorder_active_task(moved_down, tasks[0].id, tasks[1].id, False)
        self.assertEqual(["A", "B", "C", ""], [task.text for task in moved_up])
        unchanged = reorder_active_task(moved_up, tasks[1].id, tasks[1].id, False)
        self.assertEqual([task.id for task in moved_up], [task.id for task in unchanged])

    def test_blank_task_cannot_be_reorder_target(self):
        active = Task.new(0)
        active.text = "A"
        blank = Task.new(1)
        result = reorder_active_task([active, blank], active.id, blank.id, True)
        self.assertEqual(active.id, result[0].id)


class AppearanceTests(unittest.TestCase):
    def tearDown(self):
        apply_theme_palette("奶油黄")

    def test_all_themes_have_complete_palette(self):
        required = {
            "paper", "deep", "light", "text", "muted", "accent", "border",
            "hover", "status_bg", "status_fg", "important_bg", "important_fg",
            "today_bg",
        }
        self.assertEqual(5, len(THEME_PALETTES))
        for palette in THEME_PALETTES.values():
            self.assertEqual(required, set(palette))

    def test_unknown_theme_falls_back_to_cream(self):
        self.assertEqual("奶油黄", apply_theme_palette("不存在的主题"))
        self.assertEqual("天空蓝", apply_theme_palette("天空蓝"))


class WindowAnimationTests(unittest.TestCase):
    def test_ease_out_animation_has_exact_endpoints_and_monotonic_motion(self):
        positions = [
            window_animation_position((100, -90), (100, 0), step, 9)
            for step in range(10)
        ]
        self.assertEqual((100, -90), positions[0])
        self.assertEqual((100, 0), positions[-1])
        self.assertEqual(sorted(y for _x, y in positions), [y for _x, y in positions])
        self.assertGreater(positions[1][1] - positions[0][1], positions[-1][1] - positions[-2][1])


class DailyExerciseTests(unittest.TestCase):
    def setUp(self):
        self.template = DailyTemplate(
            id="stairs", title="爬楼运动", category="stairs",
            weekdays=[0, 1, 2, 3, 4], target_rounds=3,
        )

    def test_rounds_convert_to_upward_steps(self):
        self.assertEqual(180, steps_for_rounds(3, 5, 12))
        self.assertEqual(0, steps_for_rounds(-1, 5, 12))

    def test_weight_units_and_progress_work_for_loss_or_gain(self):
        self.assertEqual(120.0, kg_to_display(60.0, "斤"))
        self.assertEqual(60.0, display_to_kg(120.0, "斤"))
        self.assertEqual(0.5, weight_goal_progress(80.0, 75.0, 70.0))
        self.assertEqual(0.5, weight_goal_progress(60.0, 65.0, 70.0))
        self.assertEqual(1.0, weight_goal_progress(80.0, 65.0, 70.0))

    def test_good_week_suggests_only_one_more_round(self):
        start = date(2026, 8, 3)
        records = [
            DailyRecord(
                id=f"stairs:{(start + timedelta(days=offset)).isoformat()}",
                template_id="stairs", date=(start + timedelta(days=offset)).isoformat(),
                target_rounds=3, completed_rounds=3, completed=True,
                effort="适中" if offset else "轻松",
            )
            for offset in range(5)
        ]
        action, target, _reason = weekly_stair_recommendation(
            records, self.template, date(2026, 8, 10)
        )
        self.assertEqual("increase", action)
        self.assertEqual(4, target)

    def test_discomfort_reduces_and_hard_effort_never_increases(self):
        start = date(2026, 8, 3)
        records = [
            DailyRecord(
                id=f"r{offset}", template_id="stairs",
                date=(start + timedelta(days=offset)).isoformat(), target_rounds=3,
                completed_rounds=3, completed=True, effort="适中",
                discomfort=offset == 2,
            )
            for offset in range(5)
        ]
        self.assertEqual(
            ("reduce", 2),
            weekly_stair_recommendation(records, self.template, date(2026, 8, 10))[:2],
        )
        records[2].discomfort = False
        records[2].effort = "吃力"
        self.assertEqual(
            ("hold", 3),
            weekly_stair_recommendation(records, self.template, date(2026, 8, 10))[:2],
        )


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "需要图形显示环境")
class DailyExerciseUiTests(unittest.TestCase):
    def test_daily_tab_tracks_rounds_weight_and_recovery_days(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            try:
                app.current_date = date(2026, 8, 10)  # Monday
                app.ensure_daily_record(app.current_date)
                app.switch_tab("daily")
                root.update()
                self.assertEqual("每日任务", app.title_label.cget("text"))
                self.assertEqual(3, app.current_daily_record.target_rounds)
                for _ in range(3):
                    app.change_daily_rounds(1)
                self.assertTrue(app.current_daily_record.completed)
                self.assertEqual("3 / 3 趟", app.round_count.cget("text"))
                self.assertEqual("已完成 180级", app.step_count.cget("text"))

                app.save_weight(140, 130, "斤")
                self.assertEqual(70.0, app.health_profile["current_kg"])
                self.assertEqual(65.0, app.health_profile["goal_kg"])
                self.assertEqual(1, len(app.weight_history))

                app.current_date = date(2026, 8, 15)  # Saturday
                app.ensure_daily_record(app.current_date)
                app.refresh_daily_view()
                root.update()
                self.assertEqual(0, app.current_daily_record.target_rounds)
                self.assertEqual("今天是恢复日", app.exercise_title.cget("text"))
                self.assertEqual("disabled", app.round_plus.cget("state"))
            finally:
                app.close()

    def test_plan_change_updates_an_unstarted_today_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            try:
                app.current_date = date(2026, 8, 10)
                app.ensure_daily_record(app.current_date)
                app.update_stair_plan(4, [0, 2, 4], 6, 10)
                self.assertEqual(4, app.current_daily_record.target_rounds)
                self.assertEqual([0, 2, 4], app.stair_template.weekdays)
                self.assertEqual(6, app.health_profile["floors"])
                self.assertEqual(10, app.health_profile["steps_per_floor"])
            finally:
                app.close()


class CalendarFeatureTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 7, 31)
        self.events = [
            ImportantEvent.new("2026-07-31", "今天的重要事项"),
            ImportantEvent.new("2026-08-01", "明天的重要事项"),
        ]

    def test_only_selected_date_events_are_returned(self):
        result = events_for_date(self.events, self.today)
        self.assertEqual(["今天的重要事项"], [event.text for event in result])

    def test_alert_hides_when_dismissed_or_all_completed(self):
        self.assertTrue(alert_visible(self.events, self.today, set()))
        self.assertFalse(alert_visible(self.events, self.today, {"2026-07-31"}))
        self.events[0].completed = True
        self.assertFalse(alert_visible(self.events, self.today, set()))

    def test_chinese_date_format(self):
        self.assertEqual("7月31日 周五", format_date_cn(self.today))

    def test_midnight_delay_is_one_shot_and_bounded(self):
        delay = milliseconds_until_next_midnight(datetime(2026, 7, 31, 23, 59, 59))
        self.assertGreaterEqual(delay, 1000)
        self.assertLess(delay, 2000)


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "需要图形显示环境")
class CalendarPopupUiTests(unittest.TestCase):
    def test_close_button_is_visible_and_clears_popup_reference(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            try:
                root.update()
                app.toggle_calendar()
                root.update()
                popup = app.calendar_popup
                self.assertIsNotNone(popup)
                self.assertEqual("×", popup.close_button.cget("text"))
                self.assertTrue(popup.close_button.winfo_ismapped())
                popup.close_button.invoke()
                root.update()
                self.assertIsNone(app.calendar_popup)
            finally:
                app.close()


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "需要图形显示环境")
class TaskHeaderLayoutUiTests(unittest.TestCase):
    def test_complete_header_is_not_clipped_and_stays_centered(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            try:
                for theme in ("奶油黄", "淡雅紫"):
                    app.apply_appearance(theme, app.font_family)
                    root.update()
                    header = app.complete_header
                    check = app.rows[0].check
                    self.assertEqual(COMPLETE_COLUMN_WIDTH, app.complete_header_cell.winfo_width())
                    self.assertGreaterEqual(header.winfo_width(), header.winfo_reqwidth())
                    header_center = header.winfo_rootx() + header.winfo_width() / 2
                    check_center = check.winfo_rootx() + check.winfo_width() / 2
                    self.assertEqual(header_center, check_center)
            finally:
                app.close()


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "需要图形显示环境")
class SyncUiTests(unittest.TestCase):
    def test_cloud_button_and_settings_dialog_are_available(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            try:
                root.update()
                self.assertEqual("☁", app.sync_button.cget("text"))
                self.assertIn("同步未配置", app.sync_button.tooltip_text)
                app.request_sync(manual=True)
                root.update()
                self.assertIsNotNone(app.sync_dialog)
                self.assertTrue(app.sync_dialog.exists())
                self.assertFalse(app.sync_dialog.enabled_var.get())
            finally:
                app.close()

    def test_enabled_sync_writes_snapshot_and_settles_without_looping(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            cloud = Path(temporary) / "cloud"
            cloud.mkdir()
            try:
                root.update()
                app.tasks[0].text = "需要同步"
                app.touch_item(app.tasks[0])
                app.set_sync_configuration(str(cloud), True)
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    root.update()
                    if not app.sync_running and app.sync_job is None and app.sync_config.get("last_success_at"):
                        break
                    time.sleep(0.01)
                snapshot = cloud / "StickyTodoCN-sync" / "devices" / f"{app.device_id}.json"
                self.assertTrue(snapshot.exists())
                self.assertEqual("idle", app.sync_status)
                root.update()
                time.sleep(0.4)
                root.update()
                self.assertFalse(app.sync_running)
                self.assertIsNone(app.sync_job)
            finally:
                app.close()


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "需要图形显示环境")
class WindowDragUiTests(unittest.TestCase):
    def test_top_overflow_rebounds_and_releases_mouse_capture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            try:
                root.update()
                set_native_window_bounds(root, 430, 360, 100, -90)
                root.update()
                app.drag_origin = (0, 0, 100, -90)
                root.grab_set()
                with patch("src.sticky_todo.work_area_for_point", return_value=(0, 0, 1920, 1040)):
                    app.end_drag(SimpleNamespace(x_root=300, y_root=-20))
                self.assertIsNone(root.grab_current())
                self.assertEqual(0, app.window_animation_target[1])
                deadline = time.monotonic() + 0.5
                while app.window_animation_target and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                root.update()
                self.assertIsNone(app.window_animation_target)
                self.assertEqual(0, root.winfo_y())
            finally:
                app.close()

    def test_new_drag_cancels_pending_rebound(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = tk.Tk()
            app = StickyTodoApp(root, DataStore(Path(temporary) / "data.json"))
            try:
                root.update()
                x, y = root.winfo_x(), root.winfo_y()
                app._animate_window_to(x, y, x, y + 80, 430, 360)
                self.assertIsNotNone(app.window_animation_job)
                app.start_drag(SimpleNamespace(x_root=x + 20, y_root=y + 20))
                self.assertIsNone(app.window_animation_job)
                self.assertIsNone(app.window_animation_target)
                self.assertIsNotNone(app.drag_origin)
                app.end_drag(SimpleNamespace(x_root=x + 20, y_root=y + 20))
            finally:
                app.close()


if __name__ == "__main__":
    unittest.main()
