"""Drives the webhook exactly as Vapi does, covering the situations in the brief."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy.exc import OperationalError

from app.services import patients
from app.voice.assistant import build_assistant, build_tools
from app.voice.tools import TOOLS
from tests.conftest import PATIENT


def stored(client) -> list[dict]:
    return client.get("/patients").json()["data"]


def test_out_of_order_answers_then_save(client, new_call):
    call = new_call()
    first = call.tool("save_answers", zip_code="94110", first_name="Jane", last_name="Doe")
    assert first["ok"] and "date_of_birth" in first["still_needed"]
    assert "zip_code" not in first["still_needed"]

    done = call.tool("save_answers", **PATIENT)
    assert done["still_needed"] == []
    assert done["collected"]["phone_number"] == "4155550132"
    assert stored(client) == []  # Nothing is written before the caller confirms.

    assert call.tool("save_patient", caller_confirmed=True) == {
        "ok": True,
        "outcome": "registered",
        "first_name": "Jane",
    }
    assert stored(client)[0]["last_name"] == "Doe"


def test_parallel_tool_calls_do_not_lose_answers(new_call):
    call = new_call()
    with ThreadPoolExecutor(len(PATIENT)) as pool:
        list(pool.map(lambda item: call.tool("save_answers", **dict([item])), PATIENT.items()))
    assert call.tool("save_answers")["still_needed"] == []


def test_spelling_correction(client, new_call):
    call = new_call()
    call.tool("save_answers", **{**PATIENT, "last_name": "Davies"})
    assert call.tool("save_answers", last_name="Davis")["collected"]["last_name"] == "Davis"
    call.tool("save_patient", caller_confirmed=True)
    assert stored(client)[0]["last_name"] == "Davis"


@pytest.mark.parametrize(
    ("field", "bad", "hint"),
    [
        ("phone_number", "555", "10 digits"),
        ("date_of_birth", "01/01/2999", "future"),
        ("date_of_birth", "02/30/1990", "real calendar date"),
        ("state", "Ontario", "U.S. state"),
    ],
)
def test_invalid_answer_reprompts_only_that_field(new_call, field, bad, hint):
    result = new_call().tool("save_answers", **{**PATIENT, field: bad})
    assert not result["ok"]
    assert list(result["problems"]) == [field] and hint in result["problems"][field]
    assert result["still_needed"] == [field]


def test_cannot_save_unconfirmed_or_incomplete(client, new_call):
    call = new_call()
    call.tool("save_answers", first_name="Jane")
    assert "last_name" in call.tool("save_patient", caller_confirmed=True)["still_needed"]
    call.tool("save_answers", **PATIENT)
    assert not call.tool("save_patient", caller_confirmed=False)["ok"]
    assert not call.tool("save_patient")["ok"]
    assert stored(client) == []


def test_optional_field_can_be_taken_back(new_call):
    call = new_call()
    call.tool("save_answers", email="jane@example.com")
    result = call.tool("save_answers", remove_fields=["email", "first_name"])
    assert "email" not in result["collected"]


def test_start_over(new_call):
    call = new_call()
    call.tool("save_answers", **PATIENT)
    result = call.tool("start_over")
    assert result["collected"] == {} and len(result["still_needed"]) == 9


def test_retried_save_does_not_duplicate(client, new_call):
    call = new_call()
    call.register()
    assert call.tool("save_patient", caller_confirmed=True)["outcome"] == "already_saved"
    assert new_call().register(city="Oakland")["outcome"] == "updated"  # Same person again.
    assert [p["city"] for p in stored(client)] == ["Oakland"]


def test_second_call_keeps_the_first_patient(client, new_call):
    new_call().register()
    new_call().register(first_name="Sam", phone_number="2125550100")
    assert {p["first_name"] for p in stored(client)} == {"Jane", "Sam"}


def test_returning_caller_updates_after_verification(client, new_call):
    new_call().register(email="jane@example.com")
    call = new_call()
    result = call.tool("save_answers", phone_number="4155550132", city="Oakland")
    assert result["existing_records"] == ["Jane Doe"]

    assert not call.tool("start_update", date_of_birth="01/01/1990")["ok"]
    verified = call.tool("start_update", date_of_birth="04/12/1985")
    assert verified["pending_changes"] == {"city": "Oakland"}
    assert "742 Maple" not in json.dumps(verified)  # Stored details are never disclosed.

    call.tool("save_answers", address_line_1="1 Lake Street", remove_fields=["email"])
    assert call.tool("save_patient", caller_confirmed=True)["outcome"] == "updated"
    [patient] = stored(client)
    assert (patient["city"], patient["address_line_1"]) == ("Oakland", "1 Lake Street")
    assert patient["email"] is None and patient["zip_code"] == "94110"


def test_verification_attempts_are_limited(new_call):
    new_call().register()
    call = new_call()
    call.tool("save_answers", phone_number="4155550132")
    for _ in range(3):
        assert not call.tool("start_update", date_of_birth="01/01/1990")["ok"]
    assert "Too many" in call.tool("start_update", date_of_birth="04/12/1985")["message"]


def test_twins_sharing_a_phone_are_told_apart(client, new_call):
    new_call().register()
    new_call().register(first_name="June")
    call = new_call()
    call.tool("save_answers", phone_number="4155550132")
    assert "first name" in call.tool("start_update", date_of_birth="04/12/1985")["message"]
    result = call.tool("start_update", date_of_birth="04/12/1985", first_name="june")
    assert result["verified"] == "June"


def test_two_family_members_in_one_call(client, new_call):
    call = new_call()
    call.register()
    assert call.register(first_name="Tim", date_of_birth="06/01/2015")["outcome"] == "registered"
    assert len(stored(client)) == 2


def test_failed_write_is_reported_and_can_be_retried(client, new_call, monkeypatch):
    call = new_call()
    call.tool("save_answers", **PATIENT)
    with monkeypatch.context() as patch:

        def fail(*_args, **_kwargs):
            raise OperationalError("INSERT", {}, Exception("connection lost"))

        patch.setattr(patients, "create_patient", fail)
        result = call.tool("save_patient", caller_confirmed=True)
        assert result["system_error"] and "NOT saved" in result["message"]
    assert stored(client) == []
    assert call.tool("save_patient", caller_confirmed=True)["outcome"] == "registered"


def test_dropped_call_keeps_the_partial_answers(client, new_call):
    call = new_call()
    call.tool("save_answers", first_name="Jane", phone_number="4155550132")
    assert call.hang_up().status_code == 200
    [record] = client.get("/calls").json()["data"]
    assert record["status"] == "incomplete"
    assert record["draft"] == {"first_name": "Jane", "phone_number": "4155550132"}
    assert record["caller_number"] == "+14155550132"


def test_transcript_is_linked_to_the_patient(client, new_call):
    call = new_call()
    call.register()
    call.hang_up("AI: You're all set, Jane.")
    patient_id = stored(client)[0]["patient_id"]
    [record] = client.get(f"/patients/{patient_id}/calls").json()["data"]
    assert record["status"] == "registered"
    assert record["transcript"] == "AI: You're all set, Jane."
    assert record["summary"] == "Caller registered."


def test_appointments_cannot_be_double_booked(client, new_call):
    call = new_call()
    assert not call.tool("book_appointment", slot_id="x")["ok"]  # Not registered yet.
    call.register()
    slot = next(iter(call.tool("list_appointment_slots")["slots"]))
    booked = call.tool("book_appointment", slot_id=slot)
    assert booked["ok"]
    patient_id = stored(client)[0]["patient_id"]
    [appointment] = client.get(f"/patients/{patient_id}/appointments").json()["data"]
    assert appointment["starts_at_local"] == booked["booked"]
    other = new_call()
    other.register(first_name="Sam", phone_number="2125550100")
    assert slot not in other.tool("list_appointment_slots")["slots"]
    assert not other.tool("book_appointment", slot_id=slot)["ok"]


def test_webhook_requires_the_secret(client):
    body = {"message": {"type": "tool-calls", "call": {"id": "x"}, "toolCallList": []}}
    for headers in ({}, {"X-Vapi-Secret": "wrong"}):
        assert client.post("/webhooks/vapi", json=body, headers=headers).status_code == 401


def test_odd_payloads_do_not_break_the_call(new_call):
    call = new_call()
    assert not call.tool("no_such_tool")["ok"]
    text_args = {"id": "1", "function": {"name": "save_answers", "arguments": '{"city": "Reno"}'}}
    broken_args = {"id": "2", "function": {"name": "save_answers", "arguments": "{oops"}}
    response = call.send({"type": "tool-calls", "toolCallList": [text_args, broken_args]})
    results = [json.loads(r["result"]) for r in response.json()["results"]]
    assert [r["collected"] for r in results] == [{"city": "Reno"}] * 2
    assert call.send({"type": "status-update", "status": "in-progress"}).status_code == 200


def test_assistant_offers_exactly_the_tools_the_server_implements():
    assistant = build_assistant(
        server_url="https://example.com/",
        webhook_secret="s",
        clinic_name="Test Clinic",
        timezone="America/New_York",
        llm_provider="openai",
        llm_model="gpt-4.1",
    )
    functions = [t["function"]["name"] for t in assistant["model"]["tools"] if "function" in t]
    assert set(functions) == set(TOOLS)
    assert assistant["server"]["url"] == "https://example.com/webhooks/vapi"
    prompt = assistant["model"]["messages"][0]["content"]
    assert "$" not in prompt and all(name in prompt for name in TOOLS)


def test_every_tool_overrides_the_default_filler_phrase():
    for tool in build_tools({"url": "https://example.test"}):
        assert tool["messages"][0]["type"] == "request-start"


def test_caller_number_is_offered_only_when_there_is_one(client):
    def ask(call: dict, **answers) -> dict:
        tool_call = {"id": "t1", "function": {"name": "save_answers", "arguments": answers}}
        body = {"message": {"type": "tool-calls", "call": call, "toolCallList": [tool_call]}}
        reply = client.post("/webhooks/vapi", json=body, headers={"X-Vapi-Secret": "test-secret"})
        return json.loads(reply.json()["results"][0]["result"])

    phone_call = {"id": "by-phone", "customer": {"number": "+14155550132"}}
    assert ask(phone_call, first_name="Jane")["calling_from"] == "+14155550132"
    assert "calling_from" not in ask(phone_call, phone_number="4155550132")
    assert "calling_from" not in ask({"id": "from-browser"}, first_name="Jane")


def test_erasing_a_call_needs_the_secret_and_leaves_others_alone(client, new_call):
    first, second = new_call(), new_call()
    first.hang_up()
    second.hang_up()
    assert client.delete(f"/calls/{first.id}").status_code == 401

    secret = {"X-Vapi-Secret": "test-secret"}
    assert client.delete(f"/calls/{first.id}", headers=secret).status_code == 200
    assert [c["call_id"] for c in client.get("/calls").json()["data"]] == [second.id]
    assert client.delete(f"/calls/{first.id}", headers=secret).status_code == 404
