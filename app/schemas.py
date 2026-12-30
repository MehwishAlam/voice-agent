"""Request and response shapes for the REST API, built on the rules in app.validation."""

import uuid
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
    model_validator,
)

from app import validation as v


def _text(label: str, max_length: int):
    return Annotated[str, AfterValidator(lambda s: v.clean_text(s, label, max_length))]


def _name(label: str):
    return Annotated[str, AfterValidator(lambda s: v.clean_name(s, label))]


def _phone(label: str):
    return Annotated[str, AfterValidator(lambda s: v.clean_phone(s, label))]


def _parse_date(value: Any) -> date:
    if not isinstance(value, str | date):
        raise ValueError("Date of birth must be text in MM/DD/YYYY format")
    return v.parse_birth_date(value)


# Only in JSON: the database layer needs the real date object.
_AS_US_DATE = PlainSerializer(lambda d: d.strftime("%m/%d/%Y"), return_type=str, when_used="json")

BirthDate = Annotated[
    date,
    BeforeValidator(_parse_date),
    _AS_US_DATE,
    WithJsonSchema({"type": "string", "description": "MM/DD/YYYY", "example": "04/12/1985"}),
]

FirstName = _name("First name")
LastName = _name("Last name")
Sex = Annotated[
    str, AfterValidator(v.clean_sex), WithJsonSchema({"type": "string", "enum": [*v.SEX_VALUES]})
]
Phone = _phone("Phone number")
Email = Annotated[str, AfterValidator(v.clean_email)]
AddressLine1 = _text("Street address", 200)
AddressLine2 = _text("Address line 2", 100)
City = _text("City", 100)
State = Annotated[str, AfterValidator(v.clean_state)]
ZipCode = Annotated[str, AfterValidator(v.clean_zip)]
InsuranceProvider = _text("Insurance provider", 100)
MemberId = Annotated[str, AfterValidator(v.clean_member_id)]
Language = _text("Preferred language", 50)
ContactName = _text("Emergency contact name", 100)
ContactPhone = _phone("Emergency contact phone")


class PatientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: FirstName
    last_name: LastName
    date_of_birth: BirthDate
    sex: Sex
    phone_number: Phone
    email: Email | None = None
    address_line_1: AddressLine1
    address_line_2: AddressLine2 | None = None
    city: City
    state: State
    zip_code: ZipCode
    insurance_provider: InsuranceProvider | None = None
    insurance_member_id: MemberId | None = None
    preferred_language: Language = "English"
    emergency_contact_name: ContactName | None = None
    emergency_contact_phone: ContactPhone | None = None


REQUIRED_FIELDS = tuple(n for n, f in PatientCreate.model_fields.items() if f.is_required())
PATIENT_FIELDS = tuple(PatientCreate.model_fields)


class PatientUpdate(BaseModel):
    """Partial update. Omitted fields are untouched; null clears an optional field."""

    model_config = ConfigDict(extra="forbid")

    first_name: FirstName | None = None
    last_name: LastName | None = None
    date_of_birth: BirthDate | None = None
    sex: Sex | None = None
    phone_number: Phone | None = None
    email: Email | None = None
    address_line_1: AddressLine1 | None = None
    address_line_2: AddressLine2 | None = None
    city: City | None = None
    state: State | None = None
    zip_code: ZipCode | None = None
    insurance_provider: InsuranceProvider | None = None
    insurance_member_id: MemberId | None = None
    preferred_language: Language | None = None
    emergency_contact_name: ContactName | None = None
    emergency_contact_phone: ContactPhone | None = None

    @model_validator(mode="after")
    def check_changes(self) -> "PatientUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        for name in (*REQUIRED_FIELDS, "preferred_language"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class PatientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    patient_id: uuid.UUID
    first_name: str
    last_name: str
    # A plain date here: stored records are trusted and must never fail to serialise.
    date_of_birth: Annotated[date, _AS_US_DATE]
    sex: str
    phone_number: str
    email: str | None
    address_line_1: str
    address_line_2: str | None
    city: str
    state: str
    zip_code: str
    insurance_provider: str | None
    insurance_member_id: str | None
    preferred_language: str
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    created_at: datetime
    updated_at: datetime


class AppointmentOut(BaseModel):
    appointment_id: uuid.UUID
    starts_at: datetime
    starts_at_local: str = Field(description="Clinic-local time, in words")


class CallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    call_id: str
    caller_number: str | None
    status: str
    patient_id: uuid.UUID | None
    updating_patient_id: uuid.UUID | None
    draft: dict[str, Any]
    ended_reason: str | None
    summary: str | None
    transcript: str | None
    recording_url: str | None
    started_at: datetime
    ended_at: datetime | None


class ErrorBody(BaseModel):
    code: str
    message: str
    fields: dict[str, str] | None = Field(None, description="Per-field validation messages")


class Envelope[T](BaseModel):
    """Every response, success or failure, has exactly these two keys."""

    data: T | None = None
    error: ErrorBody | None = None
