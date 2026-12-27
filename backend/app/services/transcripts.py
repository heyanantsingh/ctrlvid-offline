"""Transcripts of videos, for the user who added them. None are fetched here."""

import html
import re
import textwrap
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Transcript, TranscriptPassage


# Long enough to make sense alone, short enough to point at a moment.
PASSAGE_LENGTH = 300
PASSAGE_SECONDS = 30

_TIME = r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})(?:[.,]\d{1,3})?"
# "00:01:02,000 --> 00:01:05,000" in .srt and .vtt files, or
# "0:01:02.000,0:01:05.000" in the .sbv files YouTube Studio exports.
_CUE = re.compile(rf"{_TIME}\s*(?:-->|,)\s*{_TIME}(?:\s.*)?")
# "1:02", "[1:02]" or "1:02 some words", as copied from YouTube.
_STAMP = re.compile(rf"[\[(]?{_TIME}[\])]?(?:\s*[-–—:]\s+|\s+|$)(.*)")
# Read aloud by screen readers, and copied along with the time.
_SPOKEN_TIME = re.compile(
    r"\d+ (?:hour|minute|second)s?(?:,? \d+ (?:minute|second)s?)*"
)
_VTT_BLOCK = re.compile(r"(?:WEBVTT|NOTE|STYLE|REGION)\b")
_TAG = re.compile(r"</?[a-zA-Z][^<>]*>|<[\d:.]+>")
# Chinese and Japanese, which don't put spaces between words.
_UNSPACED = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")


@dataclass(frozen=True, slots=True)
class Passage:
    start_seconds: int | None
    text: str


# A time, if known, and what is said from then on.
Line = tuple[int | None, str]


def parse_transcript(text: str) -> list[Passage]:
    """Read a subtitle file, or text pasted with or without times."""
    lines = [
        " ".join(line.split())
        # PostgreSQL text can't hold NUL characters.
        for line in text.replace("\x00", " ").lstrip("\ufeff").splitlines()
    ]

    if any(_CUE.fullmatch(line) for line in lines):
        return group_lines(_read_subtitles(lines))

    return group_lines(_read_pasted(lines))


def _read_subtitles(lines: list[str]) -> list[Line]:
    found: list[Line] = []
    start = None
    previous = ""

    for index, line in enumerate(lines):
        cue = _CUE.fullmatch(line)

        if cue:
            start = _seconds(*cue.groups()[:3])
            continue

        following = lines[index + 1] if index + 1 < len(lines) else ""
        # Before the first time is a header, and right above any other time
        # is the number or name of that subtitle.
        named = not lines[index - 1] and _CUE.fullmatch(following)
        if start is None or named:
            continue

        # A comment or style block lasts until the next blank line.
        if _VTT_BLOCK.match(line) and not lines[index - 1]:
            start = None
            continue

        words = " ".join(html.unescape(_TAG.sub("", line)).split())

        # Automatic captions scroll, repeating each line in the next cue.
        if words and words != previous:
            found.append((start, words))
            previous = words

    return found


def _read_pasted(lines: list[str]) -> list[Line]:
    stamps = [_STAMP.fullmatch(line) for line in lines]
    times = [_seconds(*stamp.groups()[:3]) for stamp in stamps if stamp]

    # A lone "10:30" is more likely part of what someone wrote.
    if len(times) < 2 or times != sorted(times):
        return [(None, line) for line in lines if line]

    found: list[Line] = []
    start = None
    after_stamp = False

    for line, stamp in zip(lines, stamps):
        if stamp:
            start = _seconds(*stamp.groups()[:3])
            line = stamp.group(4)
            after_stamp = not line
        elif line:
            if after_stamp and _SPOKEN_TIME.fullmatch(line):
                line = ""
            after_stamp = False

        if line:
            found.append((start, line))

    return found


def _seconds(hours: str | None, minutes: str, seconds: str) -> int:
    return (int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)


def group_lines(lines: list[Line]) -> list[Passage]:
    """Join short lines, and split long ones, into passages."""
    passages: list[Passage] = []
    start: int | None = None
    text = ""

    for line_start, line in lines:
        # Chinese says twice as much per character, and the model that finds
        # passages by meaning only reads so much of each.
        limit = PASSAGE_LENGTH // (2 if _UNSPACED.search(line) else 1)

        for part in textwrap.wrap(line, limit, break_on_hyphens=False):
            full = len(text) + len(part) > limit
            late = (
                line_start is not None
                and start is not None
                and line_start - start >= PASSAGE_SECONDS
            )

            if text and (full or late):
                passages.append(Passage(start, text))
                text = ""

            if text:
                text = _join(text, part)
            else:
                start, text = line_start, part

    if text:
        passages.append(Passage(start, text))

    return passages


def _join(before: str, after: str) -> str:
    unspaced = _UNSPACED.match(before[-1]) and _UNSPACED.match(after[0])
    return before + ("" if unspaced else " ") + after


async def save_transcript(
    session: AsyncSession,
    user_id: int,
    video_id: int,
    passages: list[Passage],
    *,
    by_ai: bool = False,
) -> None:
    """Add or replace a user's transcript. The caller owns the transaction."""
    transcript_id = await session.scalar(
        insert(Transcript)
        .values(user_id=user_id, video_id=video_id, by_ai=by_ai)
        # Also locks the row, so two uploads can't mix their passages.
        .on_conflict_do_update(
            index_elements=["user_id", "video_id"],
            set_={"updated_at": func.now(), "by_ai": by_ai},
        )
        .returning(Transcript.id)
    )
    await session.execute(
        delete(TranscriptPassage)
        .where(TranscriptPassage.transcript_id == transcript_id)
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        insert(TranscriptPassage),
        [
            {
                "transcript_id": transcript_id,
                "position": position,
                "start_seconds": passage.start_seconds,
                "text": passage.text,
            }
            for position, passage in enumerate(passages)
        ],
    )


async def get_passages(
    session: AsyncSession, user_id: int, video_id: int
) -> list[Passage]:
    rows = await session.execute(
        select(TranscriptPassage.start_seconds, TranscriptPassage.text)
        .join(Transcript, Transcript.id == TranscriptPassage.transcript_id)
        .where(Transcript.user_id == user_id, Transcript.video_id == video_id)
        .order_by(TranscriptPassage.position)
    )
    return [Passage(*row) for row in rows]


async def delete_transcript(
    session: AsyncSession, user_id: int, video_id: int
) -> bool:
    """False if there wasn't one. The caller owns the transaction."""
    deleted = await session.scalar(
        delete(Transcript)
        .where(Transcript.user_id == user_id, Transcript.video_id == video_id)
        .returning(Transcript.id)
    )
    return deleted is not None
