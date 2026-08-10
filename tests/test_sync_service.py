import json
import tempfile
import unittest
from pathlib import Path

from src.sync_service import SyncEngine, build_payload, merge_payloads


def task(item_id, text, timestamp, device="device-a", order=0):
    return {
        "id": item_id,
        "order": order,
        "text": text,
        "duration": "",
        "completed": False,
        "completed_on": None,
        "updated_at": timestamp,
        "updated_by": device,
    }


def payload(tasks=None, events=None, dismissed=None, tombstones=None, **extra):
    return {
        "tasks": tasks or [],
        "important_events": events or [],
        "dismissed_alert_dates": dismissed or [],
        "tombstones": tombstones or {"tasks": {}, "important_events": {}},
        **extra,
    }


class SyncMergeTests(unittest.TestCase):
    def test_newer_record_wins_and_dismissed_dates_are_unioned(self):
        older = payload(
            [task("one", "旧内容", "2026-08-03T01:00:00Z")],
            dismissed=["2026-08-03"],
        )
        newer = payload(
            [task("one", "新内容", "2026-08-03T02:00:00Z", "device-b")],
            dismissed=["2026-08-04"],
        )
        merged = merge_payloads([older, newer])
        self.assertEqual("新内容", merged["tasks"][0]["text"])
        self.assertEqual(["2026-08-03", "2026-08-04"], merged["dismissed_alert_dates"])

    def test_tombstone_removes_older_record(self):
        data = payload(
            [task("gone", "应删除", "2026-08-03T01:00:00Z")],
            tombstones={
                "tasks": {
                    "gone": {
                        "deleted_at": "2026-08-03T02:00:00Z",
                        "deleted_by": "device-b",
                    }
                },
                "important_events": {},
            },
        )
        merged = merge_payloads([data])
        self.assertEqual([], merged["tasks"])
        self.assertIn("gone", merged["tombstones"]["tasks"])

    def test_newer_record_supersedes_old_tombstone(self):
        data = payload(
            [task("restored", "重新创建", "2026-08-03T03:00:00Z")],
            tombstones={
                "tasks": {
                    "restored": {
                        "deleted_at": "2026-08-03T02:00:00Z",
                        "deleted_by": "device-b",
                    }
                },
                "important_events": {},
            },
        )
        merged = merge_payloads([data])
        self.assertEqual("重新创建", merged["tasks"][0]["text"])
        self.assertNotIn("restored", merged["tombstones"]["tasks"])

    def test_payload_excludes_blank_rows_and_local_settings(self):
        data = payload([
            task("active", "同步我", "2026-08-03T01:00:00Z"),
            task("blank", "", "2026-08-03T01:00:00Z", order=1),
        ])
        data["settings"] = {"autostart": True, "theme": "奶油黄"}
        data["window"] = {"x": 10, "y": 20}
        data["sync"] = {
            "tombstones": {"tasks": {}, "important_events": {}}
        }
        result = build_payload(data, "device-a")
        self.assertEqual(["active"], [item["id"] for item in result["tasks"]])
        self.assertNotIn("settings", result)
        self.assertNotIn("window", result)

    def test_daily_records_weights_and_profile_merge_by_timestamp(self):
        older = payload(
            daily_records=[{
                "id": "daily-stairs:2026-08-10", "template_id": "daily-stairs",
                "date": "2026-08-10", "target_rounds": 3,
                "completed_rounds": 1, "completed": False,
                "updated_at": "2026-08-10T01:00:00Z", "updated_by": "device-a",
            }],
            weight_history=[{
                "id": "weight:2026-08-10", "date": "2026-08-10", "kg": 72.0,
                "updated_at": "2026-08-10T01:00:00Z", "updated_by": "device-a",
            }],
            health_profile={
                "id": "profile", "goal_kg": 65.0,
                "updated_at": "2026-08-10T01:00:00Z", "updated_by": "device-a",
            },
        )
        newer = payload(
            daily_records=[{
                "id": "daily-stairs:2026-08-10", "template_id": "daily-stairs",
                "date": "2026-08-10", "target_rounds": 3,
                "completed_rounds": 3, "completed": True,
                "updated_at": "2026-08-10T02:00:00Z", "updated_by": "device-b",
            }],
            weight_history=[{
                "id": "weight:2026-08-10", "date": "2026-08-10", "kg": 71.5,
                "updated_at": "2026-08-10T02:00:00Z", "updated_by": "device-b",
            }],
            health_profile={
                "id": "profile", "goal_kg": 64.0,
                "updated_at": "2026-08-10T02:00:00Z", "updated_by": "device-b",
            },
        )
        merged = merge_payloads([older, newer])
        self.assertEqual(3, merged["daily_records"][0]["completed_rounds"])
        self.assertEqual(71.5, merged["weight_history"][0]["kg"])
        self.assertEqual(64.0, merged["health_profile"]["goal_kg"])

    def test_daily_tombstone_propagates_deletion(self):
        data = payload(
            daily_records=[{
                "id": "daily-stairs:2026-08-10", "template_id": "daily-stairs",
                "date": "2026-08-10", "target_rounds": 3,
                "updated_at": "2026-08-10T01:00:00Z", "updated_by": "device-a",
            }],
            tombstones={
                "daily_records": {
                    "daily-stairs:2026-08-10": {
                        "deleted_at": "2026-08-10T02:00:00Z", "deleted_by": "device-b",
                    }
                }
            },
        )
        merged = merge_payloads([data])
        self.assertEqual([], merged["daily_records"])
        self.assertIn("daily-stairs:2026-08-10", merged["tombstones"]["daily_records"])


class SyncEngineTests(unittest.TestCase):
    def test_two_devices_converge_without_overwriting_each_others_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            a = SyncEngine(folder, "device-a")
            b = SyncEngine(folder, "device-b")
            a_data = payload([task("a", "来自 A", "2026-08-03T01:00:00Z")])
            a_data["sync"] = {"tombstones": a_data.pop("tombstones")}
            b_data = payload([task("b", "来自 B", "2026-08-03T02:00:00Z", "device-b")])
            b_data["sync"] = {"tombstones": b_data.pop("tombstones")}

            a.sync(a_data)
            merged_b, _ = b.sync(b_data)
            self.assertEqual({"a", "b"}, {item["id"] for item in merged_b["tasks"]})
            self.assertTrue(a.snapshot_path.exists())
            self.assertTrue(b.snapshot_path.exists())

            a_data["tasks"] = merged_b["tasks"]
            merged_a, _ = a.sync(a_data)
            self.assertEqual({"a", "b"}, {item["id"] for item in merged_a["tasks"]})

    def test_corrupt_snapshot_is_skipped_and_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            engine = SyncEngine(folder, "device-a")
            engine.devices_dir.mkdir(parents=True)
            (engine.devices_dir / "broken.json").write_text("{broken", encoding="utf-8")
            data = payload([task("ok", "本地", "2026-08-03T01:00:00Z")])
            data["sync"] = {"tombstones": data.pop("tombstones")}
            merged, warnings = engine.sync(data)
            self.assertEqual("ok", merged["tasks"][0]["id"])
            self.assertEqual(1, len(warnings))

    def test_unavailable_selected_folder_does_not_get_created(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "offline"
            engine = SyncEngine(missing, "device-a")
            with self.assertRaises(OSError):
                engine.sync({"tasks": [], "sync": {"tombstones": {}}})
            self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
