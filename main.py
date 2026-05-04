"""
AcadEase — Smart Academic Scheduler
Main FastAPI application entry point.
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from typing import Optional

from pdf_router import router as pdf_router
from timetable_router import router as timetable_router
from database import init_db

app = FastAPI(
    title="AcadEase API",
    description="Smart Academic Scheduler — PDF Calendar Pipeline",
    version="2.0.0"
)

# ── CORS ─────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Startup: create DB tables ─────────────────────────────────────────────────
@app.on_event("startup")
def on_startup():
    init_db()


# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(pdf_router, prefix="/api/timetable", tags=["PDF Pipeline"])
app.include_router(timetable_router, prefix="/api/timetable", tags=["Timetable"])


# ── Serve frontend ────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def root():
    with open("index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok", "version": "2.0.0"}


# ── Wellness Chat endpoint (/api/chat) ────────────────────────────────────────
class ChatMessage(BaseModel):
    message: str
    stress_level: Optional[str] = "mild"
    user_name: Optional[str] = "Student"


CHAT_RESPONSES = {
    "stress":      "Take a deep breath 🌿 Try the 4-7-8 technique: inhale 4s, hold 7s, exhale 8s. You've got this!",
    "exam":        "For exam prep, use Pomodoro — 25 min study + 5 min break. Reviewing within 24h boosts retention from 20% to 60%! 📚",
    "sleep":       "Good sleep is critical! No screens 30 min before bed, keep the room cool. A regular sleep schedule works wonders 😴",
    "motivat":     "Motivation follows action — start with just 2 minutes on any task and your brain will want to continue! 💪",
    "focus":       "Remove your phone from sight, use white noise, and work in 25-min Pomodoro blocks for laser focus 🧠",
    "sad":         "Your feelings are valid 💚 A 5-min walk or talking to a friend helps. If it persists, please reach out to your campus counselor.",
    "anxious":     "Anxiety is your brain being overly protective. Ground yourself: name 5 things you can see, 4 you can touch, 3 you hear 🌿",
    "overwhelm":   "Break it down — pick ONE task, set a 10-min timer, and just start. Small wins build momentum! ⭐",
}


@app.post("/api/chat")
def chat(payload: ChatMessage):
    msg = payload.message.lower()
    for keyword, response in CHAT_RESPONSES.items():
        if keyword in msg:
            return {"response": response, "status": "ok"}
    return {
        "response": (
            f"Hi {payload.user_name}! I'm here to support your wellness journey. "
            "Ask me about stress, sleep, focus, motivation, or exam tips 🌿"
        ),
        "status": "ok"
    }


# ── Mood endpoint (/api/mood) ──────────────────────────────────────────────────
class MoodPayload(BaseModel):
    user_id: str = "demo"
    mood: str
    stress_level: Optional[str] = "mild"
    note: Optional[str] = ""


_mood_store: dict = {}  # in-memory; replace with DB if needed


@app.post("/api/mood")
def log_mood(payload: MoodPayload):
    _mood_store[payload.user_id] = {
        "mood": payload.mood,
        "stress_level": payload.stress_level,
        "note": payload.note,
    }
    return {"success": True, "message": "Mood logged", "data": _mood_store[payload.user_id]}


@app.get("/api/mood/{user_id}")
def get_mood(user_id: str):
    data = _mood_store.get(user_id, {"mood": "neutral", "stress_level": "mild"})
    return {"success": True, "user_id": user_id, **data}
