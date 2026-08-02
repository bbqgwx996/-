import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from src import platform_services as platform


class LinuxPlatformTests(unittest.TestCase):
    def test_instance_lock_excludes_second_owner_and_can_be_reacquired(self):
        name = f"StickyTodoCN-Test-{uuid.uuid4().hex}"
        first = platform.acquire_instance_lock(name)
        self.assertIsNotNone(first)
        self.assertIsNone(platform.acquire_instance_lock(name))
        platform.release_instance_lock(first)
        again = platform.acquire_instance_lock(name)
        self.assertIsNotNone(again)
        platform.release_instance_lock(again)

    def test_session_type_detects_wayland_and_x11(self):
        self.assertEqual("wayland", platform.session_type({"WAYLAND_DISPLAY": "wayland-0"}))
        self.assertEqual("x11", platform.session_type({"DISPLAY": ":0"}))
        self.assertEqual("wayland", platform.session_type({"XDG_SESSION_TYPE": "wayland"}))
        self.assertEqual("unknown", platform.session_type({}))

    def test_linux_uses_xdg_data_directory(self):
        with patch.object(platform, "is_windows", return_value=False):
            self.assertEqual(
                Path("/tmp/data-home/StickyTodoCN"),
                platform.app_data_dir(environment={"XDG_DATA_HOME": "/tmp/data-home"}),
            )
            self.assertEqual(
                Path("/home/test/.local/share/StickyTodoCN"),
                platform.app_data_dir(environment={}, home=Path("/home/test")),
            )

    def test_appimage_path_is_preferred_for_runtime(self):
        with patch.object(platform, "is_linux", return_value=True):
            result = platform.runtime_executable({"APPIMAGE": "/opt/桌面待办便签.AppImage"})
            self.assertTrue(str(result).replace("\\", "/").endswith("/opt/桌面待办便签.AppImage"))
            self.assertTrue(platform.is_packaged_runtime({"APPIMAGE": "/tmp/app.AppImage"}))

    def test_linux_font_fallback_order(self):
        with patch.object(platform, "is_windows", return_value=False):
            selected = platform.choose_font_family(
                "Microsoft YaHei UI", {"DejaVu Sans", "Noto Sans CJK SC"}
            )
        self.assertEqual("Noto Sans CJK SC", selected)

    def test_desktop_entry_quotes_path_and_disables_terminal(self):
        entry = platform.linux_desktop_entry('/opt/My App%20/便签.AppImage')
        self.assertIn('Exec="/opt/My App%%20/便签.AppImage" --startup', entry)
        self.assertIn("Terminal=false", entry)
        self.assertIn("X-GNOME-Autostart-enabled=true", entry)

    def test_linux_autostart_create_validate_and_remove(self):
        with tempfile.TemporaryDirectory() as temporary:
            autostart = Path(temporary) / "autostart" / "sticky-todo-cn.desktop"
            executable = Path(temporary) / "桌面待办便签.AppImage"
            with (
                patch.object(platform, "is_windows", return_value=False),
                patch.object(platform, "linux_autostart_path", return_value=autostart),
                patch.object(platform, "runtime_executable", return_value=executable),
            ):
                platform.AutostartManager.set_enabled(True)
                self.assertTrue(platform.AutostartManager.enabled())
                self.assertEqual(platform.linux_desktop_entry(executable), autostart.read_text("utf-8"))
                platform.AutostartManager.set_enabled(False)
                self.assertFalse(autostart.exists())


if __name__ == "__main__":
    unittest.main()
