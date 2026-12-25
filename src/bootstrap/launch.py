"""Bootstrap launch options used by ``cw-plugin dev run``.

This module is intentionally limited to the standard library so it can be
imported before Qt and the rest of the application are initialized.
"""

from __future__ import annotations

import os
import sys
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path


def wait_for_process_exit(arguments: list[str]) -> list[str]:
    """Wait for the previous CW2 process before initializing Qt and plugins."""
    if "--wait-for-pid" not in arguments:
        return arguments

    index = arguments.index("--wait-for-pid")
    try:
        pid = int(arguments[index + 1])
    except (IndexError, ValueError):
        return arguments[:index] + arguments[index + 2 :]

    remaining = arguments[:index] + arguments[index + 2 :]
    if pid == os.getpid():
        return remaining

    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return remaining
        except PermissionError:
            pass
        time.sleep(0.1)


@dataclass
class DevLaunchOptions:
    plugin_dirs: list[Path] = field(default_factory=list)
    work_dir: Path | None = None
    dev_console: bool = False
    show_version: bool = False


def _take_value(argv: list[str], index: int, option: str) -> tuple[str, int]:
    argument = argv[index]
    prefix = f"{option}="
    if argument.startswith(prefix):
        value = argument[len(prefix) :]
        if not value:
            raise SystemExit(f"{option} requires a value")
        return value, index + 1
    if index + 1 >= len(argv):
        raise SystemExit(f"{option} requires a value")
    return argv[index + 1], index + 2


def parse_dev_launch_args(argv: list[str] | None = None) -> DevLaunchOptions:
    arguments = list(sys.argv[1:] if argv is None else argv)
    options = DevLaunchOptions()
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--version":
            options.show_version = True
            index += 1
        elif argument == "--dev-console":
            options.dev_console = True
            index += 1
        elif argument == "--plugin-dir" or argument.startswith("--plugin-dir="):
            value, index = _take_value(arguments, index, "--plugin-dir")
            options.plugin_dirs.append(Path(value).expanduser().absolute())
        elif argument == "--work-dir" or argument.startswith("--work-dir="):
            value, index = _take_value(arguments, index, "--work-dir")
            options.work_dir = Path(value).expanduser().absolute()
        else:
            index += 1
    return options


def get_dev_launch_options() -> DevLaunchOptions:
    return parse_dev_launch_args()


def handle_version_request(options: DevLaunchOptions) -> None:
    if not options.show_version:
        return
    if sys.stdout is None or sys.stderr is None:
        ensure_console_streams()
    from src import __plugin_api_version__, __version__

    print(f"Class Widgets 2 {__version__}")
    print(f"Plugin API {__plugin_api_version__}")
    raise SystemExit(0)


def ensure_console_streams() -> bool:
    if sys.platform != "win32":
        return False
    if sys.stdout is not None and sys.stderr is not None:
        return True

    import ctypes
    import msvcrt

    kernel32 = ctypes.windll.kernel32
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    kernel32.GetConsoleWindow.restype = ctypes.c_void_p
    invalid_handle = ctypes.c_void_p(-1).value

    def stream_from_handle(std_id: int):
        handle = kernel32.GetStdHandle(std_id)
        if not handle or handle == invalid_handle:
            return None
        try:
            descriptor = msvcrt.open_osfhandle(handle, os.O_WRONLY)
            return open(
                descriptor,
                "w",
                encoding="utf-8",
                errors="replace",
                buffering=1,
            )
        except OSError:
            return None

    if sys.stdout is None:
        sys.stdout = stream_from_handle(-11)
    if sys.stderr is None:
        sys.stderr = stream_from_handle(-12)
    if sys.stdout is not None and sys.stderr is not None:
        return True

    if not kernel32.GetConsoleWindow() and not kernel32.AttachConsole(-1):
        kernel32.AllocConsole()

    def open_console_stream():
        return open(
            "CONOUT$",
            "w",
            encoding="utf-8",
            errors="replace",
            buffering=1,
        )

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            with suppress(OSError):
                setattr(sys, name, open_console_stream())
    return sys.stdout is not None or sys.stderr is not None


def apply_dev_launch_options(options: DevLaunchOptions) -> None:
    if options.work_dir is not None:
        os.environ["CW_WORK_PATH"] = str(options.work_dir)
    if options.dev_console:
        ensure_console_streams()
