"""
models/database.py
SQLAlchemy models + SQLite setup for AcadEase academic events.
"""

from sqlalchemy import create_engine, Column, Integer, String, Date, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime

DATABASE_URL = "sqlite:///./acadease.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class AcademicEvent(Base):
    """Stores extracted academic calendar events."""
    __tablename__ = "academic_events"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, index=True, default="demo")
    title = Column(String, nullable=False)
    event_type = Column(String, nullable=False)   # exam | holiday | event | sessional
    priority = Column(String, nullable=False)      # high | medium | low | optional
    start_date = Column(String, nullable=False)    # ISO format: 2026-05-18
    end_date = Column(String, nullable=True)
    month_label = Column(String, nullable=True)    # e.g. "May"
    raw_text = Column(String, nullable=True)       # original parsed line
    created_at = Column(DateTime, default=datetime.utcnow)


def init_db():
    """Create all tables if they don't exist."""
    Base.metadata.create_all(bind=engine)


def get_db():
    """FastAPI dependency — yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
