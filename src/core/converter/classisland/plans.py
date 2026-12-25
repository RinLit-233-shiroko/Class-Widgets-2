from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import lcm
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from src.core.schedule.model import Entry, EntryType, Subject
from src.core.utils import generate_id, get_random_subject_color

from .models import (
    DEFAULT_GROUP_ID,
    DEFAULT_SUBJECT_ICON,
    GLOBAL_GROUP_ID,
    ClassIslandClassInfo,
    ClassIslandClassPlanGroup,
    ClassIslandProfile,
    ClassIslandSubject,
    ClassIslandTimeLayout,
    ClassIslandTimeLayoutItem,
    _item_time,
    _load_profile,
    _normalize_color,
    _normalize_id,
    _subject_id,
)
from .rules import (
    _BasePattern,
    _RuleSpec,
    _base_pattern,
    _base_period,
    _make_rule_spec,
)


@dataclass
class _LayoutEntry:
    time_type: int
    start: str
    end: str
    title: Optional[str]
    class_index: Optional[int]


@dataclass
class _LayoutInfo:
    layout_id: str
    name: str
    items: list[_LayoutEntry]
    class_items: list[ClassIslandTimeLayoutItem]
    signature: tuple[tuple[int, str, str, Optional[str]], ...]


@dataclass
class _Candidate:
    plan_id: str
    name: str
    order: int
    layout: _LayoutInfo
    rule: _RuleSpec
    classes: list[ClassIslandClassInfo]
    base_pattern: Optional[_BasePattern]
    base_cells: frozenset[tuple[int, int]] = frozenset()


def _layout_info(layout_id: str, layout: ClassIslandTimeLayout) -> _LayoutInfo:
    items: list[_LayoutEntry] = []
    class_items: list[ClassIslandTimeLayoutItem] = []
    class_index = 0
    for item in layout.Layouts:
        start = _item_time(item, "StartTime", "StartSecond")
        end = _item_time(item, "EndTime", "EndSecond")
        time_type = item.TimeType
        if time_type == 0:
            current_class_index = class_index
            class_index += 1
            class_items.append(item)
            if not start or not end or end <= start:
                continue
            items.append(_LayoutEntry(0, start, end, None, current_class_index))
        elif time_type == 1:
            if not start or not end or end <= start:
                continue
            items.append(_LayoutEntry(1, start, end, item.BreakName or None, None))
        elif time_type == 2:
            logger.warning(
                "ClassIsland divider time points cannot be represented in CW2 and will be skipped."
            )
        elif time_type == 3:
            if not start or not end or end <= start:
                continue
            title = (item.ActionSet or {}).get("Name") or "活动"
            items.append(_LayoutEntry(3, start, end, title, None))
        else:
            logger.warning(f"Unknown ClassIsland time point type {time_type}; skipped.")
    items.sort(key=lambda entry: (entry.start, entry.end))
    signature = tuple(
        (entry.time_type, entry.start, entry.end, entry.title)
        for entry in items
    )
    return _LayoutInfo(
        layout_id=layout_id,
        name=layout.Name,
        items=items,
        class_items=class_items,
        signature=signature,
    )


def _group_maps(
    profile: ClassIslandProfile,
) -> tuple[dict[str, ClassIslandClassPlanGroup], set[str]]:
    groups: dict[str, ClassIslandClassPlanGroup] = {}
    for group_id, group in profile.ClassPlanGroups.items():
        groups[_normalize_id(group_id)] = group
    if DEFAULT_GROUP_ID not in groups:
        groups[DEFAULT_GROUP_ID] = ClassIslandClassPlanGroup(Name="默认")
    if GLOBAL_GROUP_ID not in groups:
        groups[GLOBAL_GROUP_ID] = ClassIslandClassPlanGroup(
            Name="全局课表群", IsGlobal=True
        )
    global_ids = {
        group_id
        for group_id, group in groups.items()
        if group.IsGlobal or group_id == GLOBAL_GROUP_ID
    }
    return groups, global_ids


def _ordinary_groups(
    profile: ClassIslandProfile,
) -> tuple[dict[str, ClassIslandClassPlanGroup], list[str]]:
    groups, global_ids = _group_maps(profile)
    ordinary = [group_id for group_id in groups if group_id not in global_ids]
    if not ordinary:
        ordinary = [GLOBAL_GROUP_ID]
    return groups, ordinary


def _resolve_group_id(profile: ClassIslandProfile, group_id: Optional[str]) -> str:
    groups, ordinary = _ordinary_groups(profile)
    requested = _normalize_id(group_id)
    if requested:
        if requested not in groups:
            raise ValueError(f"ClassIsland class plan group not found: {group_id}")
        return requested
    selected = _normalize_id(profile.SelectedClassPlanGroupId)
    if selected in ordinary:
        return selected
    if selected in groups and selected not in {GLOBAL_GROUP_ID}:
        return selected
    return ordinary[0]


def _collect_candidates(
    profile: ClassIslandProfile,
    selected_group_id: str,
    start_date: Optional[date] = None,
) -> tuple[list[_Candidate], dict[str, _LayoutInfo]]:
    layouts: dict[str, ClassIslandTimeLayout] = {
        _normalize_id(layout_id): layout
        for layout_id, layout in profile.TimeLayouts.items()
    }
    layout_infos: dict[str, _LayoutInfo] = {}
    candidates: list[_Candidate] = []
    for order, (plan_id, plan) in enumerate(profile.ClassPlans.items()):
        if plan.IsOverlay or not plan.IsEnabled:
            continue
        group_id = _normalize_id(plan.AssociatedGroup) or DEFAULT_GROUP_ID
        if group_id != selected_group_id:
            continue
        layout_id = _normalize_id(plan.TimeLayoutId)
        layout = layouts.get(layout_id)
        if layout is None:
            logger.warning(
                f"ClassIsland class plan {plan.Name!r} references a missing time layout; skipped."
            )
            continue
        if layout_id not in layout_infos:
            layout_infos[layout_id] = _layout_info(layout_id, layout)
        candidate = _Candidate(
            plan_id=plan_id,
            name=plan.Name or plan_id,
            order=order,
            layout=layout_infos[layout_id],
            rule=_make_rule_spec(plan.TimeRule),
            classes=list(plan.Classes),
            base_pattern=None,
        )
        candidates.append(candidate)
    candidates.sort(key=lambda candidate: candidate.order)
    if start_date is None:
        return candidates, layout_infos
    max_week_cycle = 1
    for candidate in candidates:
        period = _base_period(candidate.rule)
        candidate.base_pattern = _base_pattern(candidate.rule, start_date)
        if candidate.base_pattern is not None and period is not None:
            max_week_cycle = lcm(max_week_cycle, period)
    for candidate in candidates:
        if candidate.base_pattern is not None:
            candidate.base_cells = candidate.base_pattern.positions(max_week_cycle)
    return candidates, layout_infos


def _max_week_cycle_for_group(profile: ClassIslandProfile, group_id: str) -> int:
    candidates, _ = _collect_candidates(profile, group_id)
    max_week_cycle = 1
    for candidate in candidates:
        period = _base_period(candidate.rule)
        if period is not None:
            max_week_cycle = lcm(max_week_cycle, period)
    return max_week_cycle


def list_groups(path: str | Path) -> list[dict[str, Any]]:
    profile = _load_profile(path)
    groups, ordinary = _ordinary_groups(profile)
    selected = _normalize_id(profile.SelectedClassPlanGroupId)
    result: list[dict[str, Any]] = []
    for group_id in ordinary:
        group = groups[group_id]
        candidates, _ = _collect_candidates(profile, group_id)
        result.append(
            {
                "id": group_id,
                "name": group.Name
                or ("全局课表群" if group_id == GLOBAL_GROUP_ID else group_id),
                "isGlobal": group.IsGlobal or group_id == GLOBAL_GROUP_ID,
                "isSelected": group_id == selected,
                "planCount": len(candidates),
                "maxWeekCycle": _max_week_cycle_for_group(profile, group_id),
            }
        )
    return result


def _subject_for_slot(candidate: _Candidate, class_index: int) -> Optional[str]:
    class_info = candidate.classes[class_index] if class_index < len(candidate.classes) else None
    if class_info is not None and not class_info.IsEnabled:
        return None
    subject_id = _subject_id(class_info.SubjectId if class_info is not None else None)
    if not subject_id and class_index < len(candidate.layout.class_items):
        subject_id = _subject_id(candidate.layout.class_items[class_index].DefaultClassId)
    return subject_id


def _referenced_subject_ids(candidates: list[_Candidate]) -> set[str]:
    referenced: set[str] = set()
    for candidate in candidates:
        for class_index in range(len(candidate.layout.class_items)):
            subject_id = _subject_for_slot(candidate, class_index)
            if subject_id:
                referenced.add(subject_id)
    return referenced


def _make_subject(subject_id: str, source: Optional[ClassIslandSubject]) -> Subject:
    if source is None:
        return Subject(
            id=subject_id,
            name="未知科目",
            icon=DEFAULT_SUBJECT_ICON,
            color=get_random_subject_color(),
            isLocalClassroom=True,
        )
    icon = source.Icon or DEFAULT_SUBJECT_ICON
    if icon.startswith("lucide("):
        icon = DEFAULT_SUBJECT_ICON
    return Subject(
        id=subject_id,
        name=source.Name or subject_id,
        simplifiedName=source.Initial or None,
        teacher=source.TeacherName or None,
        icon=icon,
        color=_normalize_color(source.ColorHex),
        location=source.Location or None,
        isLocalClassroom=not source.IsOutDoor,
    )


def _build_subjects(
    profile: ClassIslandProfile,
    candidates: list[_Candidate],
) -> list[Subject]:
    source_by_id: dict[str, Optional[ClassIslandSubject]] = {}
    ordered_ids: list[str] = []
    for subject_id, subject in profile.Subjects.items():
        normalized = _subject_id(subject_id)
        if not normalized or normalized in source_by_id:
            continue
        source_by_id[normalized] = subject
        ordered_ids.append(normalized)
    for subject_id in sorted(_referenced_subject_ids(candidates)):
        if subject_id not in source_by_id:
            source_by_id[subject_id] = None
            ordered_ids.append(subject_id)
    return [
        _make_subject(subject_id, source_by_id.get(subject_id))
        for subject_id in ordered_ids
    ]


def _skeleton_entries(layout: _LayoutInfo) -> tuple[list[Entry], dict[int, str]]:
    entries: list[Entry] = []
    slot_entry_ids: dict[int, str] = {}
    for item in layout.items:
        entry_id = generate_id("entry")
        if item.time_type == 0:
            if item.class_index is not None:
                slot_entry_ids[item.class_index] = entry_id
            entries.append(
                Entry(
                    id=entry_id,
                    type=EntryType.CLASS,
                    startTime=item.start,
                    endTime=item.end,
                    subjectId=None,
                    title=None,
                )
            )
        elif item.time_type == 1:
            entries.append(
                Entry(
                    id=entry_id,
                    type=EntryType.BREAK,
                    startTime=item.start,
                    endTime=item.end,
                    subjectId=None,
                    title=item.title,
                )
            )
        elif item.time_type == 3:
            entries.append(
                Entry(
                    id=entry_id,
                    type=EntryType.ACTIVITY,
                    startTime=item.start,
                    endTime=item.end,
                    subjectId=None,
                    title=item.title,
                )
            )
    return entries, slot_entry_ids


def _direct_entries(candidate: _Candidate) -> list[Entry]:
    entries: list[Entry] = []
    for item in candidate.layout.items:
        entry_id = generate_id("entry")
        if item.time_type == 0:
            class_index = item.class_index if item.class_index is not None else -1
            entries.append(
                Entry(
                    id=entry_id,
                    type=EntryType.CLASS,
                    startTime=item.start,
                    endTime=item.end,
                    subjectId=_subject_for_slot(candidate, class_index)
                    if class_index >= 0
                    else None,
                    title=None,
                )
            )
        elif item.time_type == 1:
            entries.append(
                Entry(
                    id=entry_id,
                    type=EntryType.BREAK,
                    startTime=item.start,
                    endTime=item.end,
                    subjectId=None,
                    title=item.title,
                )
            )
        elif item.time_type == 3:
            entries.append(
                Entry(
                    id=entry_id,
                    type=EntryType.ACTIVITY,
                    startTime=item.start,
                    endTime=item.end,
                    subjectId=None,
                    title=item.title,
                )
            )
    return entries
