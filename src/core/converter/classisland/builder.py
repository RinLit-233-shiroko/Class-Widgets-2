from __future__ import annotations

from datetime import date, datetime, timedelta
from math import lcm
from pathlib import Path
from typing import Optional

from loguru import logger

from src.core.schedule.model import (
    ScheduleData,
    Timeline,
    Timetable,
    WeekRule,
)
from src.core.utils import generate_id

from ..common import build_meta
from .models import _load_profile, _start_date_value
from .plans import (
    _Candidate,
    _LayoutInfo,
    _build_subjects,
    _collect_candidates,
    _direct_entries,
    _resolve_group_id,
    _skeleton_entries,
    _subject_for_slot,
)
from .rules import (
    _base_period,
    _cycle_position,
    _rule_covers_position,
    _rule_key,
    _rule_priority,
    _week_rule_variants,
)


def _winner_for_cell(
    candidates: list[_Candidate],
    weekday: int,
    position: int,
) -> Optional[_Candidate]:
    for candidate in candidates:
        if (
            candidate.base_pattern is not None
            and (weekday, position) in candidate.base_cells
        ):
            return candidate
    return None


def _winner_for_date(
    candidates: list[_Candidate],
    day: date,
    start_date: date,
) -> Optional[_Candidate]:
    for candidate in candidates:
        if candidate.rule.satisfied(day, start_date):
            return candidate
    return None


def _candidate_dates(
    candidates: list[_Candidate],
    start_date: date,
) -> set[date]:
    result: set[date] = set()
    for candidate in candidates:
        rule = candidate.rule
        result.update(rule.additional_dates)
        result.update(rule.excluded_dates)
        result.update(rule.enable_dates)
        if rule.restricts_enable_range:
            range_start = rule.range_start
            range_end = rule.range_end
            if range_start is not None and range_end is not None and range_start <= range_end:
                cursor = range_start
                while cursor <= range_end:
                    if rule.matches_type(cursor, start_date):
                        result.add(cursor)
                    cursor += timedelta(days=1)
        elif candidate.base_pattern is None and rule.type == 2:
            logger.warning(
                f"ClassIsland class plan {candidate.name!r} uses a Loop rule that "
                "cannot be represented in CW2; skipped."
            )
    return result


def _build_base_content(
    candidates: list[_Candidate],
    max_week_cycle: int,
) -> tuple[list[Timeline], list[Timetable]]:
    base_winner: dict[tuple[int, int], Optional[_Candidate]] = {}
    for weekday in range(1, 8):
        for position in range(1, max_week_cycle + 1):
            base_winner[(weekday, position)] = _winner_for_cell(
                candidates, weekday, position
            )

    layouts_by_signature: dict[
        tuple[tuple[int, str, str, Optional[str]], ...],
        _LayoutInfo,
    ] = {}
    for candidate in candidates:
        layouts_by_signature.setdefault(candidate.layout.signature, candidate.layout)

    skeleton_groups: dict[tuple[tuple[object, ...], str], set[int]] = {}
    group_rules: dict[tuple[tuple[object, ...], str], WeekRule] = {}
    for weekday in range(1, 8):
        positions_by_signature: dict[tuple[object, ...], set[int]] = {}
        for position in range(1, max_week_cycle + 1):
            winner = base_winner[(weekday, position)]
            if winner is None or not winner.layout.items:
                continue
            positions_by_signature.setdefault(winner.layout.signature, set()).add(position)
        for signature, positions in positions_by_signature.items():
            for rule in _week_rule_variants(positions, max_week_cycle):
                key = (signature, _rule_key(rule))
                skeleton_groups.setdefault(key, set()).add(weekday)
                group_rules[key] = rule

    days: list[Timeline] = []
    entry_ids_by_group: dict[tuple[tuple[object, ...], str], dict[int, str]] = {}
    for key in sorted(skeleton_groups, key=lambda item: (item[0], item[1])):
        signature, _ = key
        layout = layouts_by_signature[signature]
        entries, slot_entry_ids = _skeleton_entries(layout)
        entry_ids_by_group[key] = slot_entry_ids
        days.append(
            Timeline(
                id=generate_id("day"),
                dayOfWeek=sorted(skeleton_groups[key]),
                weeks=group_rules[key],
                entries=entries,
            )
        )

    cell_slot_ids: dict[tuple[int, int], dict[int, str]] = {}
    for (signature, rule_text), weekdays in skeleton_groups.items():
        rule = group_rules[(signature, rule_text)]
        slot_entry_ids = entry_ids_by_group[(signature, rule_text)]
        for weekday in weekdays:
            for position in range(1, max_week_cycle + 1):
                if not _rule_covers_position(rule, position, max_week_cycle):
                    continue
                winner = base_winner[(weekday, position)]
                if winner is None or winner.layout.signature != signature:
                    continue
                cell_slot_ids[(weekday, position)] = slot_entry_ids

    values_by_entry: dict[tuple[int, str], dict[int, Optional[str]]] = {}
    for weekday in range(1, 8):
        for position in range(1, max_week_cycle + 1):
            winner = base_winner[(weekday, position)]
            if winner is None:
                continue
            slot_entry_ids = cell_slot_ids.get((weekday, position), {})
            for class_index, entry_id in slot_entry_ids.items():
                subject_id = _subject_for_slot(winner, class_index)
                values_by_entry.setdefault((weekday, entry_id), {})[position] = subject_id

    overrides: list[Timetable] = []
    for (weekday, entry_id), position_values in values_by_entry.items():
        value_positions: dict[str, set[int]] = {}
        for position, subject_id in position_values.items():
            if subject_id:
                value_positions.setdefault(subject_id, set()).add(position)
        for subject_id, positions in value_positions.items():
            for rule in _week_rule_variants(positions, max_week_cycle):
                overrides.append(
                    Timetable(
                        id=generate_id("override"),
                        entryId=entry_id,
                        dayOfWeek=[weekday],
                        weeks=rule,
                        subjectId=subject_id,
                        title=None,
                    )
                )
    overrides.sort(
        key=lambda override: (
            override.dayOfWeek[0] if override.dayOfWeek else 0,
            override.entryId,
            _rule_priority(override.weeks),
            str(override.weeks),
        )
    )
    return days, overrides


def _build_date_exceptions(
    candidates: list[_Candidate],
    start_date: date,
    max_week_cycle: int,
) -> list[Timeline]:
    dates = _candidate_dates(candidates, start_date)
    days: list[Timeline] = []
    for day in sorted(dates):
        weekday = day.isoweekday()
        position = _cycle_position(day, start_date, max_week_cycle)
        base_winner = _winner_for_cell(candidates, weekday, position)
        full_winner = _winner_for_date(candidates, day, start_date)
        base_id = base_winner.plan_id if base_winner is not None else None
        full_id = full_winner.plan_id if full_winner is not None else None
        if base_id == full_id:
            continue
        entries = _direct_entries(full_winner) if full_winner is not None else []
        days.append(
            Timeline(
                id=generate_id("day"),
                date=day.isoformat(),
                entries=entries,
            )
        )
    return days


def read(
    path: str | Path,
    start_date: str | date | datetime | None = None,
    group_id: Optional[str] = None,
) -> ScheduleData:
    resolved_start = _start_date_value(start_date)
    profile = _load_profile(path)
    selected_group_id = _resolve_group_id(profile, group_id)
    candidates, _ = _collect_candidates(profile, selected_group_id, resolved_start)
    max_week_cycle = 1
    for candidate in candidates:
        period = _base_period(candidate.rule)
        if candidate.base_pattern is not None and period is not None:
            max_week_cycle = lcm(max_week_cycle, period)

    subjects = _build_subjects(profile, candidates)
    days, overrides = _build_base_content(candidates, max_week_cycle)
    days.extend(_build_date_exceptions(candidates, resolved_start, max_week_cycle))
    return ScheduleData(
        meta=build_meta(start_date=resolved_start, max_week_cycle=max_week_cycle),
        subjects=subjects,
        days=days,
        overrides=overrides,
    )
