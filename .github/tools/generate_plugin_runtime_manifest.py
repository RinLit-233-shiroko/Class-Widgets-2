#!/usr/bin/env python3
"""从冻结产物生成插件运行时依赖清单。

pyproject.toml 只说明要安装哪些依赖，PyInstaller 会按实际 import 裁剪。
所以这里在构建完成后核对 PYZ/dist，只保留真正进了产物的包。
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import re
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = 1
MANIFEST_KIND = "class-widgets-2-plugin-runtime"


class ManifestGenerationError(RuntimeError):
    """Raised when the runtime manifest cannot be generated reliably."""


def _read_version_constant(source: str, name: str) -> str:
    match = re.search(
        rf"^{re.escape(name)}\s*=\s*['\"]([^'\"]+)['\"]",
        source,
        flags=re.MULTILINE,
    )
    if match is None:
        raise ManifestGenerationError(f"Could not find {name} in src/__init__.py")
    return match.group(1)


def _load_project_requirements(project_root: Path) -> list[str]:
    pyproject = project_root / "pyproject.toml"
    try:
        import tomllib
    except ModuleNotFoundError as error:  # pragma: no cover - Python < 3.11 fallback
        raise ManifestGenerationError("Python 3.11 or newer is required") from error

    with pyproject.open("rb") as handle:
        data = tomllib.load(handle)

    dependencies = data.get("project", {}).get("dependencies", [])
    if not isinstance(dependencies, list) or not all(
        isinstance(item, str) for item in dependencies
    ):
        raise ManifestGenerationError("project.dependencies must be a list of strings")
    return dependencies


def _marker_applies(marker: object, extras: Iterable[str] | None) -> bool:
    if marker is None:
        return True
    markers = tuple(extras or ())
    candidates = markers or ("",)
    return any(marker.evaluate({"extra": extra}) for extra in candidates)  # type: ignore[attr-defined]


def collect_runtime_distributions(
    requirements: Iterable[str],
) -> dict[str, importlib.metadata.Distribution]:
    """Return the runtime dependency closure; dev groups are not included."""

    queue: deque[tuple[Requirement, frozenset[str] | None]] = deque()
    for raw in requirements:
        try:
            queue.append((Requirement(raw), None))
        except InvalidRequirement as error:
            raise ManifestGenerationError(f"Invalid project requirement {raw!r}: {error}") from error

    selected: dict[str, importlib.metadata.Distribution] = {}
    active_extras: dict[str, set[str]] = defaultdict(set)

    while queue:
        requirement, parent_extras = queue.popleft()
        if not _marker_applies(requirement.marker, parent_extras):
            continue

        canonical = canonicalize_name(requirement.name)
        try:
            distribution = selected.get(canonical) or importlib.metadata.distribution(
                requirement.name
            )
        except importlib.metadata.PackageNotFoundError as error:
            raise ManifestGenerationError(
                f"Runtime dependency is not installed in this environment: {requirement.name}"
            ) from error

        try:
            installed_version = Version(distribution.version)
        except InvalidVersion as error:
            raise ManifestGenerationError(
                f"Distribution {requirement.name} has invalid version {distribution.version!r}"
            ) from error

        if not requirement.specifier.contains(installed_version, prereleases=True):
            raise ManifestGenerationError(
                f"{requirement} is not satisfied by installed "
                f"{requirement.name} {distribution.version}"
            )

        requested_extras = set(requirement.extras)
        new_extras = requested_extras - active_extras[canonical]
        first_visit = canonical not in selected
        if not first_visit and not new_extras:
            continue

        selected[canonical] = distribution
        active_extras[canonical].update(requested_extras)

        for raw_child in distribution.requires or []:
            try:
                child = Requirement(raw_child)
            except InvalidRequirement as error:
                raise ManifestGenerationError(
                    f"{requirement.name} has an invalid Requires-Dist entry {raw_child!r}: {error}"
                ) from error
            queue.append((child, frozenset(active_extras[canonical])))

    return selected


def _distribution_top_level_modules(
    distribution: importlib.metadata.Distribution,
) -> tuple[str, ...]:
    """Return importable top-level module names derived from RECORD."""

    modules: set[str] = set()
    for record in distribution.files or []:
        parts = record.parts
        if not parts:
            continue
        head = parts[0]
        if not head or head in {"..", ".", "__pycache__"}:
            continue
        if head.endswith((".dist-info", ".data")):
            continue
        if len(parts) > 1:
            module = head
        else:
            module = head
            for suffix in (".py", ".pyc", ".pyd", ".so"):
                if module.endswith(suffix):
                    module = module[: -len(suffix)]
                    break
            else:
                continue
        module = module.split(".", 1)[0]
        if module.isidentifier():
            modules.add(module)

    if not modules:
        top_level = distribution.read_text("top_level.txt") or ""
        for line in top_level.splitlines():
            name = line.strip().replace("\\", "/").split("/", 1)[0]
            if name.isidentifier():
                modules.add(name)

    return tuple(sorted(modules))


def _modules_from_pyz(pyz_path: Path) -> set[str]:
    """Read top-level module names from a PyInstaller PYZ archive."""

    try:
        from PyInstaller.archive.readers import ZlibArchiveReader
    except ImportError as error:
        raise ManifestGenerationError(
            "PyInstaller is required to inspect the frozen archive. "
            "Run this script in the same environment used for the PyInstaller build."
        ) from error

    try:
        reader = ZlibArchiveReader(str(pyz_path))
        try:
            toc = reader.toc
        finally:
            close = getattr(reader, "close", None)
            if close is not None:
                close()
    except Exception as error:
        raise ManifestGenerationError(f"Could not read PyInstaller archive {pyz_path}: {error}") from error

    modules: set[str] = set()
    for name in toc:
        if isinstance(name, tuple):
            name = name[0]
        module = str(name)
        if not module:
            continue
        modules.add(module.split(".", 1)[0])
    return modules


def _modules_from_bundle(bundle_dir: Path) -> set[str]:
    """Collect top-level module-like names from the frozen bundle directory."""

    modules: set[str] = set()
    if not bundle_dir.exists():
        raise ManifestGenerationError(f"Frozen bundle directory does not exist: {bundle_dir}")

    suffixes = (".py", ".pyc", ".pyd", ".so", ".dll")
    for root, directories, files in os.walk(bundle_dir):
        for name in directories:
            module = name.split(".", 1)[0]
            if module.isidentifier():
                modules.add(module)
        for name in files:
            if not name.endswith(suffixes):
                continue
            stem = name.split(".", 1)[0]
            if stem.isidentifier():
                modules.add(stem)
        # Prune caches while walking large PySide6 bundles.
        directories[:] = [name for name in directories if name != "__pycache__"]
    return modules


def _find_frozen_artifacts(project_root: Path) -> tuple[Path, Path]:
    build_root = project_root / "build"
    matches = sorted(build_root.glob("*/PYZ-*.pyz")) if build_root.is_dir() else []
    if len(matches) != 1:
        raise ManifestGenerationError(
            "Could not determine the PyInstaller PYZ archive under build/. "
            "Pass --pyz explicitly."
        )
    pyz_path = matches[0]

    candidates = [
        project_root / "dist" / "Class Widgets 2.app",
        project_root / "dist" / "Class Widgets 2",
    ]
    bundle_matches = [candidate for candidate in candidates if candidate.exists()]
    if not bundle_matches:
        raise ManifestGenerationError(
            "Could not determine the PyInstaller output directory under dist/. "
            "Pass --bundle-dir explicitly."
        )
    return pyz_path, bundle_matches[0]


def build_manifest(project_root: Path, pyz_path: Path, bundle_dir: Path) -> dict[str, object]:
    init_source = (project_root / "src" / "__init__.py").read_text(encoding="utf-8")
    host_version = _read_version_constant(init_source, "__version__")
    plugin_api_version = _read_version_constant(init_source, "__plugin_api_version__")

    requirements = _load_project_requirements(project_root)
    runtime_distributions = collect_runtime_distributions(requirements)

    frozen_modules = _modules_from_pyz(pyz_path) | _modules_from_bundle(bundle_dir)

    provides: dict[str, dict[str, object]] = {}
    omitted: list[str] = []
    for canonical_name, distribution in sorted(runtime_distributions.items()):
        top_level = _distribution_top_level_modules(distribution)
        if not top_level:
            omitted.append(canonical_name)
            continue
        missing = [module for module in top_level if module not in frozen_modules]
        if missing:
            omitted.append(canonical_name)
            continue
        try:
            Version(distribution.version)
        except InvalidVersion as error:
            raise ManifestGenerationError(
                f"Distribution {canonical_name} has invalid version {distribution.version!r}"
            ) from error
        provides[canonical_name] = {
            "version": distribution.version,
            "top_level": list(top_level),
        }

    if omitted:
        print(
            "Runtime dependencies not advertised by the frozen artifact: " + ", ".join(omitted),
            file=sys.stderr,
        )

    if not provides:
        raise ManifestGenerationError(
            "No runtime distributions could be verified in the frozen artifact. "
            "Refusing to emit an empty host manifest."
        )

    return {
        "schema": SCHEMA_VERSION,
        "kind": MANIFEST_KIND,
        "host_version": host_version,
        "plugin_api_version": plugin_api_version,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": {
            "implementation": sys.implementation.name,
            "version": f"{sys.version_info.major}.{sys.version_info.minor}",
            "platform": sys.platform,
            "machine": platform.machine().lower(),
        },
        "provides": provides,
    }


def _write_json(path: Path, data: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--pyz", type=Path, default=None)
    parser.add_argument("--bundle-dir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    project_root = args.project_root.resolve()
    try:
        default_pyz: Path | None = None
        default_bundle: Path | None = None
        if args.pyz is None or args.bundle_dir is None:
            default_pyz, default_bundle = _find_frozen_artifacts(project_root)
        pyz_path = (args.pyz or default_pyz).resolve()  # type: ignore[union-attr]
        bundle_dir = (args.bundle_dir or default_bundle).resolve()  # type: ignore[union-attr]
        if not pyz_path.is_file():
            raise ManifestGenerationError(f"PYZ archive not found: {pyz_path}")
        manifest = build_manifest(project_root, pyz_path, bundle_dir)
        output = (args.output or (project_root / "plugin-runtime.json")).resolve()
        _write_json(output, manifest)
    except ManifestGenerationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(
        f"Wrote {output} | host {manifest['host_version']} | "
        f"API {manifest['plugin_api_version']} | "
        f"{len(manifest['provides'])} runtime distributions"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
