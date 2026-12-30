import os
import tempfile
from pathlib import Path

# Must be set before the app is imported, so tests never touch a real database.
_DB_FILE = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_DB_FILE}")
os.environ["VAPI_WEBHOOK_SECRET"] = "test-secret"
os.environ["API_KEY"] = ""
os.environ["VERCEL"] = ""

import json  # noqa: E402
from itertools import count  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

PATIENT = {
    "first_name": "Jane",
    "last_name": "Doe",
    "date_of_birth": "04/12/1985",
    "sex": "Female",
    "phone_number": "415-555-0132",
    "address_line_1": "742 Maple Avenue",
    "city": "San Francisco",
    "state": "CA",
    "zip_code": "94110",
}


@pytest.fixture
def client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())


class PhoneCall:
    """Sends the same webhook messages Vapi sends during one call."""

    _ids = count(1)

    def __init__(self, client: TestClient):
        self.client, self.id = client, f"call-{next(self._ids)}"

    def send(self, message: dict):
        call = {"id": self.id, "customer": {"number": "+14155550132"}}
        return self.client.post(
            "/webhooks/vapi",
            json={"message": {"call": call, **message}},
            headers={"X-Vapi-Secret": "test-secret"},
        )

    def tool(self, name: str, **args) -> dict:
        call = {"id": "tc1", "type": "function", "function": {"name": name, "arguments": args}}
        response = self.send({"type": "tool-calls", "toolCallList": [call]})
        assert response.status_code == 200
        [result] = response.json()["results"]
        assert result["toolCallId"] == "tc1"
        assert "\n" not in result["result"]
        return json.loads(result["result"])

    def register(self, **overrides) -> dict:
        self.tool("save_answers", **{**PATIENT, **overrides})
        return self.tool("save_patient", caller_confirmed=True)

    def hang_up(self, transcript: str = "AI: Hi\nUser: Hello"):
        return self.send(
            {
                "type": "end-of-call-report",
                "endedReason": "customer-ended-call",
                "startedAt": "2026-12-29T15:00:00.000Z",
                "endedAt": "2026-12-29T15:04:00.000Z",
                "artifact": {"transcript": transcript},
                "analysis": {"summary": "Caller registered."},
            }
        )


@pytest.fixture
def new_call(client):
    return lambda: PhoneCall(client)
