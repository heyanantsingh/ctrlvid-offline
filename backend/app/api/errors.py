import logging

from fastapi import Request, status
from fastapi.responses import JSONResponse

from app.services.ai_client import AIError
from app.services.youtube_api import YouTubeAPIError


logger = logging.getLogger(__name__)


async def handle_youtube_error(
    request: Request, error: YouTubeAPIError
) -> JSONResponse:
    """Turn a YouTube failure into a message the user can act on."""
    logger.warning("YouTube API error (%s): %s", error.reason, error)

    temporary = (
        error.quota_exhausted
        or error.retryable
        or error.reason in {"missing_api_key", "searchQuotaExceeded"}
    )
    return JSONResponse(
        {"detail": error.user_message},
        status_code=(
            status.HTTP_503_SERVICE_UNAVAILABLE
            if temporary
            else status.HTTP_502_BAD_GATEWAY
        ),
    )


async def handle_ai_error(request: Request, error: AIError) -> JSONResponse:
    """Turn an AI service's failure into a message the user can act on."""
    logger.warning("AI service error (%s): %s", error.reason, error)

    return JSONResponse(
        {"detail": error.user_message},
        # Never 401: that would mean the user has to log in again.
        status_code=(
            status.HTTP_502_BAD_GATEWAY
            if error.reason in {"rejected", "bad_api_key"}
            else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
    )
