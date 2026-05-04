"""
services/timetable_generator.py
Generates a weekly timetable from stored academic events.

Algorithm:
- Identifies all exams and their dates
- Calculates Priority = Difficulty / DaysUntilExam
- Fills study slots in the 7 days before each exam
- Inserts hobby/wellness slots in free afternoon blocks
- Returns flat list of slots for the frontend timetable grid
"""

import logging
from datetime import date, timedelta
from typing import Optional

logger = logging.getLogger("acadease.timetable")

# ─── CONFIG ──────────────────────────────────────────────────────────────────
STUDY_HOURS = [9, 11, 14, 16]      # Hours when study slots can be placed
WELLNESS_HOURS = [17, 18]           # Hours for hobbies/wellness
BREAK_HOUR = 13                     # Lunch break
SLEEP_START = 22                    # No slots after this hour

# Default subjects used when no specific subject is provided
DEFAULT_SUBJECTS = ["DSA", "OS", "DBMS", "Maths", "Networks", "COA", "AI"]

# Hobby → icon mapping
HOBBY_ICONS = {
    "music": "🎵", "gym": "💪", "yoga": "🧘", "reading": "📖",
    "gaming": "🎮", "art": "🎨", "running": "🏃", "cooking": "🍳",
    "meditation": "🧘", "football": "⚽", "cricket": "🏏",
    "chess": "♟️", "dancing": "💃", "swimming": "🏊",
}

# Days of the week
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def days_until(target_date_str: str, from_date: Optional[date] = None) -> int:
    """Calculate days between today and a target date string (ISO format)."""
    try:
        target = date.fromisoformat(target_date_str)
        base = from_date or date.today()
        delta = (target - base).days
        return max(delta, 0)
    except Exception:
        return 999


def compute_exam_priority(event: dict, base_date: Optional[date] = None) -> float:
    """
    Priority = Difficulty / DaysUntilExam
    Higher number = more urgent study needed.
    """
    difficulty_map = {
        "high": 9.0,
        "medium": 6.0,
        "low": 3.0,
        "optional": 1.0,
    }
    difficulty = difficulty_map.get(event.get("priority", "low"), 3.0)
    days = days_until(event.get("start_date", ""), base_date)

    if days == 0:
        return difficulty * 10  # Exam day itself — maximum priority
    return round(difficulty / days, 4)


def get_exam_events(events: list[dict]) -> list[dict]:
    """Filter and sort exam events by urgency."""
    exams = [e for e in events if e.get("type") in ("exam",)]
    exams.sort(key=lambda e: days_until(e.get("start_date", "")))
    return exams


def get_holiday_dates(events: list[dict]) -> set[str]:
    """Return a set of ISO date strings that are holidays."""
    holidays = set()
    for e in events:
        if e.get("type") == "holiday":
            start = e.get("start_date")
            end = e.get("end_date") or start
            if start:
                try:
                    s = date.fromisoformat(start)
                    f = date.fromisoformat(end)
                    current = s
                    while current <= f:
                        holidays.add(current.isoformat())
                        current += timedelta(days=1)
                except Exception:
                    pass
    return holidays


def generate_timetable(
    events: list[dict],
    user_id: str = "demo",
    hobbies: list[str] = None,
    subjects: list[str] = None,
    week_start: Optional[date] = None,
) -> dict:
    """
    Generate a 7-day timetable.

    Args:
        events: list of extracted academic events from DB
        user_id: user identifier
        hobbies: list of hobby strings e.g. ["music", "gym"]
        subjects: list of subject names (fallback to DEFAULT_SUBJECTS)
        week_start: first day of the week (defaults to next Monday)

    Returns:
        dict with slots, summary, and metadata
    """
    hobbies = hobbies or []
    subjects = subjects or DEFAULT_SUBJECTS
    week_start = week_start or _next_monday()
    holiday_dates = get_holiday_dates(events)
    exams = get_exam_events(events)

    logger.info(
        f"[Timetable] Generating for user={user_id}, "
        f"exams={len(exams)}, hobbies={hobbies}, week_start={week_start}"
    )

    # Build exam urgency map: date_str → [exam_label, ...]
    exam_on_day = {}
    for exam in exams:
        sd = exam.get("start_date")
        if sd:
            exam_on_day.setdefault(sd, []).append(exam)

    slots = []
    subject_index = 0

    for day_offset in range(7):
        current_day = week_start + timedelta(days=day_offset)
        day_str = current_day.isoformat()
        day_label = DAYS[day_offset]
        is_holiday = day_str in holiday_dates
        exam_today = exam_on_day.get(day_str, [])

        # ── Exam day slot ────────────────────────────────────────────────
        if exam_today:
            exam_name = exam_today[0].get("title", "Exam")
            slots.append({
                "day": day_offset,
                "hour": 9,
                "type": "slot-exam",
                "label": f"📋 {exam_name}",
                "date": day_str,
                "day_label": day_label,
            })
            # Add a short break after exam
            slots.append({
                "day": day_offset,
                "hour": 14,
                "type": "slot-break",
                "label": "Rest & Recovery 🌿",
                "date": day_str,
                "day_label": day_label,
            })
            continue  # Skip normal scheduling on exam day

        if is_holiday:
            # Mark the whole day and optionally add a hobby
            slots.append({
                "day": day_offset,
                "hour": 10,
                "type": "slot-break",
                "label": "🎉 Holiday",
                "date": day_str,
                "day_label": day_label,
            })
            _add_hobby_slots(slots, hobbies, day_offset, [11, 15], day_str, day_label)
            continue

        # ── Find upcoming exams to prioritize study topics ───────────────
        upcoming = [
            e for e in exams
            if days_until(e.get("start_date", ""), current_day) <= 14
        ]
        upcoming.sort(key=lambda e: compute_exam_priority(e, current_day), reverse=True)

        # ── Morning study slots (based on upcoming exams) ────────────────
        study_hours_today = [9, 11]
        for i, hour in enumerate(study_hours_today):
            if upcoming and i < len(upcoming):
                exam = upcoming[i % len(upcoming)]
                label = f"📚 {_subject_for_exam(exam, subjects)}"
                days_left = days_until(exam.get("start_date", ""), current_day)
                if days_left <= 3:
                    label += " ⚠️"
            else:
                label = f"📚 {subjects[subject_index % len(subjects)]}"
                subject_index += 1
            slots.append({
                "day": day_offset,
                "hour": hour,
                "type": "slot-study",
                "label": label,
                "date": day_str,
                "day_label": day_label,
            })

        # ── Lunch break ──────────────────────────────────────────────────
        slots.append({
            "day": day_offset,
            "hour": BREAK_HOUR,
            "type": "slot-break",
            "label": "🍽️ Lunch Break",
            "date": day_str,
            "day_label": day_label,
        })

        # ── Afternoon study ──────────────────────────────────────────────
        afternoon_subject = subjects[subject_index % len(subjects)]
        subject_index += 1
        slots.append({
            "day": day_offset,
            "hour": 14,
            "type": "slot-study",
            "label": f"📖 {afternoon_subject} Revision",
            "date": day_str,
            "day_label": day_label,
        })

        # ── Evening wellness / hobbies ────────────────────────────────────
        _add_hobby_slots(slots, hobbies, day_offset, WELLNESS_HOURS, day_str, day_label)

    # Build summary
    exam_count = len(exams)
    nearest_exam = exams[0] if exams else None
    summary = {
        "week_start": week_start.isoformat(),
        "total_slots": len(slots),
        "exam_count": exam_count,
        "nearest_exam": nearest_exam.get("title") if nearest_exam else None,
        "nearest_exam_date": nearest_exam.get("start_date") if nearest_exam else None,
        "days_until_nearest_exam": days_until(nearest_exam.get("start_date", "")) if nearest_exam else None,
    }

    logger.info(f"[Timetable] Generated {len(slots)} slots, {exam_count} exams tracked")
    return {"success": True, "slots": slots, "summary": summary}


def _next_monday() -> date:
    """Return the date of the next Monday (or today if Monday)."""
    today = date.today()
    days_ahead = (0 - today.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return today + timedelta(days=days_ahead)


def _add_hobby_slots(
    slots: list,
    hobbies: list[str],
    day_offset: int,
    hours: list[int],
    day_str: str,
    day_label: str,
):
    """Add wellness/hobby slots for the given hours."""
    for i, hour in enumerate(hours):
        if hobbies and i < len(hobbies):
            hobby = hobbies[i % len(hobbies)]
            icon = HOBBY_ICONS.get(hobby.lower(), "⭐")
            label = f"{icon} {hobby.title()}"
        else:
            label = "🧘 Wellness Break"
        slots.append({
            "day": day_offset,
            "hour": hour,
            "type": "slot-wellness",
            "label": label,
            "date": day_str,
            "day_label": day_label,
        })


def _subject_for_exam(exam: dict, subjects: list[str]) -> str:
    """
    Map an exam title to a likely subject name.
    Falls back to cycling through subjects list.
    """
    title = exam.get("title", "").lower()
    subject_keywords = {
        "dsa": "DSA", "data structure": "DSA", "algorithm": "DSA",
        "os": "Operating Systems", "operating system": "Operating Systems",
        "dbms": "DBMS", "database": "DBMS",
        "network": "Networks", "computer network": "Networks",
        "maths": "Mathematics", "math": "Mathematics", "calculus": "Mathematics",
        "physics": "Physics", "chemistry": "Chemistry",
        "ai": "Artificial Intelligence", "machine learning": "ML",
        "coa": "COA", "computer organization": "COA",
    }
    for keyword, subject in subject_keywords.items():
        if keyword in title:
            return subject
    # Use exam title as subject
    words = exam.get("title", "Exam").split()
    return " ".join(words[:3])  # First 3 words of exam title
