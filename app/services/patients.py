"""Patient persistence. Shared by the REST API and the voice agent."""

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import Patient
from app.schemas import PatientCreate, PatientUpdate


def list_patients(
    session: Session,
    *,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[Patient], int]:
    """Return one page of active patients, newest first, and the total match count."""
    query = select(Patient).where(Patient.deleted_at.is_(None))
    if last_name:
        query = query.where(func.lower(Patient.last_name) == last_name.strip().lower())
    if date_of_birth:
        query = query.where(Patient.date_of_birth == date_of_birth)
    if phone_number:
        query = query.where(Patient.phone_number == phone_number)

    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = query.order_by(Patient.created_at.desc(), Patient.patient_id).limit(limit).offset(offset)
    return list(session.scalars(page)), total


def get_patient(session: Session, patient_id: uuid.UUID) -> Patient | None:
    patient = session.get(Patient, patient_id)
    return patient if patient and patient.deleted_at is None else None


def find_by_phone(session: Session, phone_number: str) -> list[Patient]:
    query = select(Patient).where(
        Patient.phone_number == phone_number, Patient.deleted_at.is_(None)
    )
    return list(session.scalars(query.order_by(Patient.created_at)))


def find_same_person(session: Session, data: PatientCreate) -> Patient | None:
    """Find a record with the same phone, birth date and name."""
    for patient in find_by_phone(session, data.phone_number):
        same_name = (patient.first_name.lower(), patient.last_name.lower()) == (
            data.first_name.lower(),
            data.last_name.lower(),
        )
        if same_name and patient.date_of_birth == data.date_of_birth:
            return patient
    return None


# The write functions flush but do not commit, so callers choose the transaction boundary.


def create_patient(session: Session, data: PatientCreate) -> Patient:
    patient = Patient(**data.model_dump())
    session.add(patient)
    session.flush()
    return patient


def update_patient(session: Session, patient: Patient, changes: PatientUpdate) -> Patient:
    for name in changes.model_fields_set:
        setattr(patient, name, getattr(changes, name))
    session.flush()
    return patient


def soft_delete_patient(session: Session, patient: Patient) -> None:
    patient.deleted_at = utcnow()
    session.flush()
