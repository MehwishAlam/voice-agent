"""Call records: live draft state and the final transcript."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import Call


def get_or_create_call(session: Session, call_id: str, caller_number: str | None) -> Call:
    """Load a call and lock its row, so parallel tool calls cannot overwrite each other."""
    query = select(Call).where(Call.call_id == call_id).with_for_update()
    call = session.scalar(query)
    if call:
        return call
    try:
        with session.begin_nested():
            session.add(Call(call_id=call_id, caller_number=caller_number, draft={}))
    except IntegrityError:
        pass  # Another request for the same call created the row first.
    return session.scalars(query).one()


def finish_call(session: Session, call: Call, report: dict[str, Any]) -> Call:
    """Store the end-of-call report. A call that saved nobody is marked incomplete."""
    artifact = report.get("artifact") or {}
    analysis = report.get("analysis") or {}
    if call.status == "in_progress":
        call.status = "incomplete"
    call.ended_reason = report.get("endedReason")
    call.summary = analysis.get("summary")
    call.transcript = artifact.get("transcript")
    call.recording_url = artifact.get("recordingUrl")
    call.started_at = _parse_time(report.get("startedAt")) or call.started_at
    call.ended_at = _parse_time(report.get("endedAt")) or utcnow()
    session.flush()
    return call


def list_calls(session: Session, patient_id: uuid.UUID | None = None, limit: int = 50):
    query = select(Call).order_by(Call.started_at.desc()).limit(limit)
    if patient_id:
        query = query.where(Call.patient_id == patient_id)
    return list(session.scalars(query))


def _parse_time(value: str | None) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    return parsed if parsed and parsed.tzinfo else None
