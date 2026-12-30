import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.models import Patient
from app.services import patients
from tests.conftest import PATIENT


def create(client, **overrides) -> dict:
    response = client.post("/patients", json={**PATIENT, **overrides})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_create_then_get(client):
    created = create(client)
    assert uuid.UUID(created["patient_id"])
    assert created["phone_number"] == "4155550132"
    assert created["date_of_birth"] == "04/12/1985"
    assert created["preferred_language"] == "English"
    assert datetime.fromisoformat(created["created_at"]).utcoffset() == timedelta(0)

    response = client.get(f"/patients/{created['patient_id']}")
    assert response.status_code == 200
    assert response.json() == {"data": created, "error": None}


def test_data_survives_a_dropped_connection_pool(client):
    created = create(client)
    engine.dispose()  # Everything in memory is gone, as after a restart.
    assert client.get(f"/patients/{created['patient_id']}").status_code == 200


def tomorrow() -> str:
    return (datetime.now(UTC) + timedelta(days=1)).strftime("%m/%d/%Y")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("first_name", ""),
        ("first_name", "J4ne"),
        ("last_name", "D" * 51),
        ("date_of_birth", "02/30/1990"),
        ("date_of_birth", tomorrow()),
        ("date_of_birth", "01/01/1850"),
        ("date_of_birth", 19850412),
        ("sex", "Unknown"),
        ("phone_number", "555"),
        ("phone_number", "015-555-0132"),
        ("phone_number", "415-555-0132 ext"),
        ("email", "not-an-email"),
        ("address_line_1", "   "),
        ("city", "x" * 101),
        ("state", "ZZ"),
        ("zip_code", "9411"),
        ("insurance_member_id", "AB_12"),
        ("emergency_contact_phone", "123"),
    ],
)
def test_invalid_values_are_rejected_by_field(client, field, value):
    response = client.post("/patients", json={**PATIENT, field: value})
    assert response.status_code == 422
    body = response.json()
    assert body["data"] is None
    assert list(body["error"]["fields"]) == [field]


@pytest.mark.parametrize(
    ("field", "value", "stored"),
    [
        ("last_name", "O\u2019Brien-Smith", "O'Brien-Smith"),
        ("last_name", "De La Cruz", "De La Cruz"),
        ("first_name", "José", "José"),
        ("date_of_birth", "1985-04-12", "04/12/1985"),
        ("sex", "decline to answer", "Decline to Answer"),
        ("phone_number", "+1 (415) 555-0132", "4155550132"),
        ("state", "new york", "NY"),
        ("zip_code", "941102215", "94110-2215"),
        ("email", "Jane.Doe@Example.com", "jane.doe@example.com"),
        ("insurance_member_id", "xeh 123-456", "XEH123456"),
        ("city", "  San\t Jose ", "San Jose"),
    ],
)
def test_values_are_normalised(client, field, value, stored):
    assert create(client, **{field: value})[field] == stored


def test_missing_and_unknown_fields(client):
    response = client.post("/patients", json={"first_name": "Jane", "is_admin": True})
    fields = response.json()["error"]["fields"]
    assert response.status_code == 422
    assert "last_name" in fields and "is_admin" in fields


def test_malformed_json_is_400(client):
    response = client.post(
        "/patients", content="{oops", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


def test_filters(client):
    jane = create(client)
    create(client, first_name="Sam", last_name="Lee", phone_number="2125550100")
    for query in ("last_name=doe", "phone_number=(415) 555-0132"):
        assert [p["patient_id"] for p in client.get(f"/patients?{query}").json()["data"]] == [
            jane["patient_id"]
        ]
    assert len(client.get("/patients?date_of_birth=04/12/1985").json()["data"]) == 2
    assert client.get("/patients?date_of_birth=04/12/1985&last_name=Nobody").json()["data"] == []
    assert client.get("/patients?date_of_birth=nonsense").status_code == 422

    page = client.get("/patients?limit=1")
    assert len(page.json()["data"]) == 1
    assert page.headers["X-Total-Count"] == "2"


def test_partial_update(client):
    created = create(client, email="jane@example.com")
    url = f"/patients/{created['patient_id']}"
    updated = client.put(url, json={"last_name": "Davis", "email": None}).json()["data"]
    assert (updated["last_name"], updated["email"]) == ("Davis", None)
    assert updated["first_name"] == "Jane"
    assert updated["updated_at"] > created["updated_at"]
    assert updated["created_at"] == created["created_at"]

    for bad in ({}, {"last_name": None}, {"zip_code": "1"}, {"patient_id": str(uuid.uuid4())}):
        assert client.put(url, json=bad).status_code == 422


def test_soft_delete(client):
    created = create(client)
    url = f"/patients/{created['patient_id']}"
    assert client.delete(url).status_code == 200
    assert client.get(url).status_code == 404
    assert client.put(url, json={"city": "Oakland"}).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get("/patients").json()["data"] == []
    with SessionLocal() as session:  # The row is still there.
        assert session.get(Patient, uuid.UUID(created["patient_id"])).deleted_at is not None


def test_unknown_ids_and_routes_use_the_envelope(client):
    for path, status in (
        (f"/patients/{uuid.uuid4()}", 404),
        ("/patients/not-a-uuid", 422),
        ("/nowhere", 404),
    ):
        response = client.get(path)
        assert response.status_code == status
        assert response.json()["data"] is None and response.json()["error"]["message"]


def test_unexpected_failure_is_a_clean_500(client, monkeypatch):
    def fail(*_args, **_kwargs):
        raise OperationalError("INSERT secret", {}, Exception("disk full"))

    monkeypatch.setattr(patients, "create_patient", fail)
    response = client.post("/patients", json=PATIENT)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret" not in response.text


@pytest.mark.parametrize(
    "bad", [{"sex": "X"}, {"state": "ZZ"}, {"phone_number": "123"}, {"city": None}]
)
def test_database_constraints_hold_without_the_app_layer(client, bad):
    row = {**PATIENT, "phone_number": "4155550132", "date_of_birth": datetime(1985, 4, 12).date()}
    with SessionLocal() as session, pytest.raises(IntegrityError):
        session.add(Patient(**{**row, **bad}))
        session.flush()


def test_dashboard_and_its_assets_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    for asset in ("dashboard.css", "dashboard.js", "browser-call.js", "vivid.js"):
        assert client.get(f"/static/{asset}").status_code == 200


def test_api_key_is_enforced_when_configured(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", "k3y")
    assert client.get("/patients").status_code == 401
    assert client.get("/calls", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/patients", headers={"X-API-Key": "k3y"}).status_code == 200


def test_settings_guard_against_losing_data_on_vercel(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./x.db")
    with pytest.raises(ValueError, match="Postgres"):
        Settings(_env_file=None)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host/db")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://u:p@host/db"
