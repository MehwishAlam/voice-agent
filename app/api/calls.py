"""Call history, including calls that dropped before anything was saved."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import SessionDep, require_api_key
from app.models import Call
from app.schemas import CallOut, Envelope
from app.services import calls
from app.voice.webhook import require_vapi_secret

router = APIRouter(prefix="/calls", tags=["calls"], dependencies=[Depends(require_api_key)])


@router.get("")
def list_calls(
    session: SessionDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> Envelope[list[CallOut]]:
    found = calls.list_calls(session, limit=limit)
    return Envelope(data=[CallOut.model_validate(c) for c in found])


@router.delete("/{call_id}", dependencies=[Depends(require_vapi_secret)])
def erase_call(call_id: str, session: SessionDep) -> Envelope[dict[str, str]]:
    """Permanently erase a call and its transcript, for privacy requests.

    This cannot be undone, so it always needs X-Vapi-Secret, even when the API itself is open.
    """
    call = session.get(Call, call_id)
    if call is None:
        raise HTTPException(404, "Call not found")
    session.delete(call)
    session.commit()
    return Envelope(data={"call_id": call_id})
