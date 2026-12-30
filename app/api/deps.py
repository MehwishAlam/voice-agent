"""Dependencies shared by the REST routers."""

import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session

SessionDep = Annotated[Session, Depends(get_session)]


def require_api_key(
    key: Annotated[str | None, Security(APIKeyHeader(name="X-API-Key", auto_error=False))],
) -> None:
    """Enforced only when API_KEY is configured."""
    expected = get_settings().api_key
    if expected and not hmac.compare_digest((key or "").encode(), expected.encode()):
        raise HTTPException(401, "Missing or invalid X-API-Key header")
