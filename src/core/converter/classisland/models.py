from __future__ import annotations

import re
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.core.utils import get_random_subject_color

from ..common import load_json

GLOBAL_GROUP_ID = "00000000-0000-0000-0000-000000000000"
DEFAULT_GROUP_ID = "acaf4ef0-e261-4262-b941-34ea93cb4369"
DEFAULT_SUBJECT_ICON = "ic_fluent_book_20_regular"
MAX_LOOP_WEEKS = 52


class _ClassIslandModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class ClassIslandTimeLayoutItem(_ClassIslandModel):
    StartTime: Optional[str] = None
    EndTime: Optional[str] = None
    StartSecond: Optional[str] = None
    EndSecond: Optional[str] = None
    TimeType: int = 0
    IsHideDefault: bool = False
    DefaultClassId: Optional[str] = None
    BreakName: str = ""
    ActionSet: Optional[dict[str, Any]] = None


class ClassIslandTimeLayout(_ClassIslandModel):
    IsOverlay: bool = False
    OverlaySourceId: Optional[str] = None
    Name: str = ""
    Layouts: list[ClassIslandTimeLayoutItem] = Field(default_factory=list)


class ClassIslandTimeRule(_ClassIslandModel):
    Type: int | str = 0
    WeekDay: int = 0
    WeekCountDiv: int = 0
    WeekCountDivTotal: int = 2
    RestrictsEnableRange: bool = False
    RangeStart: Optional[str] = None
    RangeEnd: Optional[str] = None
    ExcludedDates: list[str] = Field(default_factory=list)
    AdditionalDates: list[str] = Field(default_factory=list)
    EnableDates: list[str] = Field(default_factory=list)
    LoopCycleDays: int = 3
    LoopOffsetDays: int = 0


class ClassIslandClassInfo(_ClassIslandModel):
    SubjectId: Optional[str] = None
    Location: str = ""
    IsChangedClass: bool = False
    IsEnabled: bool = True


class ClassIslandClassPlan(_ClassIslandModel):
    TimeLayoutId: str = ""
    TimeRule: Optional[ClassIslandTimeRule] = None
    Classes: list[ClassIslandClassInfo] = Field(default_factory=list)
    Name: str = ""
    IsEnabled: bool = True
    IsOverlay: bool = False
    OverlaySourceId: Optional[str] = None
    AssociatedGroup: Optional[str] = None


class ClassIslandSubject(_ClassIslandModel):
    Name: str = ""
    Initial: str = ""
    TeacherName: str = ""
    IsOutDoor: bool = False
    Icon: Optional[str] = None
    ColorHex: Optional[str] = None
    Location: Optional[str] = None


class ClassIslandClassPlanGroup(_ClassIslandModel):
    Name: str = ""
    IsGlobal: bool = False


class ClassIslandProfile(_ClassIslandModel):
    Name: str = ""
    TimeLayouts: dict[str, ClassIslandTimeLayout] = Field(default_factory=dict)
    ClassPlans: dict[str, ClassIslandClassPlan] = Field(default_factory=dict)
    Subjects: dict[str, ClassIslandSubject] = Field(default_factory=dict)
    ClassPlanGroups: dict[str, ClassIslandClassPlanGroup] = Field(default_factory=dict)
    SelectedClassPlanGroupId: Optional[str] = None
    TempClassPlanGroupId: Optional[str] = None
    IsTempClassPlanGroupEnabled: bool = False
    Id: Optional[str] = None
    ScheduleType: int = 0


def _normalize_id(value: Any) -> str:
    return str(value or "").strip().lower()


def _subject_id(value: Any) -> Optional[str]:
    normalized = _normalize_id(value)
    if not normalized or normalized == GLOBAL_GROUP_ID:
        return None
    return normalized


def _parse_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _date_set(values: list[str]) -> frozenset[date]:
    result: set[date] = set()
    for value in values:
        parsed = _parse_date(value)
        if parsed is not None:
            result.add(parsed)
    return frozenset(result)


def _parse_hhmm(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed: time | datetime = time.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    return parsed.strftime("%H:%M")


def _item_time(
    item: ClassIslandTimeLayoutItem,
    primary: str,
    legacy: str,
) -> Optional[str]:
    return _parse_hhmm(getattr(item, primary)) or _parse_hhmm(getattr(item, legacy))


def _rule_type(rule: ClassIslandTimeRule) -> int:
    value = rule.Type
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"weekly", "date", "loop"}:
            return {"weekly": 0, "date": 1, "loop": 2}[normalized]
        try:
            value = int(normalized)
        except ValueError:
            return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return parsed if parsed in {0, 1, 2} else 0


def _normalize_color(value: Optional[str]) -> str:
    text = (value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{8}", text):
        return f"#{text[3:]}"
    if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return text
    return get_random_subject_color()


def _start_date_value(value: str | date | datetime | None) -> date:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError("ClassIsland import requires a user-provided start date.")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as error:
        raise ValueError(f"Invalid start date for ClassIsland import: {value}") from error


def _load_profile(path: str | Path) -> ClassIslandProfile:
    raw = load_json(path)
    if (
        not isinstance(raw, dict)
        or not isinstance(raw.get("TimeLayouts"), dict)
        or not isinstance(raw.get("ClassPlans"), dict)
        or not isinstance(raw.get("Subjects"), dict)
    ):
        raise ValueError("Not a ClassIsland profile file.")
    profile = ClassIslandProfile.model_validate(raw)
    if profile.ScheduleType == 1:
        raise ValueError(
            "ClassIsland schedule mode (ScheduleItems) is not supported; "
            "use a classic timetable profile."
        )
    return profile


def validate(path: str | Path) -> bool:
    try:
        _load_profile(path)
        return True
    except Exception:
        return False
