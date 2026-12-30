"""Read-only call history, including calls that dropped before anything was saved."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import SessionDep, require_api_key
from app.schemas import CallOut, Envelope
from app.services import calls

router = APIRouter(prefix="/calls", tags=["calls"], dependencies=[Depends(require_api_key)])


@router.get("")
def list_calls(
    session: SessionDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> Envelope[list[CallOut]]:
    found = calls.list_calls(session, limit=limit)
    return Envelope(data=[CallOut.model_validate(c) for c in found])
