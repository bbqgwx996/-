from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Iterable


APP_NAME = "StickyTodoCN"
APP_TITLE = "桌面待办便签"


def is_windows() -> bool:
    return os.name == "nt"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def session_type(environment: dict[str, str] | None = None) -> str:
    env = environment if environment is not None else os.environ
    declared = env.get("XDG_SESSION_TYPE", "").strip().lower()
    if declared in {"wayland", "x11"}:
        return declared
    if env.get("WAYLAND_DISPLAY"):
        return "wayland"
    if env.get("DISPLAY"):
        return "x11"
    return "unknown"


def is_wayland(environment: dict[str, str] | None = None) -> bool:
    return is_linux() and session_type(environment) == "wayland"


def supports_absolute_positioning(environment: dict[str, str] | None = None) -> bool:
    return not is_wayland(environment)


def app_data_dir(
    app_name: str = APP_NAME,
    environment: dict[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    env = environment if environment is not None else os.environ
    if is_windows():
        base = env.get("APPDATA")
        return (Path(base) if base else (home or Path.home())) / app_name
    base = env.get("XDG_DATA_HOME")
    return (Path(base) if base else (home or Path.home()) / ".local" / "share") / app_name


def config_dir(environment: dict[str, str] | None = None, home: Path | None = None) -> Path:
    env = environment if environment is not None else os.environ
    base = env.get("XDG_CONFIG_HOME")
    return Path(base) if base else (home or Path.home()) / ".config"


def runtime_executable(environment: dict[str, str] | None = None) -> Path:
    env = environment if environment is not None else os.environ
    if is_linux() and env.get("APPIMAGE"):
        return Path(env["APPIMAGE"]).expanduser().resolve()
    return Path(sys.executable if getattr(sys, "frozen", False) else sys.argv[0]).resolve()


def is_packaged_runtime(environment: dict[str, str] | None = None) -> bool:
    env = environment if environment is not None else os.environ
    if is_linux():
        return bool(env.get("APPIMAGE"))
    return bool(getattr(sys, "frozen", False))


def default_font_family() -> str:
    return "Microsoft YaHei UI" if is_windows() else "Noto Sans CJK SC"


def choose_font_family(requested: str, available: Iterable[str]) -> str:
    installed = set(available)
    if requested in installed:
        return requested
    candidates = (
        ("Microsoft YaHei UI", "Segoe UI", "Arial")
        if is_windows()
        else ("Noto Sans CJK SC", "Noto Sans CJK", "WenQuanYi Micro Hei", "DejaVu Sans")
    )
    return next((name for name in candidates if name in installed), requested or candidates[0])


def desktop_exec_quote(path: Path | str) -> str:
    value = str(path).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{value}" --startup'


def linux_autostart_path(
    environment: dict[str, str] | None = None, home: Path | None = None
) -> Path:
    return config_dir(environment, home) / "autostart" / "sticky-todo-cn.desktop"


def linux_desktop_entry(executable: Path | str) -> str:
    return "\n".join(
        (
            "[Desktop Entry]",
            "Type=Application",
            f"Name={APP_TITLE}",
            "Comment=轻量桌面待办便签",
            f"Exec={desktop_exec_quote(executable)}",
            "Icon=sticky-todo-cn",
            "Terminal=false",
            "Categories=Utility;Office;",
            "X-GNOME-Autostart-enabled=true",
            "StartupNotify=false",
            "",
        )
    )


class AutostartManager:
    WINDOWS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    WINDOWS_VALUE = APP_NAME

    @classmethod
    def command(cls) -> str:
        return f'"{runtime_executable()}" --startup'

    @classmethod
    def enabled(cls) -> bool:
        if is_windows():
            try:
                import winreg

                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.WINDOWS_KEY) as key:
                    value, _ = winreg.QueryValueEx(key, cls.WINDOWS_VALUE)
                return value == cls.command()
            except (FileNotFoundError, OSError):
                return False
        path = linux_autostart_path()
        try:
            return path.read_text(encoding="utf-8") == linux_desktop_entry(runtime_executable())
        except OSError:
            return False

    @classmethod
    def set_enabled(cls, enabled: bool) -> None:
        if is_windows():
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, cls.WINDOWS_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                if enabled:
                    winreg.SetValueEx(key, cls.WINDOWS_VALUE, 0, winreg.REG_SZ, cls.command())
                else:
                    try:
                        winreg.DeleteValue(key, cls.WINDOWS_VALUE)
                    except FileNotFoundError:
                        pass
            return
        path = linux_autostart_path()
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(linux_desktop_entry(runtime_executable()), encoding="utf-8")
            os.replace(temp, path)
            path.chmod(0o644)
        else:
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def geometry_string(width: int, height: int, x: int, y: int) -> str:
    return f"{int(width)}x{int(height)}{int(x):+d}{int(y):+d}"


def _windows_work_area(x: int, y: int) -> tuple[int, int, int, int] | None:
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        point = wintypes.POINT(x, y)
        monitor = ctypes.windll.user32.MonitorFromPoint(point, 2)
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        if monitor and ctypes.windll.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            rect = info.rcWork
            return rect.left, rect.top, rect.right, rect.bottom
    except (AttributeError, OSError, ValueError):
        pass
    return None


def _x11_work_area(x: int, y: int) -> tuple[int, int, int, int] | None:
    if session_type() != "x11":
        return None
    display = None
    try:
        from Xlib import X, display as xdisplay
        from Xlib.ext import randr

        display = xdisplay.Display()
        root = display.screen().root
        monitors = []
        try:
            reply = randr.get_monitors(root, True)
            monitors = [
                (m.x, m.y, m.x + m.width, m.y + m.height) for m in reply.monitors
            ]
        except Exception:
            geometry = root.get_geometry()
            monitors = [(0, 0, geometry.width, geometry.height)]
        containing = [m for m in monitors if m[0] <= x < m[2] and m[1] <= y < m[3]]
        if containing:
            monitor = containing[0]
        else:
            monitor = min(
                monitors,
                key=lambda m: (x - (m[0] + m[2]) // 2) ** 2 + (y - (m[1] + m[3]) // 2) ** 2,
            )
        atom = display.intern_atom("_NET_WORKAREA", only_if_exists=True)
        prop = root.get_full_property(atom, X.AnyPropertyType) if atom else None
        if prop and len(prop.value) >= 4:
            desktop_atom = display.intern_atom("_NET_CURRENT_DESKTOP", only_if_exists=True)
            desktop_prop = (
                root.get_full_property(desktop_atom, X.AnyPropertyType)
                if desktop_atom else None
            )
            desktop_index = int(desktop_prop.value[0]) if desktop_prop and desktop_prop.value else 0
            offset = desktop_index * 4
            if offset + 4 > len(prop.value):
                offset = 0
            wx, wy, ww, wh = map(int, prop.value[offset:offset + 4])
            work = (wx, wy, wx + ww, wy + wh)
            intersection = (
                max(monitor[0], work[0]), max(monitor[1], work[1]),
                min(monitor[2], work[2]), min(monitor[3], work[3]),
            )
            if intersection[2] > intersection[0] and intersection[3] > intersection[1]:
                return intersection
        return monitor
    except Exception:
        return None
    finally:
        if display is not None:
            display.close()


def work_area_for_point(x: int, y: int) -> tuple[int, int, int, int]:
    area = _windows_work_area(x, y) if is_windows() else _x11_work_area(x, y)
    return area or (0, 0, 1920, 1080)


def set_window_bounds(root, width: int, height: int, x: int, y: int) -> None:
    if is_windows():
        try:
            import ctypes

            root.geometry(f"{int(width)}x{int(height)}")
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetAncestor(root.winfo_id(), 2) or root.winfo_id()
            ctypes.windll.user32.SetWindowPos(
                hwnd, 0, int(x), int(y), int(width), int(height), 0x0004 | 0x0010
            )
        except Exception:
            pass
        return
    if is_wayland():
        root.geometry(f"{int(width)}x{int(height)}")
        root.update_idletasks()
        return
    root.geometry(geometry_string(width, height, x, y))
    root.update_idletasks()
    _x11_configure(root, x=x, y=y, width=width, height=height)


def set_window_position(root, x: int, y: int) -> None:
    if is_windows():
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetAncestor(root.winfo_id(), 2) or root.winfo_id()
            ctypes.windll.user32.SetWindowPos(
                hwnd, 0, int(x), int(y), 0, 0, 0x0001 | 0x0004 | 0x0010
            )
        except Exception:
            pass
        return
    if is_wayland():
        return
    _x11_configure(root, x=x, y=y)


def _x11_configure(root, **values: int) -> None:
    display = None
    try:
        from Xlib import display as xdisplay

        display = xdisplay.Display()
        window = display.create_resource_object("window", root.winfo_id())
        window.configure(**{key: int(value) for key, value in values.items()})
        display.sync()
    except Exception:
        if "x" in values and "y" in values:
            try:
                root.geometry(f"{int(values['x']):+d}{int(values['y']):+d}")
            except Exception:
                pass
    finally:
        if display is not None:
            display.close()


def set_window_topmost(root, enabled: bool) -> None:
    try:
        root.attributes("-topmost", bool(enabled))
    except Exception:
        pass


def enable_native_window_style(root) -> None:
    if not is_windows():
        return
    try:
        import ctypes

        value = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            root.winfo_id(), 33, ctypes.byref(value), ctypes.sizeof(value)
        )
    except (AttributeError, OSError):
        pass


def acquire_instance_lock(name: str = APP_NAME):
    if is_windows():
        try:
            import ctypes

            handle = ctypes.windll.kernel32.CreateMutexW(None, False, f"Local\\{name}.Singleton")
            if not handle:
                return None
            if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                ctypes.windll.kernel32.CloseHandle(handle)
                return None
            return ("windows", handle)
        except (AttributeError, OSError):
            return None
    try:
        import fcntl

        runtime = os.environ.get("XDG_RUNTIME_DIR")
        base = Path(runtime) if runtime else Path(tempfile.gettempdir())
        uid = os.getuid() if hasattr(os, "getuid") else 0
        path = base / f"{name.lower()}-{uid}.lock"
        handle = path.open("a+", encoding="utf-8")
        os.chmod(path, 0o600)
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return ("posix", handle)
    except (OSError, ImportError):
        try:
            handle.close()
        except (NameError, OSError):
            pass
        return None


def release_instance_lock(lock) -> None:
    if not lock:
        return
    kind, handle = lock
    if kind == "windows":
        try:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(handle)
        except (AttributeError, OSError):
            pass
        return
    try:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()
    except (OSError, ImportError):
        pass
