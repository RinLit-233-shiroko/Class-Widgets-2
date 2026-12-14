from datetime import datetime, timedelta
from typing import Optional

from src.core.schedule.model import (
    Entry,
    EntryType,
    Timeline,
    Subject,
    ScheduleData,
    Timetable,
    WeekType,
    normalize_week_rule,
    week_rule_matches,
)
from src.core.utils import get_week_number, get_cycle_week


class ScheduleServices:
    def __init__(self, app_central):
        self.app_central = app_central

    def _get_reschedule_map(self) -> dict:
        return self.app_central.configs.schedule.reschedule_day

    @staticmethod
    def _timeline_priority(day: Timeline) -> tuple[int, int, int, tuple[int, ...]]:
        """Return the merge priority, from broad rules to specific rules.

        The editor and runtime must agree on which timeline wins when several
        timelines provide the same time slot.  A date rule is absolute; among
        weekly rules, a narrower weekday and a narrower week rule are more
        specific than their broad counterparts.
        """
        if day.date:
            return (4, 0, 0, ())

        weekdays = day.dayOfWeek
        day_priority = 7 - len(weekdays) if weekdays else 0
        weekday_order = tuple(sorted(weekdays or []))
        rule = normalize_week_rule(day.weeks)
        if isinstance(rule, list):
            week_priority = 3
        elif rule is None or rule == WeekType.ALL:
            week_priority = 1
        else:
            week_priority = 2
        # For equal specificity, show/apply weekday rules in Monday-first
        # order instead of relying on their storage order.
        return (0, day_priority, week_priority, weekday_order)

    def get_day_entries(self, schedule: ScheduleData, now: datetime) -> Optional[Timeline]:
        """
        返回当前日期对应的 Timeline（深拷贝，应用 override，不修改原始数据）。

        带有 date 的 Timeline 是指定日期时间线，优先于按星期和周次匹配的时间线。
        """
        date_str = now.strftime("%Y-%m-%d")

        # 指定日期时间线优先，不受 dayOfWeek/weeks 限制。
        matched_day = next((day for day in schedule.days if day.date == date_str), None)

        # 绝对周次从开学日起算；周期周次只用于整数规则和多周轮换。
        absolute_week = self._get_week_index(schedule, now)
        reschedule_map = self._get_reschedule_map()

        # 调休处理：优先使用调休映射表
        if date_str in reschedule_map:
            weekday = reschedule_map[date_str]  # 1-7
        else:
            weekday = now.isoweekday()  # 默认 1-7

        max_week_cycle = max(1, schedule.meta.maxWeekCycle or 1)
        cycle_week = get_cycle_week(absolute_week, max_week_cycle)

        # 临时换课
        class_swap = getattr(self.app_central.configs.schedule, "class_swap", None)
        if isinstance(class_swap, dict) and class_swap.get("date") == date_str:
            swap_weekday = class_swap.get("day_of_week")
            swap_week = class_swap.get("week_of_cycle")
            if isinstance(swap_weekday, int) and 1 <= swap_weekday <= 7:
                weekday = swap_weekday
            if isinstance(swap_week, int) and 1 <= swap_week <= max_week_cycle:
                cycle_week = swap_week

        if matched_day is None:
            # 同一星期可有多条 Timeline（各自带 weeks 规则），全部作为当天基础合并；
            # 纯独立时间线（指定周/日期）据此可与普通周骨架并存，独立课平时不占位。
            matched_days = [
                day
                for day in schedule.days
                if (
                    day_of_week := (
                        [day.dayOfWeek]
                        if isinstance(day.dayOfWeek, int)
                        else day.dayOfWeek
                    )
                )
                and weekday in day_of_week
                and self._is_in_week(
                    day.weeks, absolute_week, max_week_cycle, cycle_week
                )
            ]
            # Merge from least specific to most specific so specific rules
            # replace the entries from broad weekly skeletons.
            matched_days.sort(key=self._timeline_priority)
        else:
            matched_days = [matched_day]

        if not matched_days:
            return None

        # 合并所有命中的 Timeline entries（同一时间槽后者覆盖前者），再应用 override。
        day_copy = matched_days[0].model_copy()
        merged: dict[tuple[str, str], Entry] = {}
        for day in matched_days:
            for entry in day.entries:
                merged[(entry.startTime, entry.endTime)] = entry.model_copy()
        day_copy.entries = [
            merged[key] for key in sorted(merged, key=lambda k: k[0])
        ]

        overrides_by_entry: dict[str, list[Timetable]] = {}
        for override in schedule.overrides:
            overrides_by_entry.setdefault(override.entryId, []).append(override)

        # 应用 override 到副本：基础规则先应用，具体规则后应用。
        for entry in day_copy.entries:
            subject_overridden = False
            title_overridden = False
            applicable = []
            for override in overrides_by_entry.get(entry.id, []):
                priority = self._override_priority(
                    override, weekday, absolute_week, max_week_cycle, cycle_week
                )
                if priority is not None:
                    applicable.append((priority, override))
            for _, override in sorted(applicable, key=lambda item: item[0]):
                if override.subjectId:
                    entry.subjectId = override.subjectId
                    subject_overridden = True
                if override.title:
                    entry.title = override.title
                    title_overridden = True
                if override.startTime:
                    entry.startTime = override.startTime
                if override.endTime:
                    entry.endTime = override.endTime

            if subject_overridden and not title_overridden:
                entry.title = None

        return day_copy

    @staticmethod
    def _override_applies(
        override: Timetable,
        weekday: int,
        absolute_week: int,
        max_week_cycle: int = 1,
        cycle_week: Optional[int] = None,
    ) -> bool:
        if override.dayOfWeek and weekday not in override.dayOfWeek:
            return False
        if override.weeks is not None:
            if not ScheduleServices._is_in_week(
                override.weeks, absolute_week, max_week_cycle, cycle_week
            ):
                return False
        return True

    @staticmethod
    def _override_priority(
        override: Timetable,
        weekday: int,
        absolute_week: int,
        max_week_cycle: int = 1,
        cycle_week: Optional[int] = None,
    ) -> Optional[int]:
        """Return how specific an applicable override is, or ``None``.

        A specific-week list (3) wins over a cycle position or parity rule (2),
        which wins over an unrestricted rule (1).
        """
        if not ScheduleServices._override_applies(
            override, weekday, absolute_week, max_week_cycle, cycle_week
        ):
            return None
        rule = normalize_week_rule(override.weeks)
        if rule is None or rule == WeekType.ALL:
            return 1
        if isinstance(rule, list):
            return 3
        return 2

    @staticmethod
    def get_current_entry(day: Timeline, now: Optional[datetime] = None) -> Optional[Entry]:
        now = now or datetime.now()
        time = now.time()
        for entry in day.entries:
            try:
                start = datetime.strptime(entry.startTime, "%H:%M").time()
                end = datetime.strptime(entry.endTime, "%H:%M").time()
            except ValueError:
                continue
            if start <= time < end:
                return entry
        return None

    @staticmethod
    def get_all_entries(day: Timeline) -> list[Entry]:
        """
        返回当天所有可显示的条目
        """
        entries = [
            e for e in day.entries
            if e.type in {EntryType.CLASS, EntryType.ACTIVITY}
        ]
        return sorted(entries, key=lambda e: datetime.strptime(e.startTime, "%H:%M").time())

    @staticmethod
    def get_next_entries(day: Timeline, now: Optional[datetime] = None) -> list[Entry]:
        now = now or datetime.now()
        now_time = now.time()
        next_entries = [
            e for e in day.entries
            if datetime.strptime(e.startTime, "%H:%M").time() > now_time
            and e.type in {EntryType.CLASS, EntryType.ACTIVITY}
        ]
        return sorted(next_entries, key=lambda e: datetime.strptime(e.startTime, "%H:%M").time())

    @staticmethod
    def get_remaining_time(day: Timeline, now: Optional[datetime] = None) -> timedelta:
        now = now or datetime.now()
        current = ScheduleServices.get_current_entry(day, now)
        if current:
            end_time = datetime.strptime(current.endTime, "%H:%M").time()
            end_dt = now.replace(hour=end_time.hour, minute=end_time.minute, second=0, microsecond=0)
            return max(end_dt - now, timedelta(0))
        upcoming = ScheduleServices.get_next_entries(day, now)
        if upcoming:
            next_start = datetime.strptime(upcoming[0].startTime, "%H:%M").time()
            next_dt = now.replace(hour=next_start.hour, minute=next_start.minute, second=0, microsecond=0)
            return max(next_dt - now, timedelta(0))
        return timedelta(0)

    @staticmethod
    def get_current_status(day: Timeline, now: Optional[datetime] = None, prep_min: int = 2) -> EntryType:
        now = now or datetime.now()
        if upcoming := ScheduleServices.get_next_entries(day, now):
            next_start = datetime.combine(now.date(), datetime.strptime(upcoming[0].startTime, "%H:%M").time())
            if next_start - timedelta(minutes=prep_min) <= now.replace(microsecond=0):
                return EntryType.PREPARATION

        current = ScheduleServices.get_current_entry(day, now)
        return current.type if current else EntryType.FREE

    @staticmethod
    def get_current_subject(day: Timeline, subjects: list[Subject], now: Optional[datetime] = None) -> Optional[Subject]:
        current = ScheduleServices.get_current_entry(day, now)
        if current and current.subjectId:
            for s in subjects:
                if s.id == current.subjectId:
                    return s
        return None

    @staticmethod
    def get_subject(subject_id: str, subjects: list[Subject]) -> Optional[Subject]:
        if not subject_id and subjects:
            return None
        for s in subjects:
            if s.id == subject_id:
                return s
        return None

    @staticmethod
    def _get_week_index(schedule: ScheduleData, now: datetime) -> int:
        """
        根据 schedule.meta.startDate 算出当前是第几周
        """
        if not schedule.meta or not schedule.meta.startDate:
            return 1  # fallback 默认第1周

        return get_week_number(schedule.meta.startDate, now)

    @staticmethod
    def _is_in_week(
        weeks,
        absolute_week: int,
        max_week_cycle: int = 1,
        cycle_week: Optional[int] = None,
    ) -> bool:
        """判断 week rule 是否覆盖指定周。

        - "all" → 所有周
        - "odd"/"even" → 按绝对周次判断单双周
        - int → 周期内第几周（例如每 3 周的第 2 周）
        - list[int] → 指定绝对周次
        - None → 不限制
        """
        rule = normalize_week_rule(weeks)
        if rule is None:
            return weeks is None
        if isinstance(rule, int):
            if cycle_week is None:
                return week_rule_matches(rule, absolute_week, max_week_cycle)
            return cycle_week == rule
        return week_rule_matches(rule, absolute_week, max_week_cycle)
