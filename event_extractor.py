"""
services/event_extractor.py
Core event extraction + classification engine.

Parses cleaned academic calendar text and outputs structured event dicts.
Handles the messy real-world format of Indian college academic calendars
(DTU, VIT, BITS, DU, etc.)

Patterns handled:
  - "05-08 3rd Sessional Exam"
  - "18-30 End Semester Theory Exam"
  - "Jan 26 Republic Day"
  - "Mar 03-04 Holi"
  - "26 Jan Republic Day"
  - "January 15-20 Winter Break"
  - "15 Jan - 20 Jan Winter Break"
"""

import re
import logging
from datetime import date, timedelta
from typing import Optional

logger = logging.getLogger("acadease.extractor")

# ─── MONTH LOOKUP ────────────────────────────────────────────────────────────
MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}

# Current academic year — adjust as needed
ACADEMIC_YEAR = 2026

# ─── KEYWORD → TYPE + PRIORITY ───────────────────────────────────────────────
KEYWORD_RULES = [
    # (regex pattern, event_type, priority)
    (r"end\s+semester|end\s+term|final\s+exam|theory\s+exam", "exam", "high"),
    (r"mid\s+semester|mid\s+term|midsem", "exam", "high"),
    (r"sessional|internal\s+exam|unit\s+test|class\s+test", "exam", "medium"),
    (r"practical\s+exam|lab\s+exam|viva", "exam", "medium"),
    (r"result|declaration\s+of\s+result|grade\s+release", "academic", "medium"),
    (r"registration|fee\s+payment|enrollment", "academic", "medium"),
    (r"class\s+start|re-?open|reopening|commencement", "academic", "medium"),
    (r"holiday|vacation|break|recess|closure|closed|off", "holiday", "low"),
    (r"republic|independence|gandhi|diwali|holi|eid|christmas|navratri|dussehra", "holiday", "low"),
    (r"fest|festival|techfest|culturals|sports\s+day|annual\s+day|convocation", "event", "optional"),
    (r"workshop|seminar|webinar|conference|hackathon|induction", "event", "optional"),
    (r"submission|project|assignment|report", "academic", "medium"),
    (r"orientation|training|internship", "academic", "low"),
]


def classify_event(title: str) -> tuple[str, str]:
    """
    Classify an event by its title.
    Returns: (event_type, priority)
    """
    lower = title.lower()
    for pattern, etype, priority in KEYWORD_RULES:
        if re.search(pattern, lower):
            return etype, priority
    # Default
    return "academic", "low"


def resolve_year(month_num: int, current_month: int = 5) -> int:
    """
    Resolve the correct year for a given month in an academic calendar.
    Indian academic year: July → June.
    If the extracted month < current month by a large gap, it might be next year.
    """
    if month_num >= 7:
        # July–December → likely ACADEMIC_YEAR - 1 (previous calendar year)
        return ACADEMIC_YEAR - 1
    else:
        # January–June → current ACADEMIC_YEAR
        return ACADEMIC_YEAR


def safe_date(year: int, month: int, day: int) -> Optional[str]:
    """Build an ISO date string, clamping day to valid range."""
    try:
        import calendar
        max_day = calendar.monthrange(year, month)[1]
        day = min(day, max_day)
        return date(year, month, day).isoformat()
    except Exception:
        return None


def parse_day_range_in_month(text: str, month_num: int, year: int) -> tuple[Optional[str], Optional[str]]:
    """Parse 'DD-DD' style range within a single month."""
    m = re.search(r"(\d{1,2})\s*[-–]\s*(\d{1,2})", text)
    if m:
        d1, d2 = int(m.group(1)), int(m.group(2))
        return safe_date(year, month_num, d1), safe_date(year, month_num, d2)
    return None, None


# ─── EXTRACTION PATTERNS ─────────────────────────────────────────────────────

# Pattern A: "DD-DD Event Name" (day range, no month — must be within a month context)
_PATTERN_DAYRANGE = re.compile(
    r"^(\d{1,2})\s*[-–]\s*(\d{1,2})\s+(.+)$"
)

# Pattern B: "MonthName DD-DD Event" or "MonthName DD Event"
_PATTERN_MONTH_DAYRANGE = re.compile(
    r"(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+"
    r"(\d{1,2})\s*[-–]?\s*(\d{1,2})?\s+(.+)",
    re.IGNORECASE
)

# Pattern C: "DD MonthName Event" — e.g. "26 Jan Republic Day"
_PATTERN_DAY_MONTH = re.compile(
    r"^(\d{1,2})\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+"
    r"(.+)$",
    re.IGNORECASE
)

# Pattern D: Full date range "DD MonthName - DD MonthName Event"
_PATTERN_FULL_RANGE = re.compile(
    r"(\d{1,2})\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s*[-–]\s*"
    r"(\d{1,2})\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+"
    r"(.+)",
    re.IGNORECASE
)

# Pattern E: Detect current month context header e.g. "JANUARY 2026" or "January"
# Only match lines that are mostly just month (and optional year), not event lines
_PATTERN_MONTH_HEADER = re.compile(
    r"^\s*(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s*(\d{4})?\s*$",
    re.IGNORECASE
)


def extract_events(text: str) -> list[dict]:
    """
    Main event extraction function.
    Input: cleaned text from academic calendar PDF
    Output: list of structured event dicts
    """
    events = []
    current_month = None  # Track month context for day-only patterns
    current_year = ACADEMIC_YEAR

    lines = text.splitlines()
    logger.info(f"[Extractor] Processing {len(lines)} lines")

    for line in lines:
        line = line.strip()
        if len(line) < 5:
            continue

        # ── Check if this line is a month section header ──────────────────
        mh = _PATTERN_MONTH_HEADER.match(line)
        if mh:
            month_key = mh.group(1).lower().rstrip(".")
            if month_key in MONTH_MAP:
                current_month = MONTH_MAP[month_key]
                current_year = resolve_year(current_month)
                logger.debug(f"[Extractor] Month context → {month_key} ({current_month}/{current_year})")
            continue

        event = None

        # ── Pattern D: Full date range across months ───────────────────────
        m = _PATTERN_FULL_RANGE.search(line)
        if m:
            d1 = int(m.group(1))
            mo1 = MONTH_MAP.get(m.group(2).lower(), None)
            d2 = int(m.group(3))
            mo2 = MONTH_MAP.get(m.group(4).lower(), None)
            title = m.group(5).strip()
            if mo1 and mo2:
                y1 = resolve_year(mo1)
                y2 = resolve_year(mo2)
                etype, priority = classify_event(title)
                event = {
                    "title": clean_title(title),
                    "type": etype,
                    "priority": priority,
                    "start_date": safe_date(y1, mo1, d1),
                    "end_date": safe_date(y2, mo2, d2),
                    "raw": line,
                }

        # ── Pattern B: MonthName DD[-DD] Event ────────────────────────────
        if not event:
            m = _PATTERN_MONTH_DAYRANGE.match(line)
            if m:
                month_key = m.group(1).lower()
                month_num = MONTH_MAP.get(month_key, None)
                d1 = int(m.group(2))
                d2 = int(m.group(3)) if m.group(3) else None
                title = m.group(4).strip()
                if month_num:
                    year = resolve_year(month_num)
                    etype, priority = classify_event(title)
                    event = {
                        "title": clean_title(title),
                        "type": etype,
                        "priority": priority,
                        "start_date": safe_date(year, month_num, d1),
                        "end_date": safe_date(year, month_num, d2) if d2 else safe_date(year, month_num, d1),
                        "raw": line,
                    }
                    current_month = month_num
                    current_year = year

        # ── Pattern C: DD MonthName Event ─────────────────────────────────
        if not event:
            m = _PATTERN_DAY_MONTH.match(line)
            if m:
                d1 = int(m.group(1))
                month_key = m.group(2).lower()
                month_num = MONTH_MAP.get(month_key, None)
                title = m.group(3).strip()
                if month_num:
                    year = resolve_year(month_num)
                    etype, priority = classify_event(title)
                    event = {
                        "title": clean_title(title),
                        "type": etype,
                        "priority": priority,
                        "start_date": safe_date(year, month_num, d1),
                        "end_date": safe_date(year, month_num, d1),
                        "raw": line,
                    }

        # ── Pattern A: DD-DD Event (uses current_month context) ───────────
        if not event and current_month:
            m = _PATTERN_DAYRANGE.match(line)
            if m:
                d1 = int(m.group(1))
                d2 = int(m.group(2))
                title = m.group(3).strip()
                etype, priority = classify_event(title)
                event = {
                    "title": clean_title(title),
                    "type": etype,
                    "priority": priority,
                    "start_date": safe_date(current_year, current_month, d1),
                    "end_date": safe_date(current_year, current_month, d2),
                    "raw": line,
                }

        if event and event.get("start_date"):
            events.append(event)

    # Deduplicate by title + start_date
    seen = set()
    unique_events = []
    for e in events:
        key = (e["title"].lower(), e["start_date"])
        if key not in seen:
            seen.add(key)
            unique_events.append(e)

    logger.info(f"[Extractor] Detected {len(unique_events)} unique events")
    return unique_events


def clean_title(title: str) -> str:
    """Remove trailing punctuation, extra whitespace, and common junk from event titles."""
    title = re.sub(r"\s+", " ", title).strip()
    title = re.sub(r"[:\-–,\.]+$", "", title).strip()
    # Remove leading numbers like "1." or "(i)"
    title = re.sub(r"^[\d\.\(\)ivxlIVXL]+[\s\.\)]+", "", title).strip()
    # Capitalize properly
    return title.title() if title.isupper() else title
