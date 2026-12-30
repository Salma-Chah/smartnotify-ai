"""Extract Gmail meeting and deadline dates, with explicit uncertainty."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from app.classification import unquoted_text

Kind = Literal["meeting", "deadline"]
LOCAL_ZONE = ZoneInfo("Africa/Casablanca")
CUES = {
    "meeting": re.compile(
        r"\b(?:reunion|rendez[- ]vous|entretien|meeting|interview|appointment|اجتماع|مقابلة)\b"
    ),
    "deadline": re.compile(
        r"\b(?:date limite|echeance|dernier delai|a rendre|au plus tard|avant le|deadline|due (?:on|by)|submit by|اخر موعد|مهلة)\b"
    ),
}
CHANGE = re.compile(
    r"\b(?:reporte[es]?|annule[es]?|reschedule\w*|postpone\w*|cancelled|canceled)\b|ملغى|الغاء|مؤجل|تاجيل"
)
WEEKDAY = re.compile(
    r"\b(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
)
RELATIVE = re.compile(
    r"\b(?:apres-demain|day after tomorrow|demain|tomorrow|aujourd['’]hui|today)\b|بعد غد|اليوم|غدا"
)
ISO = re.compile(r"(?<!\d)(20\d\d)-(\d{2})-(\d{2})(?!\d)")
SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(20\d\d))?(?![\d/])")
MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "janvier january jan",
            "fevrier february fev feb",
            "mars march mar",
            "avril april avr apr",
            "mai may",
            "juin june jun",
            "juillet july juil jul",
            "aout august aug",
            "septembre september sept sep",
            "octobre october oct",
            "novembre november nov",
            "decembre december dec",
        ),
        1,
    )
    for name in names.split()
}
MONTH_WORD = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + ")"
MONTH_DATE = re.compile(
    rf"\b(?P<day_first>\d{{1,2}})(?:er|st|nd|rd|th)?\s+(?P<month_after>{MONTH_WORD})\b(?:\.?\s+(?P<year_after>20\d{{2}})\b)?"
    rf"|\b(?P<month_first>{MONTH_WORD})\.?\s+(?P<day_after>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<year_first>20\d{{2}})\b)?"
)
TIME = re.compile(
    r"(?<![\d:])(?P<ampm_hour>\d{1,2})(?::(?P<ampm_min>\d{2}))?\s*(?P<ampm>[ap])\.?m\.?\b"
    r"|(?<![\d:])(?P<hour>\d{1,2})\s*(?:h\s*(?P<h_min>\d{2})?|:\s*(?P<c_min>\d{2}))\b"
    r"|\b(?P<word>midi|noon|minuit|midnight)\b"
)
ZONE = re.compile(r"\b(?:utc|gmt)(?:\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?)?(?![\d:])")
OTHER_ZONE = re.compile(
    r"\b(?:cet|cest|edt|pst|pdt|eet|ist|heure de paris|heure locale de|eastern time|pacific time)\b"
)
BOUNDARY = r"\n+|(?<=[.!?])\s+(?=[^\W\d_])"
DATE_SIGNAL = re.compile(
    rf"{ISO.pattern}|{SLASH.pattern}|{MONTH_DATE.pattern}|{RELATIVE.pattern}"
)


@dataclass(frozen=True)
class ReminderOffsets:
    meeting_minutes: int = 30
    deadline_hours: int = 24
    date_only_hour: int = 9
    date_only_minute: int = 0

    def __post_init__(self) -> None:
        if not 1 <= self.meeting_minutes <= 1440:
            raise ValueError("Le préavis de réunion doit être entre 1 et 1440 minutes.")
        if not 1 <= self.deadline_hours <= 168:
            raise ValueError("Le préavis d’échéance doit être entre 1 et 168 heures.")
        if not 0 <= self.date_only_hour <= 23 or not 0 <= self.date_only_minute <= 59:
            raise ValueError("L’heure de rappel pour date seule est invalide.")


@dataclass(frozen=True)
class Detection:
    kind: Kind
    due_at: datetime | None = None
    date_only: bool = False
    note: str | None = None


def fold_text(value: str) -> str:
    # Preserve the uppercase time-zone abbreviation before folding the French verb « est ».
    value = re.sub(r"\bEST\b", "eastern time", value)
    return "".join(
        str(unicodedata.decimal(c)) if c.isdecimal() else c
        for c in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(c)
    )


def exact_local(value: datetime, zone=LOCAL_ZONE) -> datetime:
    first, second = value.replace(tzinfo=zone), value.replace(tzinfo=zone, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise ValueError(
            "L’heure locale est ambiguë en raison du changement de fuseau."
        )
    utc_value = first.astimezone(UTC)
    roundtrip = utc_value.astimezone(zone).replace(tzinfo=None)
    if roundtrip != value.replace(tzinfo=None):
        raise ValueError(
            "L’heure locale n’existe pas en raison du changement de fuseau."
        )
    return utc_value


def with_year(month: int, day: int, year: str | None, anchor: date) -> date:
    result = date(int(year) if year else anchor.year, month, day)
    if not year and result < anchor:
        if (anchor - result).days < 180:
            return result
        result = date(anchor.year + 1, month, day)
    return result


def find_days(text: str, anchor: date) -> set[date]:
    days = {
        date(int(year), int(month), int(day)) for year, month, day in ISO.findall(text)
    }
    for first, second, year in SLASH.findall(text):
        a, b = int(first), int(second)
        if a == b or b > 12:
            month, day = a, b
        elif a > 12:
            month, day = b, a
        else:
            raise ValueError("L’ordre du jour et du mois doit être confirmé.")
        days.add(with_year(month, day, year, anchor))
    for match in MONTH_DATE.finditer(text):
        month = match["month_first"] or match["month_after"]
        day = match["day_first"] or match["day_after"]
        days.add(
            with_year(
                MONTHS[month],
                int(day),
                match["year_first"] or match["year_after"],
                anchor,
            )
        )
    for match in RELATIVE.finditer(text):
        expression = match[0]
        distance = (
            2
            if expression in {"apres-demain", "day after tomorrow", "بعد غد"}
            else int(expression in {"demain", "tomorrow", "غدا"})
        )
        days.add(anchor + timedelta(days=distance))
    return days


def find_hours(text: str) -> set[time]:
    hours = set()
    previous_end = None
    for match in TIME.finditer(text):
        is_end_of_range = previous_end is not None and re.fullmatch(
            r"\s*(?:-|–|—|a|to)\s*", text[previous_end : match.start()]
        )
        previous_end = match.end()
        if is_end_of_range:
            continue
        if match["word"]:
            hours.add(time(12 if match["word"] in {"midi", "noon"} else 0))
        elif match["ampm"]:
            hour = int(match["ampm_hour"])
            if not 1 <= hour <= 12:
                raise ValueError("L’heure du message doit être confirmée.")
            hours.add(
                time(
                    hour % 12 + 12 * (match["ampm"] == "p"), int(match["ampm_min"] or 0)
                )
            )
        else:
            hours.add(
                time(int(match["hour"]), int(match["h_min"] or match["c_min"] or 0))
            )
    return hours


def detect_one(kind: Kind, evidence: str, received_at: datetime) -> Detection:
    if CHANGE.search(evidence):
        return Detection(
            kind, note="Le mail mentionne un changement ou une annulation."
        )
    try:
        anchor = received_at.astimezone(LOCAL_ZONE).date()
        days = find_days(evidence, anchor)
        if len(days) != 1:
            return Detection(kind, note="Choisis la date exacte indiquée dans le mail.")
        offsets = set()
        for sign, hour, minute in ZONE.findall(evidence):
            offset = timedelta(hours=int(hour or 0), minutes=int(minute or 0))
            offsets.add(-offset if sign == "-" else offset)
        if len(offsets) > 1 or OTHER_ZONE.search(evidence):
            return Detection(kind, note="Le fuseau horaire du mail doit être confirmé.")
        hours = find_hours(ZONE.sub(" ", evidence))
        if len(hours) > 1 or (not hours and kind == "meeting"):
            return Detection(kind, note="Choisis l’heure exacte indiquée dans le mail.")
        date_only = not hours
        zone = timezone(next(iter(offsets))) if offsets else LOCAL_ZONE
        due = exact_local(
            datetime.combine(next(iter(days)), next(iter(hours), time(23, 59))), zone
        )
        return Detection(kind, due_at=due, date_only=date_only)
    except ValueError:
        return Detection(kind, note="La date ou l’heure du mail doit être confirmée.")


def detect(subject: str, body: str, received_at: datetime) -> list[Detection]:
    current = fold_text(unquoted_text(body)[:12_000])
    text = fold_text(subject[:300]) + "\n" + current
    text = re.sub(r"(?:https?://|www\.)\S+", " ", text)
    parts = re.split(BOUNDARY, text)
    matches = {
        kind: [part for part in parts if cue.search(part)] for kind, cue in CUES.items()
    }
    detected = []
    for kind, contexts in matches.items():
        if not contexts:
            continue
        evidence = " ".join(contexts)
        if (
            not DATE_SIGNAL.search(evidence)
            and len(text) <= 1200
            and sum(bool(c) for c in matches.values()) == 1
        ):
            evidence = text
        if DATE_SIGNAL.search(evidence) or WEEKDAY.search(evidence):
            detected.append(detect_one(kind, evidence, received_at))
    return detected


def alert_at(
    due: datetime,
    kind: Kind,
    date_only: bool,
    now: datetime,
    offsets: ReminderOffsets | None = None,
) -> datetime:
    cfg = offsets or ReminderOffsets()
    if date_only:
        local_day = due.astimezone(LOCAL_ZONE).date() - timedelta(days=1)
        fire = exact_local(
            datetime.combine(local_day, time(cfg.date_only_hour, cfg.date_only_minute))
        )
    else:
        advance = (
            timedelta(minutes=cfg.meeting_minutes)
            if kind == "meeting"
            else timedelta(hours=cfg.deadline_hours)
        )
        fire = due - advance
    return max(fire, now)
