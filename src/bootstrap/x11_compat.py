"""Pre-Qt bootstrap for the Linux "X Compatible Mode".

The module intentionally uses only the standard library because it runs before
Qt (and even before the rest of the application) is imported.  When enabled in
a Wayland session that also provides an XWayland display, it forces Qt onto the
``xcb`` platform and keeps the input-method environment compatible with
XWayland.  Values injected into the environment are recorded so a later
restart can roll them back before applying the new configuration.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .work_path import resolve_work_path

ACTIVE_ENV = "CW2_X11_COMPAT_ACTIVE"
BACKUP_ENV = "CW2_X11_COMPAT_ENV_BACKUP"

_DATA_DIR_NAME = "Class_Widgets_2"

_report: list[tuple[str, str]] = []
_x11_compat_active = False
_x11_compat_auto_enabled = False
_x11_compat_notice_pending = False
_bootstrapped = False


@dataclass(frozen=True)
class IbusBusFile:
    path: Path
    pid: int
    is_fcitx: bool


def _add_report(level: str, message: str) -> None:
    _report.append((level, message))


def get_x11_compat_report() -> list[tuple[str, str]]:
    return list(_report)


def _read_app_version() -> str:
    try:
        from src import __version__

        return __version__
    except Exception:
        return ""


def _resource_path() -> Path:
    default = Path(__file__).resolve().parents[2]
    return Path(getattr(sys, "_MEIPASS", default)).resolve()


def _installation_path(resource_path: Path) -> Path:
    if not getattr(sys, "frozen", False):
        return resource_path
    executable = Path(sys.executable).resolve()
    if (
        executable.parent.name == "MacOS"
        and executable.parent.parent.name == "Contents"
        and executable.parent.parent.parent.suffix == ".app"
    ):
        return executable.parent.parent.parent.parent
    return executable.parent


def _linux_user_work_path(env: Mapping[str, str]) -> Path:
    xdg_data_home = env.get("XDG_DATA_HOME", "").strip()
    if xdg_data_home and os.path.isabs(xdg_data_home):
        base = Path(xdg_data_home)
    else:
        home = env.get("HOME", "").strip()
        base = (Path(home) if home else Path.home()) / ".local" / "share"
    return base / _DATA_DIR_NAME


def get_config_file_path() -> Path:
    resource = _resource_path()
    install = _installation_path(resource)
    work_path = resolve_work_path(
        resource_path=resource,
        install_path=install,
        user_work_path=_linux_user_work_path(os.environ),
        version=_read_app_version(),
    )
    return work_path / "configs" / "configs.json"


def _read_stored_preferences(config_path: Path | None = None) -> dict[str, object]:
    path = Path(config_path) if config_path is not None else get_config_file_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    preferences = data.get("preferences")
    if not isinstance(preferences, dict):
        return {}
    return preferences


def read_x11_compat_mode(config_path: Path | None = None) -> bool:
    return _read_stored_preferences(config_path).get("x11_compat_mode") is True


def read_x11_compat_setting(config_path: Path | None = None) -> bool | None:
    """Return the stored mode: True/False when chosen, None for auto/default."""
    value = _read_stored_preferences(config_path).get("x11_compat_mode")
    return value if isinstance(value, bool) else None


def read_x11_compat_notice_pending(config_path: Path | None = None) -> bool:
    return _read_stored_preferences(config_path).get("x11_compat_notice_pending") is True


def detect_gnome_session(env: Mapping[str, str] | None = None) -> bool:
    current = os.environ if env is None else env
    for key in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"):
        value = current.get(key, "")
        for token in value.replace(";", ":").replace(",", ":").split(":"):
            normalized = token.strip().lower()
            if normalized == "gnome" or normalized.startswith("gnome-"):
                return True
    return False


def _wayland_session_available(env: Mapping[str, str]) -> bool:
    if env.get("WAYLAND_DISPLAY", "").strip():
        return True
    return env.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"


def _x11_display_number(display: str) -> str | None:
    display = display.strip()
    if display.startswith(":"):
        rest = display[1:]
    elif display.startswith("unix:"):
        rest = display[5:]
    else:
        return None
    number = rest.split(".", 1)[0]
    return number if number.isdigit() else None


def _x11_display_available(env: Mapping[str, str]) -> bool:
    display = env.get("DISPLAY", "").strip()
    if not display:
        return False
    number = _x11_display_number(display)
    if number is None:
        # Remote/TCP X11 display: assume it is reachable and let Qt connect.
        return True
    socket_path = Path(f"/tmp/.X11-unix/X{number}")
    try:
        if socket_path.exists():
            return True
    except OSError:
        pass
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(0.1)
    try:
        probe.connect(f"\0/tmp/.X11-unix/X{number}")
        return True
    except OSError:
        return False
    finally:
        probe.close()


def detect_x11_compat_capability(env: Mapping[str, str] | None = None) -> bool:
    if not sys.platform.startswith("linux"):
        return False
    current = os.environ if env is None else env
    return _wayland_session_available(current) and _x11_display_available(current)


def is_x11_compat_supported() -> bool:
    return detect_x11_compat_capability()


def is_x11_compat_active() -> bool:
    if _bootstrapped:
        return _x11_compat_active
    return os.environ.get(ACTIVE_ENV) == "1"


def was_x11_compat_auto_enabled() -> bool:
    return _bootstrapped and _x11_compat_auto_enabled


def is_x11_compat_notice_pending() -> bool:
    return _bootstrapped and _x11_compat_notice_pending


def _unique_dirs(candidates: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    result: list[Path] = []
    for candidate in candidates:
        try:
            normalized = candidate.absolute()
        except OSError:
            normalized = candidate
        if normalized in seen:
            continue
        seen.add(normalized)
        result.append(candidate)
    return result


def _platforminputcontext_dirs() -> list[Path]:
    directories: list[Path] = []
    for entry in os.environ.get("QT_PLUGIN_PATH", "").split(os.pathsep):
        if entry:
            directories.append(Path(entry) / "platforminputcontexts")
    try:
        spec = importlib.util.find_spec("PySide6")
        locations = spec.submodule_search_locations if spec else None
        if locations:
            for location in locations:
                root = Path(location)
                directories.append(root / "Qt" / "plugins" / "platforminputcontexts")
                directories.append(root / "plugins" / "platforminputcontexts")
    except (ImportError, OSError, ValueError):
        pass
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    try:
        roots.append(Path(sys.executable).resolve().parent)
    except OSError:
        pass
    roots.append(Path(sys.prefix))
    for root in roots:
        directories.append(root / "PySide6" / "Qt" / "plugins" / "platforminputcontexts")
        directories.append(root / "Qt" / "plugins" / "platforminputcontexts")
        directories.append(root / "plugins" / "platforminputcontexts")
    return _unique_dirs(directories)


def _available_ime_keys() -> set[str]:
    keys: set[str] = set()
    for directory in _platforminputcontext_dirs():
        try:
            entries = os.scandir(directory)
        except OSError:
            continue
        with entries:
            for entry in entries:
                name = entry.name.lower()
                if "platforminputcontext" not in name and "inputcontextplugin" not in name:
                    continue
                if "ibus" in name:
                    keys.add("ibus")
                if "fcitx5" in name:
                    keys.update(("fcitx5", "fcitx"))
                elif "fcitx" in name:
                    keys.add("fcitx")
                if "compose" in name:
                    keys.update(("compose", "xim"))
                if "virtualkeyboard" in name:
                    keys.add("qtvirtualkeyboard")
    return keys


def _read_proc_comm(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/comm").read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _parse_ibus_bus_file(path: Path) -> IbusBusFile | None:
    try:
        content = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    address = ""
    pid = -1
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line.startswith("IBUS_ADDRESS="):
            address = line.split("=", 1)[1].strip()
        elif line.startswith("IBUS_DAEMON_PID="):
            try:
                pid = int(line.split("=", 1)[1].strip())
            except ValueError:
                pid = -1
    if not address or not _pid_alive(pid):
        return None
    return IbusBusFile(
        path=path,
        pid=pid,
        is_fcitx="fcitx" in _read_proc_comm(pid).lower(),
    )


def _ibus_bus_dir(env: Mapping[str, str]) -> Path:
    config_home = env.get("XDG_CONFIG_HOME", "").strip()
    if config_home and os.path.isabs(config_home):
        base = Path(config_home)
    else:
        home = env.get("HOME", "").strip()
        base = (Path(home) if home else Path.home()) / ".config"
    return base / "ibus" / "bus"


def _machine_id() -> str:
    for path in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return ""


def _find_valid_ibus_bus_file(env: Mapping[str, str]) -> IbusBusFile | None:
    candidates: list[tuple[int, IbusBusFile]] = []
    explicit = env.get("IBUS_ADDRESS_FILE", "").strip()
    if explicit:
        info = _parse_ibus_bus_file(Path(explicit).expanduser())
        if info is not None:
            candidates.append((8, info))
    machine_id = _machine_id()
    bus_dir = _ibus_bus_dir(env)
    try:
        entries = sorted(os.scandir(bus_dir), key=lambda entry: entry.name)
    except OSError:
        entries = []
    wayland_display = env.get("WAYLAND_DISPLAY", "").strip()
    display_number = _x11_display_number(env.get("DISPLAY", ""))
    for entry in entries:
        if not entry.is_file():
            continue
        if machine_id and not entry.name.startswith(f"{machine_id}-"):
            continue
        info = _parse_ibus_bus_file(Path(entry.path))
        if info is None:
            continue
        score = 0
        if wayland_display and entry.name.endswith(f"-unix-{wayland_display}"):
            score += 4
        if display_number and entry.name.endswith(f"-unix-{display_number}"):
            score += 2
        candidates.append((score, info))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _running_process_names() -> set[str]:
    names: set[str] = set()
    try:
        entries = os.scandir("/proc")
    except OSError:
        return names
    with entries:
        for entry in entries:
            if not entry.name.isdigit():
                continue
            comm = _read_proc_comm(int(entry.name)).lower()
            if comm:
                names.add(comm)
    return names


def _ime_hints(env: Mapping[str, str]) -> set[str]:
    hints: set[str] = set()
    for key in ("QT_IM_MODULE", "QT_IM_MODULES", "GTK_IM_MODULE"):
        value = env.get(key, "").lower()
        for token in value.replace(":", ";").replace(",", ";").split(";"):
            token = token.strip().lstrip("@im=")
            if token.startswith("fcitx"):
                hints.add("fcitx")
            elif token == "ibus":
                hints.add("ibus")
    xmodifiers = env.get("XMODIFIERS", "").lower()
    if "@im=fcitx" in xmodifiers:
        hints.add("fcitx")
    elif "@im=ibus" in xmodifiers:
        hints.add("ibus")
    return hints


def _requested_ime_keys(env: Mapping[str, str]) -> list[str]:
    raw: list[str] = []
    modules = env.get("QT_IM_MODULES", "").strip()
    if modules:
        raw.extend(part.strip() for part in modules.split(";") if part.strip())
    module = env.get("QT_IM_MODULE", "").strip()
    if module:
        raw.append(module)
    return [part.split(":", 1)[0].strip().lower() for part in raw if part.strip()]


def _normalize_requested_ime_key(key: str, available: set[str]) -> str | None:
    if not key or key == "wayland":
        return None
    if key == "none":
        return "none"
    if key.startswith("fcitx"):
        for candidate in (key, "fcitx5", "fcitx"):
            if candidate in available:
                return candidate
        return None
    if key == "ibus":
        return "ibus" if "ibus" in available else None
    if key in ("compose", "xim"):
        return "compose" if "compose" in available or not available else None
    if key in available:
        return key
    return None


def _choose_ime(
    env: Mapping[str, str],
    available: set[str],
    processes: set[str],
    bus_file: IbusBusFile | None,
) -> tuple[str | None, IbusBusFile | None, str]:
    requested = _requested_ime_keys(env)
    for key in requested:
        if key == "none":
            return "none", None, "input method explicitly disabled by environment"
        normalized = _normalize_requested_ime_key(key, available)
        if normalized is not None:
            if normalized == "ibus":
                return "ibus", bus_file, f"preserved requested input method '{normalized}' for XWayland"
            return normalized, None, f"preserved requested input method '{normalized}' for XWayland"

    hints = _ime_hints(env)
    has_fcitx_process = bool(processes.intersection({"fcitx", "fcitx5"}))
    has_ibus_process = "ibus-daemon" in processes
    bus_is_fcitx = bus_file.is_fcitx if bus_file is not None else False
    fcitx_active = has_fcitx_process or bus_is_fcitx or "fcitx" in hints
    ibus_active = has_ibus_process or (bus_file is not None and not bus_is_fcitx) or "ibus" in hints

    if fcitx_active:
        if "fcitx5" in available:
            return "fcitx5", None, "Fcitx5 is active; selected the Fcitx5 Qt input context"
        if "fcitx" in available:
            return "fcitx", None, "Fcitx is active; selected the Fcitx Qt input context"
        if "ibus" in available:
            if bus_file is not None and bus_is_fcitx:
                return (
                    "ibus",
                    bus_file,
                    "Fcitx is active but no Fcitx Qt plugin is bundled; using its IBus-compatible bus",
                )
            return (
                "ibus",
                bus_file,
                "Fcitx is active but no Fcitx Qt plugin is bundled; trying the IBus Qt input context",
            )
        return None, None, "Fcitx is active but no compatible Qt input context plugin was found"

    if "ibus" in available:
        if bus_file is not None and not bus_is_fcitx:
            return "ibus", bus_file, "IBus is active; selected the IBus Qt input context"
        reason = "IBus is active; selected the IBus Qt input context" if ibus_active else "selected the default IBus Qt input context"
        return "ibus", bus_file, reason
    if "fcitx5" in available:
        return "fcitx5", None, "selected the Fcitx5 Qt input context"
    if "fcitx" in available:
        return "fcitx", None, "selected the Fcitx Qt input context"
    return None, None, "no compatible Qt input context plugin was found"


def _set_env(backup: dict[str, str | None], key: str, value: str | None) -> None:
    current = os.environ.get(key)
    if value is None:
        if key not in os.environ:
            return
    elif current == value:
        return
    if key not in backup:
        backup[key] = current
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value


def _restore_backup(backup: Mapping[str, str | None]) -> None:
    for key, original in backup.items():
        if key in (ACTIVE_ENV, BACKUP_ENV):
            continue
        if original is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = original


def _rollback_previous_injection() -> bool:
    raw_backup = os.environ.pop(BACKUP_ENV, None)
    os.environ.pop(ACTIVE_ENV, None)
    if not raw_backup:
        return False
    try:
        backup = json.loads(raw_backup)
    except ValueError:
        _add_report("warning", "Ignoring invalid X Compatible Mode environment backup")
        return False
    if not isinstance(backup, dict):
        _add_report("warning", "Ignoring invalid X Compatible Mode environment backup")
        return False
    _restore_backup(backup)
    _add_report("info", "Restored environment variables injected by the previous X Compatible Mode session")
    return True


def _sanitize_wayland_qt_modules(backup: dict[str, str | None]) -> None:
    modules = os.environ.get("QT_IM_MODULES")
    if modules:
        kept = [
            part
            for part in modules.split(";")
            if part.strip() and part.split(":", 1)[0].strip().lower() != "wayland"
        ]
        sanitized = ";".join(kept) if kept else None
        if sanitized != modules:
            _set_env(backup, "QT_IM_MODULES", sanitized)
    module = os.environ.get("QT_IM_MODULE", "")
    if module.split(":", 1)[0].strip().lower() == "wayland":
        _set_env(backup, "QT_IM_MODULE", None)


def _configure_input_method(backup: dict[str, str | None]) -> None:
    available = _available_ime_keys()
    if not available:
        _add_report(
            "warning",
            "No Qt platform input context plugins were detected; assuming the bundled IBus plugin",
        )
        available = {"ibus", "compose", "xim"}
    processes = _running_process_names()
    bus_file = _find_valid_ibus_bus_file(os.environ)
    chosen, chosen_bus, reason = _choose_ime(os.environ, available, processes, bus_file)
    if chosen == "none":
        _set_env(backup, "QT_IM_MODULE", "none")
        _set_env(backup, "QT_IM_MODULES", None)
        _add_report("info", f"X Compatible Mode input method: {reason}")
        return
    if chosen is None:
        _sanitize_wayland_qt_modules(backup)
        _add_report("warning", f"X Compatible Mode input method: {reason}")
        return

    _set_env(backup, "QT_IM_MODULE", chosen)
    _set_env(backup, "QT_IM_MODULES", None)
    if chosen == "ibus":
        if chosen_bus is not None:
            _set_env(backup, "IBUS_ADDRESS_FILE", str(chosen_bus.path))
        elif os.environ.get("IBUS_ADDRESS_FILE"):
            # A stale path prevents the Qt IBus plugin from trying its default lookup.
            _set_env(backup, "IBUS_ADDRESS_FILE", None)
        _set_env(backup, "GTK_IM_MODULE", "ibus")
        _set_env(backup, "XMODIFIERS", "@im=ibus")
    elif chosen in ("fcitx", "fcitx5"):
        _set_env(backup, "GTK_IM_MODULE", "fcitx")
        _set_env(backup, "XMODIFIERS", "@im=fcitx")
    elif chosen == "compose":
        for key in ("GTK_IM_MODULE", "XMODIFIERS"):
            value = os.environ.get(key, "").strip().lower()
            if value == "wayland" or value.endswith("=wayland"):
                _set_env(backup, key, None)
    bus_note = ""
    if chosen == "ibus" and chosen_bus is not None:
        bus_note = f" (bus file: {chosen_bus.path})"
    _add_report("info", f"X Compatible Mode input method: {reason}{bus_note}")


def apply_x11_compat_bootstrap(config_path: Path | None = None) -> bool:
    """Roll back stale injections and apply X Compatible Mode if configured.

    On GNOME Wayland sessions with XWayland available, an unset mode value
    (the default) is auto-enabled and a one-time notice is requested. An
    explicit false value is always respected.

    Must be called after ``CW_WORK_PATH`` has been set by dev launch options and
    before any Qt module is imported or ``QApplication`` is constructed.
    """
    global _x11_compat_active, _x11_compat_auto_enabled
    global _x11_compat_notice_pending, _bootstrapped

    _report.clear()
    _bootstrapped = True
    _x11_compat_auto_enabled = False
    _x11_compat_notice_pending = False
    _rollback_previous_injection()

    supported = detect_x11_compat_capability()
    setting = read_x11_compat_setting(config_path)
    stored_notice_pending = read_x11_compat_notice_pending(config_path)
    auto_enable = supported and setting is None and detect_gnome_session()
    enabled = setting is True or auto_enable
    if not supported:
        _x11_compat_active = False
        if enabled:
            _add_report(
                "warning",
                "X Compatible Mode is enabled, but this is not a Linux Wayland + XWayland session; keeping the default platform",
            )
        return False
    if not enabled:
        _x11_compat_active = False
        _add_report("info", "X Compatible Mode is disabled")
        return False

    backup: dict[str, str | None] = {}
    try:
        _set_env(backup, "QT_QPA_PLATFORM", "xcb")
        _configure_input_method(backup)
        if backup:
            os.environ[BACKUP_ENV] = json.dumps(backup, ensure_ascii=True, sort_keys=True)
        else:
            os.environ.pop(BACKUP_ENV, None)
        os.environ[ACTIVE_ENV] = "1"
    except Exception as error:
        _restore_backup(backup)
        os.environ.pop(BACKUP_ENV, None)
        os.environ.pop(ACTIVE_ENV, None)
        _x11_compat_active = False
        _x11_compat_auto_enabled = False
        _x11_compat_notice_pending = False
        _add_report("warning", f"Failed to apply X Compatible Mode: {error}")
        return False

    _x11_compat_active = True
    _x11_compat_auto_enabled = auto_enable
    _x11_compat_notice_pending = auto_enable or stored_notice_pending
    if auto_enable:
        _add_report(
            "info",
            "X Compatible Mode auto-enabled for the GNOME Wayland session: forcing Qt onto XWayland (QT_QPA_PLATFORM=xcb)",
        )
    else:
        _add_report(
            "info",
            "X Compatible Mode enabled: forcing Qt onto XWayland (QT_QPA_PLATFORM=xcb)",
        )
    return True
