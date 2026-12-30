"""Vapi webhook: translates telephony events into tool calls and call records.

This is the only server module that knows Vapi's message format.
"""

import hmac
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.services.calls import finish_call, get_or_create_call
from app.voice.tools import run_tool

logger = logging.getLogger("voice.webhook")


def require_vapi_secret(x_vapi_secret: Annotated[str, Header()] = "") -> None:
    expected = get_settings().vapi_webhook_secret
    if not expected:
        logger.error("VAPI_WEBHOOK_SECRET is not set; refusing webhook")
    if not expected or not hmac.compare_digest(x_vapi_secret.encode(), expected.encode()):
        raise HTTPException(401, "Invalid webhook secret")


router = APIRouter(prefix="/webhooks", tags=["voice"], dependencies=[Depends(require_vapi_secret)])


@router.post("/vapi", include_in_schema=False)
def vapi_webhook(
    body: Annotated[dict[str, Any], Body()], session: Annotated[Session, Depends(get_session)]
) -> dict[str, Any]:
    message = body.get("message") or {}
    call_id, caller_number = _identify(message)

    if message.get("type") == "tool-calls":
        results = []
        for tool_call in message.get("toolCallList") or []:
            name, args = _parse_tool_call(tool_call)
            result = run_tool(session, call_id, caller_number, name, args)
            # Vapi requires each result to be a single-line string.
            results.append({"toolCallId": tool_call.get("id"), "result": json.dumps(result)})
        return {"results": results}

    if message.get("type") == "end-of-call-report":
        # Log first, so the conversation is kept even if the database is unavailable.
        logger.info(
            "call ended call_id=%s reason=%s transcript=%s",
            call_id,
            message.get("endedReason"),
            json.dumps((message.get("artifact") or {}).get("transcript")),
        )
        call = finish_call(session, get_or_create_call(session, call_id, caller_number), message)
        session.commit()
        if call.draft:
            logger.warning("unsaved answers call_id=%s draft=%s", call_id, json.dumps(call.draft))

    return {}


def _identify(message: dict[str, Any]) -> tuple[str, str | None]:
    """Phone and web calls carry call.id. Text chats carry a session that spans turns."""
    call, chat = message.get("call") or {}, message.get("chat") or {}
    call_id = call.get("id") or chat.get("sessionId") or chat.get("id")
    if not call_id:
        raise HTTPException(422, "Webhook has no call id")
    customer = message.get("customer") or call.get("customer") or {}
    return call_id, customer.get("number")


def _parse_tool_call(tool_call: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    function = tool_call.get("function") or tool_call
    args = function.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {}
    return function.get("name", ""), args if isinstance(args, dict) else {}
