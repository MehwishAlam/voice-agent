"""What the voice agent can do.

The server, not the language model, owns the in-progress registration. The model sends each
answer as it hears it; the server validates it, stores it on the call's draft and replies with
the full state. Saving commits that draft, so the model never retypes the record and what the
caller confirmed is exactly what is stored.

Every tool returns a small dict that the model turns into speech.
"""

import json
import logging
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Call, Patient
from app.schemas import PATIENT_FIELDS, REQUIRED_FIELDS, PatientCreate, PatientOut, PatientUpdate
from app.services import appointments, patients
from app.services.calls import get_or_create_call

logger = logging.getLogger("voice.tools")

MAX_FAILED_VERIFICATIONS = 3
_CLEARABLE = set(PATIENT_FIELDS) - set(REQUIRED_FIELDS) - {"preferred_language"}


def save_answers(session: Session, call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """Validate and store any subset of fields. Good values are kept even if others fail."""
    draft, saved, problems = dict(call.draft), [], {}
    for name, value in args.items():
        if name not in PATIENT_FIELDS or value in (None, ""):
            continue
        try:
            checked = PatientUpdate.model_validate({name: str(value)})
        except ValidationError as exc:
            problems[name] = _message(exc)
            # Drop any older value: the caller has just told us it is not right.
            draft.pop(name, None)
        else:
            draft.update(checked.model_dump(mode="json", exclude_unset=True))
            saved.append(name)
    for name in args.get("remove_fields") or []:
        if name in _CLEARABLE:
            # When updating, null erases the stored value; otherwise just forget the answer.
            if call.updating_patient_id:
                draft[name] = None
            else:
                draft.pop(name, None)
    call.draft = draft

    result = {"ok": not problems, "saved": saved, "problems": problems, **_progress(call)}
    if "phone_number" in saved and not call.updating_patient_id:
        matches = [
            f"{p.first_name} {p.last_name}"
            for p in patients.find_by_phone(session, draft["phone_number"])
            if p.patient_id != call.patient_id
        ]
        if matches:
            result["existing_records"] = matches
    return result


def start_update(session: Session, call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """Switch to updating an existing record once the birth date on file matches."""
    phone = call.draft.get("phone_number")
    if not phone:
        return _refuse("Collect the phone number with save_answers first.")
    if call.failed_verifications >= MAX_FAILED_VERIFICATIONS:
        return _refuse("Too many failed attempts. Offer a follow-up call from the clinic staff.")
    try:
        born = PatientUpdate.model_validate({"date_of_birth": args.get("date_of_birth")})
    except ValidationError as exc:
        return _refuse(_message(exc))

    matches = [
        p for p in patients.find_by_phone(session, phone) if p.date_of_birth == born.date_of_birth
    ]
    if len(matches) > 1:  # Twins sharing a phone number.
        first_name = str(args.get("first_name") or "").strip().lower()
        matches = [p for p in matches if p.first_name.lower() == first_name]
        if not matches:
            return _refuse("More than one record matches. Ask for the first name on the record.")
    if not matches:
        call.failed_verifications += 1
        return _refuse("That date of birth does not match our record. Ask them to repeat it.")

    patient = matches[0]
    on_file = _as_draft(patient)
    call.updating_patient_id = patient.patient_id
    # Keep anything already mentioned that differs from the record; it is a pending change.
    call.draft = {k: value for k, value in call.draft.items() if value != on_file.get(k)}
    return {"ok": True, "verified": patient.first_name, **_progress(call)}


def save_patient(session: Session, call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """Commit the confirmed draft as a new patient or as changes to a verified one."""
    if args.get("caller_confirmed") is not True:
        return _refuse("Read the details back and get a clear yes before saving.")
    if not call.draft:
        if call.patient_id and not call.updating_patient_id:
            return {"ok": True, "outcome": "already_saved"}  # A retry of a save that worked.
        return _refuse("There is nothing to save yet.")

    if call.updating_patient_id:
        patient = patients.get_patient(session, call.updating_patient_id)
        if patient is None:
            return _refuse("That record is no longer available. Offer to register them as new.")
        patients.update_patient(session, patient, PatientUpdate.model_validate(call.draft))
        outcome = "updated"
    else:
        missing = _missing(call)
        if missing:
            return {"ok": False, "message": "Some details are missing.", "still_needed": missing}
        data = PatientCreate.model_validate(call.draft)
        patient = patients.find_same_person(session, data)
        if patient:  # Same phone, birth date and name: refresh the record, do not duplicate it.
            patients.update_patient(session, patient, PatientUpdate.model_validate(call.draft))
            outcome = "updated"
        else:
            patient = patients.create_patient(session, data)
            outcome = "registered"

    logger.info(
        "patient %s call_id=%s payload=%s",
        outcome,
        call.call_id,
        json.dumps(PatientOut.model_validate(patient).model_dump(mode="json")),
    )
    call.patient_id, call.status = patient.patient_id, outcome
    call.draft, call.updating_patient_id = {}, None
    return {"ok": True, "outcome": outcome, "first_name": patient.first_name}


def start_over(session: Session, call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """Forget every unsaved answer. Records that were already saved are not touched."""
    call.draft, call.updating_patient_id = {}, None
    return {"ok": True, **_progress(call)}


def list_appointment_slots(session: Session, call: Call, args: dict[str, Any]) -> dict[str, Any]:
    slots = appointments.open_slots(session)
    return {
        "ok": True,
        "slots": {appointments.slot_id(s): appointments.spoken_time(s) for s in slots},
    }


def book_appointment(session: Session, call: Call, args: dict[str, Any]) -> dict[str, Any]:
    if not call.patient_id:
        return _refuse("Save the patient's registration before booking.")
    try:
        slot = appointments.book(session, call.patient_id, str(args.get("slot_id") or ""))
    except appointments.SlotUnavailable:
        return _refuse("That time is not available. Call list_appointment_slots and offer another.")
    return {"ok": True, "booked": appointments.spoken_time(slot)}


TOOLS: dict[str, Callable[[Session, Call, dict[str, Any]], dict[str, Any]]] = {
    tool.__name__: tool
    for tool in (
        save_answers,
        start_update,
        save_patient,
        start_over,
        list_appointment_slots,
        book_appointment,
    )
}


def run_tool(
    session: Session, call_id: str, caller_number: str | None, name: str, args: dict[str, Any]
) -> dict[str, Any]:
    """Run one tool in its own transaction. Always returns something the agent can say."""
    tool = TOOLS.get(name)
    if tool is None:
        logger.error("unknown tool %r call_id=%s", name, call_id)
        return _refuse("That action is not available.")
    try:
        call = get_or_create_call(session, call_id, caller_number)
        result = tool(session, call, args)
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        logger.exception("database error in %s call_id=%s args=%s", name, call_id, args)
        return {
            "ok": False,
            "system_error": True,
            "message": "Our system had a problem and this was NOT saved. Tell the caller, "
            "apologise, and try once more.",
        }
    except Exception:
        session.rollback()
        logger.exception("unexpected error in %s call_id=%s args=%s", name, call_id, args)
        return {
            "ok": False,
            "system_error": True,
            "message": "Something went wrong and this was NOT saved. Tell the caller, "
            "apologise, and offer a follow-up call from the clinic staff.",
        }
    logger.info("tool %s call_id=%s ok=%s", name, call_id, result["ok"])
    return result


def _progress(call: Call) -> dict[str, Any]:
    if call.updating_patient_id:
        return {"mode": "update", "pending_changes": call.draft}
    progress = {"mode": "new", "collected": call.draft, "still_needed": _missing(call)}
    # Sent only when it is real. Web calls and blocked numbers have none, and the model would
    # otherwise ask about "the number you're calling from" anyway.
    if call.caller_number and "phone_number" not in call.draft:
        progress["calling_from"] = call.caller_number
    return progress


def _missing(call: Call) -> list[str]:
    return [name for name in REQUIRED_FIELDS if name not in call.draft]


def _as_draft(patient: Patient) -> dict[str, Any]:
    return PatientOut.model_validate(patient).model_dump(mode="json", include=set(PATIENT_FIELDS))


def _refuse(message: str) -> dict[str, Any]:
    return {"ok": False, "message": message}


def _message(exc: ValidationError) -> str:
    return exc.errors()[0]["msg"].removeprefix("Value error, ")
