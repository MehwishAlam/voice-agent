"""Create or update the Vapi assistant and its phone number. Safe to run repeatedly.

    python -m scripts.provision_vapi

Reads VAPI_API_KEY (private key), VAPI_WEBHOOK_SECRET and PUBLIC_BASE_URL from .env.
"""

import sys
import time

import httpx
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import get_settings
from app.voice.assistant import ASSISTANT_NAME, build_assistant

PHONE_NAME = "Patient Intake Line"


class ProvisionSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    vapi_api_key: str = ""
    public_base_url: str = ""
    vapi_area_code: str = "415"
    # Set to attach an imported number (for example Twilio) instead of a free Vapi one.
    vapi_phone_number_id: str = ""
    vapi_llm_provider: str = "openai"
    vapi_llm_model: str = "gpt-4.1"


def main() -> None:
    config, app_settings = ProvisionSettings(), get_settings()
    missing = [
        name
        for name, value in {
            "VAPI_API_KEY": config.vapi_api_key,
            "PUBLIC_BASE_URL": config.public_base_url,
            "VAPI_WEBHOOK_SECRET": app_settings.vapi_webhook_secret,
        }.items()
        if not value
    ]
    if missing:
        sys.exit(f"Set {', '.join(missing)} in .env first.")

    assistant = build_assistant(
        server_url=config.public_base_url,
        webhook_secret=app_settings.vapi_webhook_secret,
        clinic_name=app_settings.clinic_name,
        timezone=app_settings.clinic_timezone,
        llm_provider=config.vapi_llm_provider,
        llm_model=config.vapi_llm_model,
    )
    with httpx.Client(
        base_url="https://api.vapi.ai",
        headers={"Authorization": f"Bearer {config.vapi_api_key}"},
        timeout=30,
    ) as vapi:
        assistant_id = upsert_assistant(vapi, assistant)
        number = attach_phone_number(vapi, assistant_id, config)

    print(f"\nAssistant ID: {assistant_id}\nPhone number: {number}")
    print("Set VAPI_ASSISTANT_ID and CLINIC_PHONE_NUMBER to these values on the server.")


def upsert_assistant(vapi: httpx.Client, assistant: dict) -> str:
    existing = _find(call(vapi, "GET", "/assistant"), ASSISTANT_NAME)
    if existing:
        print("Updating the assistant")
        return call(vapi, "PATCH", f"/assistant/{existing['id']}", assistant)["id"]
    print("Creating the assistant")
    return call(vapi, "POST", "/assistant", assistant)["id"]


def attach_phone_number(vapi: httpx.Client, assistant_id: str, config: ProvisionSettings) -> str:
    phone_id = config.vapi_phone_number_id
    if not phone_id:
        existing = _find(call(vapi, "GET", "/phone-number"), PHONE_NAME)
        phone_id = existing["id"] if existing else None
    if phone_id:
        print("Attaching the assistant to the existing phone number")
        phone = call(vapi, "PATCH", f"/phone-number/{phone_id}", {"assistantId": assistant_id})
    else:
        print("Requesting a free U.S. phone number")
        phone = call(
            vapi,
            "POST",
            "/phone-number",
            {
                "provider": "vapi",
                "name": PHONE_NAME,
                "assistantId": assistant_id,
                "numberDesiredAreaCode": config.vapi_area_code,
            },
        )
    # New numbers can take a moment to be assigned.
    for _ in range(10):
        if phone.get("number"):
            return phone["number"]
        time.sleep(3)
        phone = call(vapi, "GET", f"/phone-number/{phone['id']}")
    return "still being assigned; check the Vapi dashboard"


def call(vapi: httpx.Client, method: str, path: str, body: dict | None = None):
    response = vapi.request(method, path, json=body)
    if response.is_error:
        sys.exit(f"Vapi rejected {method} {path} ({response.status_code}): {response.text}")
    return response.json()


def _find(items: list[dict], name: str) -> dict | None:
    return next((item for item in items if item.get("name") == name), None)


if __name__ == "__main__":
    main()
