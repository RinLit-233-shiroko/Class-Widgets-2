"""Prepare the writable workspace and move legacy data without overwriting files."""

from __future__ import annotations

import json
import shutil
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QLockFile

from .directories import (
    CACHE_PATH,
    CONFIGS_PATH,
    CUSTOM_AUDIO_PATH,
    INSTALL_PATH,
    LOGS_PATH,
    PLUGIN_CACHE_PATH,
    PLUGINS_PATH,
    RESOURCE_PATH,
    SCHEDULES_PATH,
    TEMP_PATH,
    THEMES_PATH,
    USE_LEGACY_WORK_LAYOUT,
    USE_XDG_LAYOUT,
    USER_WORK_PATH,
    WORK_PATH,
    WORK_PATH_OVERRIDDEN,
)

_LEGACY_DIRS = ("plugins", "themes", "configs")


class DataMigrationError(RuntimeError):
    """Migration needs attention; do not start with incomplete data."""


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _same_path(first: Path, second: Path) -> bool:
    try:
        if first.exists() and second.exists():
            return first.samefile(second)
    except OSError:
        pass
    return first.resolve(strict=False) == second.resolve(strict=False)


def _legacy_source(installation_path: Path, resource_path: Path) -> Path | None:
    candidates = list(dict.fromkeys((installation_path, resource_path)))
    found = [root for root in candidates if any(
        (root / name).exists() or _is_link(root / name) for name in _LEGACY_DIRS
    )]
    if len(found) > 1:
        raise DataMigrationError(f"Multiple legacy data locations found: {found}")
    return found[0] if found else None


def _validate_config_file(config_file: Path) -> None:
    if _is_link(config_file) or (config_file.exists() and not config_file.is_file()):
        raise DataMigrationError(f"Application configuration is not a regular file: {config_file}")
    if not config_file.exists():
        return
    from src.core.config.manager import RootConfig
    try:
        RootConfig.model_validate_json(config_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise DataMigrationError(f"Cannot read application configuration: {config_file}") from error


def _validate_work_config(work_path: Path) -> None:
    _validate_config_file(work_path / "configs" / "configs.json")


def _validate_source_directory(origin: Path) -> None:
    if _is_link(origin) or not origin.is_dir():
        raise DataMigrationError(f"Legacy data is not a regular directory: {origin}")
    if any(_is_link(entry) for entry in origin.rglob("*")):
        raise DataMigrationError(f"Legacy data contains links: {origin}")


def _validate_destination_directory(destination: Path) -> None:
    for entry in (destination, *destination.parents):
        if _is_link(entry):
            raise DataMigrationError(f"Application data directory is a link: {entry}")
    if destination.exists():
        if not destination.is_dir():
            raise DataMigrationError(
                f"Application data directory is not a regular directory: {destination}"
            )
        if any(_is_link(entry) for entry in destination.rglob("*")):
            raise DataMigrationError(f"Application data contains links: {destination}")


def _update_references(
    config_file: Path,
    *,
    legacy_cache_roots: list[Path],
    audio_roots: list[Path],
    audio_destination: Path,
    plugin_cache_path: Path = PLUGIN_CACHE_PATH,
) -> None:
    """Update moved archive paths and preserve selected app-owned audio."""
    if not config_file.is_file():
        return
    config = json.loads(config_file.read_text(encoding="utf-8"))
    modified = False
    cache_roots = [
        root for root in dict.fromkeys(legacy_cache_roots)
        if not _same_path(root, plugin_cache_path)
    ]
    for operation in config.get("plugins", {}).get("pending_operations", []):
        if not isinstance(operation, dict) or not isinstance(operation.get("archive_path"), str):
            continue
        archive = Path(operation["archive_path"])
        if not archive.is_absolute():
            continue
        for old_cache in cache_roots:
            if not archive.is_relative_to(old_cache):
                continue
            relative = archive.relative_to(old_cache)
            if ".." in relative.parts:
                raise DataMigrationError(f"Unsafe legacy archive reference: {archive}")
            operation["archive_path"] = str(plugin_cache_path / relative)
            modified = True
            break

    roots = list(dict.fromkeys(audio_roots))
    for key, sound in config.get("notifications", {}).get("level_sounds", {}).items():
        if not isinstance(sound, str) or not sound:
            continue
        candidate = Path(sound)
        relative = candidate
        if candidate.is_absolute():
            matching_roots = [
                root for root in roots
                if candidate.is_relative_to(root / "assets/audio")
            ]
            if not matching_roots:
                continue  # Leave external user-selected files alone.
            relative = candidate.relative_to(matching_roots[0] / "assets/audio")
        if relative.drive or relative.root or ".." in relative.parts:
            raise DataMigrationError(f"Unsafe legacy audio reference: {sound}")
        audio = next(
            (
                root / "assets/audio" / relative
                for root in roots
                if (root / "assets/audio" / relative).is_file()
            ),
            None,
        )
        if audio is None:
            continue
        destination = audio_destination / relative
        for path in (audio, destination):
            if any(_is_link(entry) for entry in (path, *path.parents)):
                raise DataMigrationError(f"Linked audio path: {path}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            shutil.copy2(audio, destination)  # Preserve built-in installation resources.
        if candidate.is_absolute():
            config["notifications"]["level_sounds"][key] = str(relative)
            modified = True
    if modified:
        temporary = config_file.with_suffix(".json.tmp")
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(config, stream, ensure_ascii=False, indent=4)
        temporary.replace(config_file)


def _prepare_data_directories(work_path: Path) -> None:
    for relative in ("configs/schedules", "plugins", "themes", "logs", "cache/plugin-cache", "temp", "audio"):
        destination = work_path
        for part in Path(relative).parts:
            destination = destination / part
            if _is_link(destination):
                raise DataMigrationError(f"Application data directory is a link: {destination}")
            destination.mkdir(exist_ok=True)
    _validate_work_config(work_path)


def _ensure_directory(path: Path) -> None:
    for entry in (path, *path.parents):
        if _is_link(entry):
            raise DataMigrationError(f"Application data directory is a link: {entry}")
    path.mkdir(parents=True, exist_ok=True)


_XDG_USER_DIRECTORIES = (
    CONFIGS_PATH,
    SCHEDULES_PATH,
    THEMES_PATH,
    PLUGINS_PATH,
    CUSTOM_AUDIO_PATH,
    CACHE_PATH,
    PLUGIN_CACHE_PATH,
    LOGS_PATH,
    TEMP_PATH,
)


def _validate_xdg_destinations() -> None:
    for path in _XDG_USER_DIRECTORIES:
        _validate_destination_directory(path)


def _prepare_xdg_directories() -> None:
    for path in _XDG_USER_DIRECTORIES:
        _ensure_directory(path)
    _validate_config_file(CONFIGS_PATH / "configs.json")


def _unused_path(path: Path) -> Path:
    if not path.exists() and not _is_link(path):
        return path
    index = 1
    while True:
        candidate = path.with_name(f"{path.name}.{index}")
        if not candidate.exists() and not _is_link(candidate):
            return candidate
        index += 1


def _merge_data_directory(
    source: Path,
    destination: Path,
    backup_root: Path,
    relative: Path = Path(),
) -> None:
    for entry in list(source.iterdir()):
        relative_path = relative / entry.name
        target = destination / entry.name
        if not target.exists() and not _is_link(target):
            shutil.move(str(entry), str(target))
            continue
        if _is_link(target):
            raise DataMigrationError(f"Application data directory is a link: {target}")
        if entry.is_dir() and target.is_dir():
            _merge_data_directory(entry, target, backup_root, relative_path)
            continue

        backup = _unused_path(backup_root / relative_path)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(entry), str(backup))

    with suppress(OSError):
        source.rmdir()


def _run_migrations(
    operations: list[tuple[str, Path, Path]],
    backup_root: Path,
) -> None:
    """Validate every source before moving anything, then merge into place."""
    pending: list[tuple[str, Path, Path]] = []
    for label, origin, destination in operations:
        if not origin.exists() and not _is_link(origin):
            continue
        if _same_path(origin, destination):
            continue
        _validate_source_directory(origin)
        _validate_destination_directory(destination)
        pending.append((label, origin, destination))

    for label, origin, destination in pending:
        destination.mkdir(parents=True, exist_ok=True)
        _merge_data_directory(origin, destination, backup_root / label)


def _prepare_unified_work_directory(
    installation_path: Path,
    resource_path: Path,
    work_path: Path,
) -> None:
    legacy_layout = (
        USE_LEGACY_WORK_LAYOUT
        and work_path == WORK_PATH
        and installation_path == INSTALL_PATH
    )
    if not legacy_layout and work_path.resolve() in (
        installation_path.resolve(),
        resource_path.resolve(),
    ):
        raise DataMigrationError("The writable workspace cannot be the installation directory")
    if any(_is_link(path) for path in (work_path, *work_path.parents)):
        raise DataMigrationError(f"The application data directory is a link: {work_path}")
    lock = QLockFile(str(work_path / ".data-migration.lock"))
    try:
        work_path.mkdir(parents=True, exist_ok=True)
        if not lock.tryLock(5000):
            raise DataMigrationError(f"Another instance is preparing application data in {work_path}")
        if not legacy_layout:
            source = _legacy_source(installation_path, resource_path)
            if source is not None:
                names = [
                    name for name in _LEGACY_DIRS
                    if (source / name).exists() or _is_link(source / name)
                ]
                _validate_work_config(source)
                _run_migrations(
                    [
                        (name, source / name, work_path / name)
                        for name in names
                    ],
                    work_path / "backup",
                )
                _update_references(
                    work_path / "configs" / "configs.json",
                    legacy_cache_roots=[
                        source / "configs" / "plugin-cache",
                    ],
                    audio_roots=[source, resource_path],
                    audio_destination=work_path / "audio",
                    plugin_cache_path=work_path / "configs" / "plugin-cache",
                )
        _prepare_data_directories(work_path)
    except (OSError, shutil.Error, ValueError) as error:
        raise DataMigrationError(f"Cannot prepare application data in {work_path}: {error}") from error
    finally:
        if lock.isLocked():
            lock.unlock()


def _prepare_xdg_work_directory(
    installation_path: Path,
    resource_path: Path,
) -> None:
    if any(_is_link(path) for path in (WORK_PATH, *WORK_PATH.parents)):
        raise DataMigrationError(f"The application data directory is a link: {WORK_PATH}")
    lock = QLockFile(str(WORK_PATH / ".data-migration.lock"))
    backup_root = WORK_PATH / "backup"
    try:
        WORK_PATH.mkdir(parents=True, exist_ok=True)
        if not lock.tryLock(5000):
            raise DataMigrationError(
                f"Another instance is preparing application data in {WORK_PATH}"
            )

        # Migrate the previous single-directory layout on Linux/BSD. Data
        # categories now live below their respective XDG base directories.
        _validate_xdg_destinations()
        _validate_destination_directory(backup_root)
        previous = USER_WORK_PATH
        previous_config = previous / "configs" / "configs.json"
        had_previous_config = previous_config.exists()
        _validate_config_file(previous_config)
        _run_migrations(
            [
                ("configs/plugin-cache", previous / "configs" / "plugin-cache", PLUGIN_CACHE_PATH),
                ("configs", previous / "configs", CONFIGS_PATH),
                ("cache", previous / "cache", CACHE_PATH),
                ("temp", previous / "temp", TEMP_PATH),
                ("logs", previous / "logs", LOGS_PATH),
                ("themes", previous / "themes", THEMES_PATH),
                ("plugins", previous / "plugins", PLUGINS_PATH),
                ("audio", previous / "audio", CUSTOM_AUDIO_PATH),
            ],
            backup_root,
        )

        source = _legacy_source(installation_path, resource_path)
        if source is not None:
            names = [
                name for name in _LEGACY_DIRS
                if (source / name).exists() or _is_link(source / name)
            ]
            _validate_work_config(source)
            _run_migrations(
                [
                    ("install/configs/plugin-cache", source / "configs" / "plugin-cache", PLUGIN_CACHE_PATH),
                    ("install/cache/plugin-cache", source / "cache" / "plugin-cache", PLUGIN_CACHE_PATH),
                    *[
                        (f"install/{name}", source / name, {
                            "configs": CONFIGS_PATH,
                            "themes": THEMES_PATH,
                            "plugins": PLUGINS_PATH,
                        }[name])
                        for name in names
                    ],
                ],
                backup_root,
            )

        if had_previous_config or source is not None:
            legacy_cache_roots = [
                previous / "configs" / "plugin-cache",
                previous / "cache" / "plugin-cache",
            ]
            audio_roots = [resource_path]
            if source is not None:
                legacy_cache_roots.extend([
                    source / "configs" / "plugin-cache",
                    source / "cache" / "plugin-cache",
                ])
                audio_roots.insert(0, source)
            audio_roots.append(installation_path)
            _update_references(
                CONFIGS_PATH / "configs.json",
                legacy_cache_roots=legacy_cache_roots,
                audio_roots=audio_roots,
                audio_destination=CUSTOM_AUDIO_PATH,
            )
        _prepare_xdg_directories()
    except (OSError, shutil.Error, ValueError) as error:
        raise DataMigrationError(f"Cannot prepare application data in {WORK_PATH}: {error}") from error
    finally:
        if lock.isLocked():
            lock.unlock()


def prepare_work_directory(
    *,
    installation_path: Path = INSTALL_PATH,
    resource_path: Path = RESOURCE_PATH,
    work_path: Path = WORK_PATH,
) -> None:
    """Move legacy directories before AppCentral creates any user data."""
    if WORK_PATH_OVERRIDDEN:
        try:
            work_path.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(work_path / ".data-migration.lock"))
            if not lock.tryLock(5000):
                raise DataMigrationError(
                    f"Another instance is preparing application data in {work_path}"
                )
            try:
                _prepare_data_directories(work_path)
            finally:
                if lock.isLocked():
                    lock.unlock()
        except (OSError, shutil.Error, ValueError) as error:
            raise DataMigrationError(
                f"Cannot prepare application data in {work_path}: {error}"
            ) from error
        return

    if USE_XDG_LAYOUT and work_path == WORK_PATH:
        _prepare_xdg_work_directory(installation_path, resource_path)
        return

    _prepare_unified_work_directory(installation_path, resource_path, work_path)
