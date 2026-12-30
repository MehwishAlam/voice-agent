"""Talk to the deployed agent by text: same prompt, model, tools and database as a phone call.

    python -m scripts.chat

Useful for testing conversations quickly, or when you cannot dial a U.S. number.
"""

import sys

import httpx

from app.config import get_settings
from scripts.provision_vapi import ProvisionSettings, call


def main() -> None:
    api_key, assistant_id = ProvisionSettings().vapi_api_key, get_settings().vapi_assistant_id
    if not api_key or not assistant_id:
        sys.exit("Set VAPI_API_KEY and VAPI_ASSISTANT_ID in .env first.")
    with httpx.Client(
        base_url="https://api.vapi.ai",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=60,
    ) as vapi:
        session_id = call(vapi, "POST", "/session", {"assistantId": assistant_id})["id"]
        print("Connected. Say hello, or press Ctrl+C to leave.")
        while True:
            try:
                text = input("\nYou:   ").strip()
            except (KeyboardInterrupt, EOFError):
                return
            if text:
                reply = call(vapi, "POST", "/chat", {"sessionId": session_id, "input": text})
                for message in reply.get("output") or []:
                    if message.get("role") == "assistant" and message.get("content"):
                        print(f"Clara: {message['content']}")


if __name__ == "__main__":
    main()
