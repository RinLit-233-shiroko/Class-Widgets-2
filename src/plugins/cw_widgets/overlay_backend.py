from __future__ import annotations

import json
import os
import time
from pathlib import Path

from loguru import logger
from PySide6.QtCore import QObject, Signal, Slot

from src.core.storage.directories import CONFIGS_PATH

_OVERLAY_WIDGET_ID = "classwidgets.overlay"


def _data_dir() -> Path:
    d = CONFIGS_PATH / "overlay"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class OverlayBackend(QObject):
    membersChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._store: dict[str, dict] = {}
        data_dir = _data_dir()
        self._members_file = data_dir / ".overlay_members.json"
        self._settings_file = data_dir / ".overlay_member_settings.json"
        self._load_members()
        self._load_member_settings()

    def _group(self, instance_id) -> dict:
        gid = str(instance_id or "").strip() or "default"
        return self._store.setdefault(gid, {"members": [], "settings": {}})

    @Slot(str, result=list)
    def getMembers(self, instance_id: str) -> list:
        return [dict(m) for m in self._group(instance_id)["members"]]

    @Slot(str, str, result=str)
    def addMember(self, instance_id: str, widget_id: str) -> str:
        wid = widget_id.strip()
        if not wid or wid == _OVERLAY_WIDGET_ID:
            return ""
        grp = self._group(instance_id)
        key = f"{wid}#{int(time.time() * 1000)}"
        grp["members"].append({"key": key, "typeId": wid})
        self._save_members()
        self.membersChanged.emit()
        logger.info(f"[overlay] {instance_id} added member: {key}")
        return key

    @Slot(str, str)
    def removeMember(self, instance_id: str, key: str) -> None:
        k = str(key).strip()
        grp = self._group(instance_id)
        for m in grp["members"]:
            if m["key"] == k:
                grp["members"].remove(m)
                grp["settings"].pop(k, None)
                self._save_members()
                self._save_member_settings()
                self.membersChanged.emit()
                logger.info(f"[overlay] {instance_id} removed member: {k}")
                return

    @Slot(str, str, result=dict)
    def getMemberSettings(self, instance_id: str, key: str) -> dict:
        grp = self._group(instance_id)
        return dict(grp["settings"].get(str(key), {}))

    @Slot(str, str, dict)
    def saveMemberSettings(self, instance_id: str, key: str, settings: dict) -> None:
        k = str(key).strip()
        if not k:
            return
        grp = self._group(instance_id)
        grp["settings"][k] = dict(settings or {})
        self._save_member_settings()

    def _load_members(self) -> None:
        try:
            if not self._members_file.exists():
                return
            data = json.loads(self._members_file.read_text(encoding="utf-8"))
            for gid, obj in (data.get("instances") or {}).items():
                raw = obj.get("members") if isinstance(obj, dict) else []
                members = []
                seen = set()
                for x in raw or []:
                    if not isinstance(x, dict):
                        continue
                    wid = str(x.get("typeId", "")).strip()
                    if not wid or wid == _OVERLAY_WIDGET_ID:
                        continue
                    key = str(x.get("key") or "").strip() or f"{wid}#{int(time.time() * 1000)}"
                    if key in seen:
                        continue
                    seen.add(key)
                    members.append({"key": key, "typeId": wid})
                self._store[str(gid)] = {"members": members, "settings": {}}
        except (OSError, ValueError, AttributeError) as e:
            logger.warning(f"[overlay] Failed to load member list: {e}")
            self._store = {}

    def _load_member_settings(self) -> None:
        try:
            if not self._settings_file.exists():
                return
            data = json.loads(self._settings_file.read_text(encoding="utf-8"))
            for gid, obj in (data.get("instances") or {}).items():
                entry = self._store.setdefault(str(gid), {"members": [], "settings": {}})
                raw = obj.get("settings") if isinstance(obj, dict) else {}
                for k, v in (raw or {}).items():
                    if isinstance(v, dict):
                        entry["settings"][str(k)] = dict(v)
        except (OSError, ValueError, AttributeError) as e:
            logger.warning(f"[overlay] Failed to load member settings: {e}")

    def _save_members(self) -> None:
        payload = {"instances": {gid: {"members": v["members"]} for gid, v in self._store.items()}}
        try:
            _atomic_write_json(self._members_file, payload)
        except OSError as e:
            logger.warning(f"[overlay] Failed to save member list: {e}")

    def _save_member_settings(self) -> None:
        payload = {"instances": {gid: {"settings": v["settings"]} for gid, v in self._store.items()}}
        try:
            _atomic_write_json(self._settings_file, payload)
        except OSError as e:
            logger.warning(f"[overlay] Failed to save member settings: {e}")
