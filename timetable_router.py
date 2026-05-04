"""
routers/timetable_router.py
FastAPI router for timetable generation.

POST /api/timetable/generate  → generate smart weekly timetable
GET  /api/timetable/preview   → preview upcoming events (next 30 days)
"""

import logging
from datetime import date
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db, AcademicEvent
from timetable_generator import generate_timetable

logger = logging.getLogger("acadease.timetable_router")

router = APIRouter()


class GenerateRequest(BaseModel):
    user_id: str = Field(default="demo", description="User identifier")
    hobbies: List[str] = Field(default=[], description='e.g. ["music", "gym"]')
    subjects: Optional[List[str]] = Field(default=None, description="Override subject list")
    week_start: Optional[str] = Field(
        default=None,
        description="ISO date of week start (defaults to next Monday)"
    )


@router.post("/generate")
def generate(body: GenerateRequest, db: Session = Depends(get_db)):
    """
    Generate a 7-day smart timetable based on stored academic events.
    Allocates study slots before exams and hobby slots in free periods.
    """
    # Fetch all events for this user
    db_events = (
        db.query(AcademicEvent)
        .filter(AcademicEvent.user_id == body.user_id)
        .all()
    )

    if not db_events:
        logger.warning(f"[Generate] No events found for user={body.user_id}")
        # Return a generic timetable even with no events
        events = []
    else:
        events = [
            {
                "title": e.title,
                "type": e.event_type,
                "priority": e.priority,
                "start_date": e.start_date,
                "end_date": e.end_date,
            }
            for e in db_events
        ]

    logger.info(f"[Generate] {len(events)} events loaded for user={body.user_id}")

    # Parse week_start if provided
    week_start = None
    if body.week_start:
        try:
            week_start = date.fromisoformat(body.week_start)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid week_start format. Use ISO date: YYYY-MM-DD"
            )

    result = generate_timetable(
        events=events,
        user_id=body.user_id,
        hobbies=body.hobbies,
        subjects=body.subjects,
        week_start=week_start,
    )

    return result


@router.get("/preview")
def preview_upcoming(
    user_id: str = Query(default="demo"),
    days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
):
    """
    Preview upcoming academic events for the next N days.
    Useful for showing a mini calendar on the frontend.
    """
    today = date.today()
    cutoff = (today.replace(day=today.day + days)).isoformat() if False else None

    events = (
        db.query(AcademicEvent)
        .filter(AcademicEvent.user_id == user_id)
        .order_by(AcademicEvent.start_date)
        .all()
    )

    upcoming = []
    for e in events:
        if not e.start_date:
            continue
        try:
            ev_date = date.fromisoformat(e.start_date)
            delta = (ev_date - today).days
            if 0 <= delta <= days:
                upcoming.append({
                    "id": e.id,
                    "title": e.title,
                    "type": e.event_type,
                    "priority": e.priority,
                    "start_date": e.start_date,
                    "end_date": e.end_date,
                    "days_until": delta,
                })
        except Exception:
            continue

    return {
        "success": True,
        "user_id": user_id,
        "upcoming_count": len(upcoming),
        "events": upcoming,
    }
