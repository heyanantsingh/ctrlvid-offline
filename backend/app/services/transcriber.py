"""Has Google's Gemini write down what is said in a YouTube video.

Gemini opens public YouTube videos itself, given their address. Nothing is
downloaded from YouTube here.
"""

import logging
import re
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.core.config import settings
from app.services.ai_client import AIError
from app.services.transcripts import Line


logger = logging.getLogger(__name__)

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
# Five minutes of speech are about 2,000 tokens in English, and more in Hindi.
MAX_TOKENS = 16_000
# How far outside the part asked for a time may be, in seconds.
SLACK = 15
# How much a second of sound counts for, with both models.
TOKENS_PER_SECOND = 25
# A longer silence may be speech that was skipped.
MAX_GAP = 120

NO_SPEECH = "NO_SPEECH"
INSTRUCTIONS = f"""\
Transcribe everything said in this part of the video, word for word, in the \
language spoken. Start a new line about every 15 seconds, beginning with the \
time in the full video it is said at, in minutes and seconds, like [07:45] or \
[83:05]. Write only the transcript. Leave nothing out and don't summarize, \
but skip music and anything sung. If nobody speaks, reply with just \
{NO_SPEECH}.
"""
HindiLetters = Literal["english", "hindi"]
# Without this, it's chance which letters come out.
HINDI: dict[HindiLetters, str] = {
    "english": """\
If Hindi is spoken, write it in English letters, the way people type it in \
chats, like: Naya phone kharidne mein aajkal koi khaas excitement nahi hai. \
Never use Hindi (Devanagari) letters. Don't translate anything, and write \
every other language in its own letters.
""",
    "hindi": """\
If Hindi is spoken, write it in Hindi (Devanagari) letters, also the English \
words in it, like: नया फोन खरीदने में आजकल कोई खास एक्साइटमेंट नहीं है। Don't \
translate anything, and write every other language in its own letters.
""",
}

_LINE = re.compile(r"\s*\[(?:(\d{1,2}):)?(\d{1,4}):(\d{1,2})(?:\.\d+)?(?:\]|:\s)\s*(.*)")
_PER_DAY = re.compile(r"per[\s_-]?day|daily", re.IGNORECASE)
_RETRY_IN = re.compile(r"retry in ([\d.]+) ?s")

MESSAGES = {
    "missing_api_key": "Add a Gemini key on the Settings page first.",
    "bad_api_key": (
        "Google didn't accept the Gemini key. Add it again on the Settings "
        "page."
    ),
    "day_limit": "Google's free limit for today is used up.",
    "limit": "Google's limit is used up for now.",
    "unavailable": "Google is busy.",
    "doubtful": "Google left something out.",
    "not_public": (
        "Google can't open this video. It may be private, for members only "
        "or age-restricted."
    ),
    "rejected": "Google couldn't process this video.",
}


class TranscriberError(AIError):
    @property
    def user_message(self) -> str:
        return MESSAGES[self.reason]


@dataclass(frozen=True, slots=True)
class Part:
    # Empty if nobody speaks in it.
    lines: list[Line]
    # Where the video ends, if that's within this part.
    ends_at: int | None = None


class Transcriber:
    def __init__(
        self,
        api_key: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        # Two tries, one per model, have to fit in a job's lease.
        timeout: float = 120.0,
    ) -> None:
        self._api_key = api_key or settings.gemini_api_key

        if not self._api_key:
            raise TranscriberError("No key.", reason="missing_api_key")

        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> "Transcriber":
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def transcribe(
        self,
        youtube_video_id: str,
        start: int,
        end: int,
        *,
        accept_doubtful: bool = False,
        length_known: bool = True,
        hindi: HindiLetters = "english",
    ) -> Part:
        """Write down one part of a video.

        If it isn't known how long the video is, parts can be asked for until
        one says where it ends.
        """
        try:
            response = await self._ask(youtube_video_id, start, end, hindi)
        except TranscriberError as error:
            # There's nothing left to hear.
            if not length_known and start and error.reason == "rejected":
                return Part([], start)
            raise

        written = _written(response)
        ends_at = None if length_known else _end(response, written, start, end)
        lines, sure = read_lines(written, start, ends_at or end)

        if not sure and lines and not accept_doubtful:
            raise TranscriberError(
                f"Doubtful transcript of {youtube_video_id} from {start} "
                f"to {end}",
                reason="doubtful",
            )
        if lines is None:
            raise TranscriberError(
                f"Unreadable transcript: {response.text[:500]}",
                reason="unavailable",
            )
        return Part(lines, ends_at)

    async def _ask(
        self,
        youtube_video_id: str,
        start: int,
        end: int,
        hindi: HindiLetters,
    ) -> httpx.Response:
        """Ask the main model, or the backup if that has no room for us."""
        part = (youtube_video_id, start, end, hindi)
        response = await self._post(settings.gemini_model, *part)

        if response.is_success:
            return response

        error = _refusal(response)

        if settings.gemini_backup_model and error.reason in {
            "unavailable",
            "limit",
            "day_limit",
        }:
            logger.info("Using the backup model (%s)", error.reason)

            try:
                backup = await self._post(settings.gemini_backup_model, *part)
            except TranscriberError:
                raise error
            if backup.is_success:
                return backup

        raise error

    async def _post(
        self,
        model: str,
        youtube_video_id: str,
        start: int,
        end: int,
        hindi: HindiLetters,
    ) -> httpx.Response:
        try:
            return await self._http.post(
                URL,
                headers={"x-goog-api-key": self._api_key},
                json={
                    "model": model,
                    "input": [
                        {
                            "type": "video",
                            "uri": "https://www.youtube.com/watch?v="
                            + youtube_video_id,
                            "processing": {
                                "type": "static",
                                "start_offset": f"{start}s",
                                "end_offset": f"{end}s",
                                "content_layers": ["audio"],
                            },
                        },
                        {"type": "text", "text": INSTRUCTIONS + HINDI[hindi]},
                    ],
                    "generation_config": {"max_output_tokens": MAX_TOKENS},
                },
            )
        except httpx.HTTPError as error:
            raise TranscriberError(
                f"Could not reach Google: {type(error).__name__}",
                reason="unavailable",
            ) from error


def _written(response: httpx.Response) -> str:
    """The text of a finished reply, or nothing if it was cut short."""
    try:
        body: dict[str, Any] = response.json()

        if body["status"] != "completed":
            return ""
        return "".join(
            part["text"]
            for step in body["steps"]
            if step["type"] == "model_output"
            for part in step["content"]
            if part["type"] == "text"
        )
    except (ValueError, KeyError, TypeError):
        return ""


def _end(
    response: httpx.Response, written: str, start: int, end: int
) -> int | None:
    """Where the video ends, if less was heard than asked for."""
    try:
        counts = response.json()["usage"]["input_tokens_by_modality"]
        heard = sum(
            count["tokens"] for count in counts if count["modality"] != "text"
        )
    except (ValueError, KeyError, TypeError):
        return None

    seconds = heard / TOKENS_PER_SECOND

    if not 0 < seconds < end - start - 2:
        return None

    ends_at = start + max(1, round(seconds))
    lines, _ = read_lines(written, start, end)

    # Something said later shows that it goes on, whatever was counted.
    if lines and lines[-1][0] > ends_at + SLACK:
        return None
    return ends_at


def read_lines(
    written: str, start: int, end: int
) -> tuple[list[Line] | None, bool]:
    """Read a transcript of one part, or None if that's not what it is.

    Also tells whether it can be trusted. In trials with videos of several
    hours, about one in ten had times that ran off, or skipped minutes.
    """
    found: list[tuple[int, str]] = []

    for line in written.replace("\x00", " ").splitlines():
        match = _LINE.fullmatch(line)

        if match:
            hours, minutes, seconds, words = match.groups()
            time = (int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)
            found.append((time, words.strip()))
        elif found and line.strip():
            time, words = found[-1]
            found[-1] = (time, f"{words} {line.strip()}".strip())

    if not found:
        return ([], True) if NO_SPEECH in written else (None, False)

    times, sure = _fit([time for time, _ in found], start, end)
    lines: list[Line] = []

    for time, (_, words) in zip(times, found):
        words = words.replace(NO_SPEECH, "").strip()

        if words:
            lines.append((time, words))

    if lines:
        known = [start, *(time for time, _ in lines), end]
        gaps = (after - before for before, after in zip(known, known[1:]))
        sure = sure and max(gaps) <= MAX_GAP

    return lines, sure


def _fit(times: list[int], start: int, end: int) -> tuple[list[int], bool]:
    """Put times within a part, and tell whether they made sense."""
    # As they should be, without the hours, or counted from somewhere else.
    shifts = [*range(0, start + 1, 3600), start - times[0]]
    # One odd time among many is no reason for doubt.
    allowed = max(len(times) // 20, len(times) >= 3)

    for shift in shifts:
        shifted = [time + shift for time in times]
        fits = [start - SLACK <= t <= end + SLACK for t in shifted]

        if fits.count(False) <= allowed:
            latest = start
            placed = []

            for time, fit in zip(shifted, fits):
                if fit:
                    latest = max(latest, min(time, end))
                placed.append(latest)
            return placed, True

    # They ran off, so spread them out over the part instead.
    first, last = min(times), max(times)
    scale = (end - start) / (last - first)
    placed = []
    latest = start

    for time in times:
        latest = max(latest, start + round((time - first) * scale))
        placed.append(latest)
    return placed, False


def _refusal(response: httpx.Response) -> TranscriberError:
    status = response.status_code
    text = response.text
    message = f"HTTP {status}: {text[:500]}"

    # A wrong key comes back as a bad request.
    if status == 401 or (status == 400 and "API key" in text):
        return TranscriberError(message, reason="bad_api_key")
    if status == 403:
        return TranscriberError(message, reason="not_public")
    if status == 429:
        retry = _RETRY_IN.search(text)
        return TranscriberError(
            message,
            reason="day_limit" if _PER_DAY.search(text) else "limit",
            retry_after=float(retry.group(1)) if retry else None,
        )
    if status >= 500:
        return TranscriberError(message, reason="unavailable")
    return TranscriberError(message, reason="rejected")
