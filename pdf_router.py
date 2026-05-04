"""
routers/pdf_router.py
FastAPI router for PDF upload and event extraction.

POST /api/timetable/upload-pdf
POST /api/timetable/events          → list stored events
DELETE /api/timetable/events/{id}   → delete an event
"""

import os
import uuid
import asyncio
import logging
import tempfile
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db, init_db, AcademicEvent
from pdf_extractor import extract_text_from_pdf
from text_cleaner import clean_text
from event_extractor import extract_events

logger = logging.getLogger("acadease.pdf_router")

# Extraction is CPU-heavy; keep bounded so the client never waits unbounded time.
EXTRACT_TIMEOUT_SEC = 120.0

router = APIRouter()

TEMP_DIR = os.path.join(tempfile.gettempdir(), "acadease_uploads")
os.makedirs(TEMP_DIR, exist_ok=True)


@router.on_event("startup")
def startup():
    init_db()


@router.post("/upload-pdf")
async def upload_pdf(
    file: UploadFile = File(...),
    user_id: str = Query(default="demo"),
    db: Session = Depends(get_db),
):
    """
    Upload an academic calendar PDF.
    Extracts text → cleans → detects events → stores in DB → returns events.
    """
    # ── Validate file type ──────────────────────────────────────────────────
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are accepted. Please upload a .pdf file."
        )

    if file.size and file.size > 20 * 1024 * 1024:  # 20 MB limit
        raise HTTPException(status_code=413, detail="File too large. Max 20MB.")

    # ── Save to temp location ───────────────────────────────────────────────
    temp_filename = f"{uuid.uuid4().hex}.pdf"
    temp_path = os.path.join(TEMP_DIR, temp_filename)

    try:
        content = await file.read()
        with open(temp_path, "wb") as f:
            f.write(content)

        logger.info(f"[Upload] Saved {file.filename} → {temp_path} ({len(content)} bytes)")

        # ── Extract raw text (thread pool + timeout — avoids blocking the event loop) ─
        try:
            loop = asyncio.get_running_loop()
            raw_text, method = await asyncio.wait_for(
                loop.run_in_executor(None, extract_text_from_pdf, temp_path),
                timeout=EXTRACT_TIMEOUT_SEC,
            )
        except asyncio.TimeoutError:
            logger.error("[Upload] PDF text extraction timed out")
            raise HTTPException(
                status_code=504,
                detail=(
                    "PDF processing timed out. Try a smaller PDF, or export the calendar "
                    "as a text-based PDF instead of a scanned image."
                ),
            )

        if not raw_text or len(raw_text.strip()) < 30:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Could not extract readable text from this PDF. "
                    "If it's a scanned document, ensure pytesseract and PyMuPDF are installed."
                )
            )

        logger.info(f"[Upload] Text extracted via {method}: {len(raw_text)} chars")

        # ── Clean text ──────────────────────────────────────────────────────
        clean = clean_text(raw_text)

        # ── Extract events ──────────────────────────────────────────────────
        events = extract_events(clean)
        logger.info(f"[Upload] {len(events)} events detected")

        if not events:
            return {
                "success": True,
                "message": (
                    "PDF was processed but no academic events were detected. "
                    "The calendar format may differ from expected patterns. "
                    "Try uploading a standard academic calendar PDF."
                ),
                "extraction_method": method,
                "extracted_text_preview": clean[:500],
                "events": [],
                "stored_count": 0,
            }

        # ── Store events in DB ──────────────────────────────────────────────
        # Remove old events for this user before inserting new ones
        db.query(AcademicEvent).filter(AcademicEvent.user_id == user_id).delete()
        db.commit()

        stored = []
        for ev in events:
            db_event = AcademicEvent(
                user_id=user_id,
                title=ev["title"],
                event_type=ev["type"],
                priority=ev["priority"],
                start_date=ev["start_date"],
                end_date=ev.get("end_date"),
                raw_text=ev.get("raw", ""),
            )
            db.add(db_event)
            stored.append(ev)

        db.commit()
        logger.info(f"[Upload] Stored {len(stored)} events for user={user_id}")

        return {
            "success": True,
            "extraction_method": method,
            "extracted_text_preview": clean[:500],
            "total_chars_extracted": len(raw_text),
            "events": stored,
            "stored_count": len(stored),
            "breakdown": {
                "exams": sum(1 for e in stored if e["type"] == "exam"),
                "holidays": sum(1 for e in stored if e["type"] == "holiday"),
                "events": sum(1 for e in stored if e["type"] == "event"),
                "academic": sum(1 for e in stored if e["type"] == "academic"),
            }
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"[Upload] Unexpected error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal error processing PDF: {str(e)}")

    finally:
        # Always clean up temp file
        if os.path.exists(temp_path):
            os.remove(temp_path)


@router.get("/events")
def get_events(
    user_id: str = Query(default="demo"),
    event_type: str = Query(default=None),
    db: Session = Depends(get_db),
):
    """List all stored academic events for a user."""
    query = db.query(AcademicEvent).filter(AcademicEvent.user_id == user_id)
    if event_type:
        query = query.filter(AcademicEvent.event_type == event_type)
    events = query.order_by(AcademicEvent.start_date).all()

    return {
        "success": True,
        "user_id": user_id,
        "count": len(events),
        "events": [
            {
                "id": e.id,
                "title": e.title,
                "type": e.event_type,
                "priority": e.priority,
                "start_date": e.start_date,
                "end_date": e.end_date,
            }
            for e in events
        ]
    }


@router.delete("/events/{event_id}")
def delete_event(event_id: int, db: Session = Depends(get_db)):
    """Delete a specific event by ID."""
    event = db.query(AcademicEvent).filter(AcademicEvent.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    db.delete(event)
    db.commit()
    return {"success": True, "deleted_id": event_id}


@router.delete("/events")
def clear_events(user_id: str = Query(default="demo"), db: Session = Depends(get_db)):
    """Clear all events for a user."""
    deleted = db.query(AcademicEvent).filter(AcademicEvent.user_id == user_id).delete()
    db.commit()
    return {"success": True, "deleted_count": deleted}
