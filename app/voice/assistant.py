"""The Vapi assistant definition: speech, turn-taking, model and tools.

Kept in code rather than in the Vapi dashboard so that it is reviewed and versioned with the
server it depends on. scripts/provision_vapi.py uploads it.
"""

from typing import Any

from app.validation import SEX_VALUES
from app.voice.prompt import first_message, system_prompt

ASSISTANT_NAME = "Patient Intake"

_TEXT = {"type": "string"}
_ANSWER_PROPERTIES = {
    "first_name": _TEXT,
    "last_name": _TEXT,
    "date_of_birth": {
        "type": "string",
        "description": "MM/DD/YYYY. Send exactly the date the caller said, even if it is wrong.",
    },
    "sex": {"type": "string", "enum": list(SEX_VALUES)},
    "phone_number": {
        "type": "string",
        "description": "Every digit the caller said, even if there are too few or too many.",
    },
    "email": {"type": "string", "description": "Written form, such as jane.doe@example.com"},
    "address_line_1": {"type": "string", "description": "House number and street"},
    "address_line_2": {"type": "string", "description": "Apartment, suite or unit"},
    "city": _TEXT,
    "state": {"type": "string", "description": "Two-letter U.S. state code"},
    "zip_code": {"type": "string", "description": "5 digits or ZIP+4"},
    "insurance_provider": _TEXT,
    "insurance_member_id": _TEXT,
    "preferred_language": {"type": "string", "description": "In English, such as Spanish"},
    "emergency_contact_name": _TEXT,
    "emergency_contact_phone": _TEXT,
    "remove_fields": {
        "type": "array",
        "items": _TEXT,
        "description": "Names of optional fields the caller no longer wants on their record",
    },
}


def _tool(
    server: dict[str, Any],
    name: str,
    description: str,
    properties: dict[str, Any] | None = None,
    required: list[str] | None = None,
    messages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "type": "function",
        "server": server,
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
        # An empty start message turns off Vapi's default "Hold on a sec", which it would say
        # after every answer. The delay message still covers a request that really is slow.
        "messages": [
            {"type": "request-start", "content": ""},
            *(messages or [_say("request-response-delayed", "One moment.", "Un momento.", 2500)]),
        ],
    }


def _say(kind: str, english: str, spanish: str, after_ms: int | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {
        "type": kind,
        "contents": [
            {"type": "text", "text": english, "language": "en"},
            {"type": "text", "text": spanish, "language": "es"},
        ],
    }
    if after_ms is not None:
        message["timingMilliseconds"] = after_ms
    return message


def build_tools(server: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        _tool(
            server,
            "save_answers",
            "Check and remember details the caller just gave or corrected. Call it after every "
            "answer, before you speak. Returns problems to fix, everything collected, and what is "
            "still needed.",
            _ANSWER_PROPERTIES,
        ),
        _tool(
            server,
            "start_update",
            "Verify a returning caller by date of birth so their existing record can be updated. "
            "Only call it after they agree to update.",
            {
                "date_of_birth": _ANSWER_PROPERTIES["date_of_birth"],
                "first_name": {"type": "string", "description": "First name on the record"},
            },
            ["date_of_birth"],
        ),
        _tool(
            server,
            "save_patient",
            "Permanently save the registration or the update. Only call it after reading the "
            "details back and hearing a clear yes.",
            {"caller_confirmed": {"type": "boolean"}},
            ["caller_confirmed"],
            messages=[
                _say(
                    "request-response-delayed",
                    "I'm just saving that for you.",
                    "Lo estoy guardando.",
                    2000,
                ),
                # Spoken by Vapi itself if our server cannot be reached at all.
                _say(
                    "request-failed",
                    "I'm sorry, our system isn't responding, so I wasn't able to save that.",
                    "Lo siento, nuestro sistema no responde y no pude guardar sus datos.",
                ),
            ],
        ),
        _tool(
            server,
            "start_over",
            "Forget all unsaved answers. Call it when the caller confirms they want to start over.",
        ),
        _tool(server, "list_appointment_slots", "List open first-appointment times."),
        _tool(
            server,
            "book_appointment",
            "Book a first appointment for the patient who was just saved.",
            {"slot_id": {"type": "string", "description": "A key from list_appointment_slots"}},
            ["slot_id"],
        ),
        # Blocking, so that the line does not close halfway through the goodbye.
        {
            "type": "endCall",
            "messages": [
                {
                    **_say(
                        "request-start",
                        "Thanks for calling. Take care, and goodbye!",
                        "Gracias por llamar. ¡Cuídese, y hasta luego!",
                    ),
                    "blocking": True,
                }
            ],
        },
    ]


def build_assistant(
    *,
    server_url: str,
    webhook_secret: str,
    clinic_name: str,
    timezone: str,
    llm_provider: str,
    llm_model: str,
) -> dict[str, Any]:
    server = {
        "url": f"{server_url.rstrip('/')}/webhooks/vapi",
        "headers": {"X-Vapi-Secret": webhook_secret},
        "timeoutSeconds": 15,
    }
    return {
        "name": ASSISTANT_NAME,
        "firstMessage": first_message(clinic_name),
        "firstMessageInterruptionsEnabled": True,
        "model": {
            "provider": llm_provider,
            "model": llm_model,
            "temperature": 0.2,
            "messages": [{"role": "system", "content": system_prompt(clinic_name, timezone)}],
            "tools": build_tools(server),
        },
        # Hears English and Spanish in the same call, so no language menu. Nova-3 "multi" cannot be
        # limited to two languages, and it transcribed accented English as Hindi.
        "transcriber": {
            "provider": "deepgram",
            "model": "flux-general-multi",
            "languages": ["en", "es"],
        },
        "voice": {"provider": "vapi", "voiceId": "Clara", "version": 2, "language": "auto"},
        "startSpeakingPlan": {
            "waitSeconds": 0.4,
            "smartEndpointingPlan": {"provider": "vapi"},
            # People pause between groups of digits and while spelling. Without extra patience
            # after these questions, the agent talks over them.
            "customEndpointingRules": [
                {
                    "type": "assistant",
                    "regex": "number|digits|zip|spell|email|address|member|"
                    "número|dígitos|postal|deletre|correo|dirección",
                    "regexOptions": [{"type": "ignore-case", "enabled": True}],
                    "timeoutSeconds": 1.8,
                }
            ],
        },
        # Two words to interrupt, so "mm-hmm" during the read-back does not cut it off.
        "stopSpeakingPlan": {"numWords": 2, "voiceSeconds": 0.2, "backoffSeconds": 1},
        "backgroundSound": "off",
        "backgroundSpeechDenoisingPlan": {"smartDenoisingPlan": {"enabled": True}},
        "hooks": [
            {
                "on": "customer.speech.timeout",
                "options": {
                    "timeoutSeconds": 10,
                    "triggerMaxCount": 2,
                    "triggerResetMode": "onUserSpeech",
                },
                "do": [
                    {
                        "type": "say",
                        "prompt": "The caller has gone quiet. In the language they have been "
                        "speaking, check gently whether they are still there and repeat your last "
                        "question in one short sentence.",
                    }
                ],
            },
            {
                "on": "customer.speech.timeout",
                "options": {"timeoutSeconds": 30, "triggerMaxCount": 1},
                "do": [{"type": "tool", "tool": {"type": "endCall"}}],
            },
        ],
        "maxDurationSeconds": 1200,
        "server": server,
        "serverMessages": ["tool-calls", "end-of-call-report"],
        # Transcripts are stored; audio is not, to hold less sensitive data.
        "artifactPlan": {"recordingEnabled": False},
        "analysisPlan": {"summaryPlan": {"enabled": True}},
    }
