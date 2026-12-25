from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from math import gcd
from typing import Optional

from src.core.schedule.model import WeekRule, WeekType

from .models import (
    MAX_LOOP_WEEKS,
    ClassIslandTimeRule,
    _date_set,
    _parse_date,
    _rule_type,
)


@dataclass(frozen=True)
class _RuleSpec:
    type: int
    week_day: int
    week_count_div: int
    week_count_div_total: int
    restricts_enable_range: bool
    range_start: Optional[date]
    range_end: Optional[date]
    excluded_dates: frozenset[date]
    additional_dates: frozenset[date]
    enable_dates: frozenset[date]
    loop_cycle_days: int
    loop_offset_days: int

    def matches_type(self, day: date, start_date: date) -> bool:
        if self.type == 0:
            if self.week_day != day.isoweekday() % 7:
                return False
            if self.week_count_div == 0:
                return True
            total = max(1, self.week_count_div_total)
            return _cycle_position(day, start_date, total) == self.week_count_div
        if self.type == 1:
            return day in self.enable_dates
        if self.type == 2:
            cycle = max(1, self.loop_cycle_days)
            days = (day - start_date).days
            remainder = days - int(days / cycle) * cycle
            return remainder == self.loop_offset_days
        return False

    def satisfied(self, day: date, start_date: date) -> bool:
        if day in self.additional_dates:
            return True
        if day in self.excluded_dates:
            return False
        if self.restricts_enable_range:
            if self.range_start is not None and day < self.range_start:
                return False
            if self.range_end is not None and day > self.range_end:
                return False
        return self.matches_type(day, start_date)


def _make_rule_spec(rule: Optional[ClassIslandTimeRule]) -> _RuleSpec:
    source = rule or ClassIslandTimeRule()
    return _RuleSpec(
        type=_rule_type(source),
        week_day=source.WeekDay,
        week_count_div=source.WeekCountDiv,
        week_count_div_total=source.WeekCountDivTotal,
        restricts_enable_range=source.RestrictsEnableRange,
        range_start=_parse_date(source.RangeStart),
        range_end=_parse_date(source.RangeEnd),
        excluded_dates=_date_set(source.ExcludedDates),
        additional_dates=_date_set(source.AdditionalDates),
        enable_dates=_date_set(source.EnableDates),
        loop_cycle_days=source.LoopCycleDays,
        loop_offset_days=source.LoopOffsetDays,
    )


def _cycle_position(day: date, start_date: date, total: int) -> int:
    week_index = (day - start_date).days // 7 + 1
    return ((week_index - 1) % total) + 1


@dataclass(frozen=True)
class _BasePattern:
    period: int
    cells: frozenset[tuple[int, int]]

    def positions(self, max_week_cycle: int) -> frozenset[tuple[int, int]]:
        return frozenset(
            (weekday, position)
            for weekday, phase in self.cells
            for position in range(1, max_week_cycle + 1)
            if ((position - 1) % self.period) + 1 == phase
        )


def _base_pattern(rule: _RuleSpec, start_date: date) -> Optional[_BasePattern]:
    if rule.restricts_enable_range:
        return None
    if rule.type == 0:
        if rule.week_day not in range(0, 7):
            return None
        day_of_week = 7 if rule.week_day == 0 else rule.week_day
        if rule.week_count_div == 0:
            return _BasePattern(1, frozenset({(day_of_week, 1)}))
        total = max(1, rule.week_count_div_total)
        if rule.week_count_div < 1 or rule.week_count_div > total:
            return None
        return _BasePattern(total, frozenset({(day_of_week, rule.week_count_div)}))
    if rule.type == 2:
        cycle_days = rule.loop_cycle_days
        if cycle_days <= 0:
            return None
        if rule.loop_offset_days < 0 or rule.loop_offset_days >= cycle_days:
            return None
        common = gcd(cycle_days, 7)
        period = cycle_days // common
        if period > MAX_LOOP_WEEKS:
            return None
        cells: set[tuple[int, int]] = set()
        for index in range(7 // common):
            offset_days = rule.loop_offset_days + index * cycle_days
            day = start_date + timedelta(days=offset_days)
            week_index = offset_days // 7 + 1
            phase = ((week_index - 1) % period) + 1
            cells.add((day.isoweekday(), phase))
        return _BasePattern(period, frozenset(cells))
    return None


def _base_period(rule: _RuleSpec) -> Optional[int]:
    if rule.restricts_enable_range:
        return None
    if rule.type == 0:
        if rule.week_day not in range(0, 7):
            return None
        if rule.week_count_div == 0:
            return 1
        total = max(1, rule.week_count_div_total)
        if 1 <= rule.week_count_div <= total:
            return total
        return None
    if rule.type == 2:
        cycle_days = rule.loop_cycle_days
        if (
            cycle_days > 0
            and 0 <= rule.loop_offset_days < cycle_days
            and cycle_days // gcd(cycle_days, 7) <= MAX_LOOP_WEEKS
        ):
            return cycle_days // gcd(cycle_days, 7)
    return None


def _week_rule_variants(positions: set[int], max_week_cycle: int) -> list[WeekRule]:
    if not positions:
        return []
    all_positions = set(range(1, max_week_cycle + 1))
    if positions == all_positions:
        return [WeekType.ALL]
    if max_week_cycle % 2 == 0:
        odd_positions = {position for position in all_positions if position % 2 == 1}
        even_positions = all_positions - odd_positions
        if positions == odd_positions:
            return [WeekType.ODD]
        if positions == even_positions:
            return [WeekType.EVEN]
    if len(positions) == 1:
        return [next(iter(positions))]
    return sorted(positions)


def _rule_key(rule: WeekRule) -> str:
    if rule == WeekType.ALL:
        return "all"
    if rule == WeekType.ODD:
        return "odd"
    if rule == WeekType.EVEN:
        return "even"
    return str(rule)


def _rule_priority(rule: WeekRule) -> int:
    return 1 if rule == WeekType.ALL else 2


def _rule_covers_position(rule: WeekRule, position: int, max_week_cycle: int) -> bool:
    if rule == WeekType.ALL:
        return True
    if rule == WeekType.ODD:
        return position % 2 == 1
    if rule == WeekType.EVEN:
        return position % 2 == 0
    if isinstance(rule, int):
        return position == rule
    return position in rule
