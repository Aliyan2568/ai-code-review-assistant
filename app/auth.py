"""Optional API key protection via the X-API-Key header."""

import secrets

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

from app.config import get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Required when API_KEY is set")


def require_api_key(provided: str | None = Security(api_key_header)) -> None:
    """Reject the request with 401 unless it carries the configured API key; no-op when API_KEY is unset."""
    expect = get_settings().api_key
    if not expect:
        return
    if not provided or not secrets.compare_digest(provided.encode(), expect.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key",
            headers={"WWW-Authenticate": "APIKey"},
        )
