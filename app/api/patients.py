"""REST endpoints for patients. HTTP concerns only; the work happens in app.services."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.deps import SessionDep, require_api_key
from app.models import Patient
from app.schemas import (
    AppointmentOut,
    BirthDate,
    CallOut,
    Envelope,
    PatientCreate,
    PatientOut,
    PatientUpdate,
    Phone,
)
from app.services import appointments, calls, patients

router = APIRouter(prefix="/patients", tags=["patients"], dependencies=[Depends(require_api_key)])


def active_patient(patient_id: uuid.UUID, session: SessionDep) -> Patient:
    patient = patients.get_patient(session, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    return patient


PatientDep = Annotated[Patient, Depends(active_patient)]


@router.get("")
def list_patients(
    session: SessionDep,
    response: Response,
    last_name: Annotated[str | None, Query(description="Exact match, any case")] = None,
    date_of_birth: Annotated[BirthDate | None, Query(description="MM/DD/YYYY")] = None,
    phone_number: Annotated[Phone | None, Query(description="Any common U.S. format")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Envelope[list[PatientOut]]:
    """List patients, newest first. X-Total-Count holds the number of matches."""
    found, total = patients.list_patients(
        session,
        last_name=last_name,
        date_of_birth=date_of_birth,
        phone_number=phone_number,
        limit=limit,
        offset=offset,
    )
    response.headers["X-Total-Count"] = str(total)
    return Envelope(data=[PatientOut.model_validate(p) for p in found])


@router.get("/{patient_id}")
def get_patient(patient: PatientDep) -> Envelope[PatientOut]:
    return Envelope(data=PatientOut.model_validate(patient))


@router.post("", status_code=201)
def create_patient(data: PatientCreate, session: SessionDep) -> Envelope[PatientOut]:
    patient = patients.create_patient(session, data)
    session.commit()
    return Envelope(data=PatientOut.model_validate(patient))


@router.put("/{patient_id}")
def update_patient(
    patient: PatientDep, changes: PatientUpdate, session: SessionDep
) -> Envelope[PatientOut]:
    """Partial update: only the fields sent are changed."""
    patients.update_patient(session, patient, changes)
    session.commit()
    return Envelope(data=PatientOut.model_validate(patient))


@router.delete("/{patient_id}")
def delete_patient(patient: PatientDep, session: SessionDep) -> Envelope[dict[str, uuid.UUID]]:
    """Soft delete: sets deleted_at and hides the record from every other endpoint."""
    patients.soft_delete_patient(session, patient)
    session.commit()
    return Envelope(data={"patient_id": patient.patient_id})


@router.get("/{patient_id}/calls")
def list_patient_calls(patient: PatientDep, session: SessionDep) -> Envelope[list[CallOut]]:
    """Transcripts and summaries of the calls that created or updated this patient."""
    found = calls.list_calls(session, patient_id=patient.patient_id)
    return Envelope(data=[CallOut.model_validate(c) for c in found])


@router.get("/{patient_id}/appointments")
def list_patient_appointments(
    patient: PatientDep, session: SessionDep
) -> Envelope[list[AppointmentOut]]:
    found = appointments.list_for_patient(session, patient.patient_id)
    return Envelope(
        data=[
            AppointmentOut(
                appointment_id=a.appointment_id,
                starts_at=a.starts_at,
                starts_at_local=appointments.spoken_time(a.starts_at),
            )
            for a in found
        ]
    )
