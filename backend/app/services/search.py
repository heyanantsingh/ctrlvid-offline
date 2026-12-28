"""Keyword search over the videos in one user's libraries.

Every word of the query must match a video's title, description, channel name
or the transcript its user added. If nothing does, misspelled words are corrected and tried again.

Videos that are only similar in meaning are found separately, and kept apart
from the matches: the model gives nonsense queries scores as high as good
ones, so closeness alone can't tell whether a video belongs in the results.
"""

import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from sqlalchemy import (
    ColumnElement,
    Integer,
    RowMapping,
    Select,
    Subquery,
    and_,
    case,
    cast,
    func,
    literal,
    literal_column,
    or_,
    select,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Channel,
    Collection,
    CollectionVideo,
    PassageEmbedding,
    Transcript,
    TranscriptPassage,
    UserChannel,
    Video,
    VideoEmbedding,
    VideoLibrary,
)
from app.services.catalog import video_columns
from app.services.embeddings import MODEL_NAME


Scope = Literal["all", "channels", "videos"]
Sort = Literal["relevance", "newest", "views"]

MAX_TERMS = 12
SNIPPET_LENGTH = 180
MAX_RELATED = 8
# Unrelated videos mostly score below 0.25, good matches above 0.32.
MIN_SIMILARITY = 0.3
# Higher for transcripts, as among thousands of passages some come close by
# chance. In a trial this found 26 of 32 good matches and let in 1 in 500
# unrelated ones; 0.35 found 29, but let in six times as many.
MIN_SPOKEN_SIMILARITY = 0.4

SIMPLE = literal_column("'simple'::regconfig")
ENGLISH = literal_column("'english'::regconfig")
# Weight labels set by Video.search_vector.
IN_TITLE = "AB"
IN_DESCRIPTION = "CD"

# Ignored when there are other words, so questions can be typed naturally.
STOP_WORDS = frozenset(
    "a about an and are as at be by can do does for from how i in is it me my "
    "of on or that the this to was what when where which who why with you "
    "your video videos".split()
)


@dataclass(frozen=True, slots=True)
class SearchResult:
    total: int
    rows: list[RowMapping]
    terms: list[str]
    # The query actually used, if the spelling had to be corrected.
    corrected: str | None = None


@dataclass(frozen=True, slots=True)
class SpokenMoment:
    start_seconds: int | None
    snippet: str


def split_terms(query: str) -> list[str]:
    """Split a query into the distinct words that must all match."""
    spaced = "".join(
        " " if _separates_words(char) else char for char in query.lower()
    )
    words = (word.strip("\"'‘’`.,!?;:()[]{}") for word in spaced.split())
    terms = [word for word in dict.fromkeys(words) if re.search(r"\w", word)]
    meaningful = [term for term in terms if term not in STOP_WORDS]
    return (meaningful or terms)[:MAX_TERMS]


def _separates_words(char: str) -> bool:
    """Punctuation such as ？ and 「, which Chinese puts between words
    without any spaces. ASCII marks can be part of a name, like C++ or
    Node.js, and a curly apostrophe part of a word.
    """
    return char in "～｜" or (
        not char.isascii()
        and char not in "‘’"
        and unicodedata.category(char).startswith("P")
    )


async def search_videos(
    session: AsyncSession,
    user_id: int,
    query: str,
    *,
    scope: Scope = "all",
    channel_ids: list[int] | None = None,
    collection_id: int | None = None,
    sort: Sort = "relevance",
    limit: int = 50,
    offset: int = 0,
) -> SearchResult:
    terms = split_terms(query)

    if not terms:
        return SearchResult(total=0, rows=[], terms=[])

    allowed = allowed_videos(user_id, scope, channel_ids, collection_id)
    corrected = None
    total = await _count(session, user_id, allowed, terms)

    if not total:
        better = await _correct_spelling(
            session, user_id, terms, allowed
        )

        if better != terms:
            total = await _count(session, user_id, allowed, better)

        if not total:
            return SearchResult(total=0, rows=[], terms=terms)

        terms = better
        corrected = " ".join(better)

    said = _most_said_together(terms, user_id)
    newest = (Video.published_at.desc().nulls_last(), Video.id.desc())
    order = {
        "relevance": (_score(terms, said.c.words).desc(), *newest),
        "newest": newest,
        "views": (Video.view_count.desc().nulls_last(), *newest),
    }[sort]

    result = await session.execute(
        select(
            *video_columns(user_id),
            or_(*(_in_title(term) for term in terms)).label("title_matched"),
            or_(*(_in_channel_name(term) for term in terms)).label(
                "channel_matched"
            ),
            or_(*(_in_description(term) for term in terms)).label(
                "description_matched"
            ),
            or_(*(_in_transcript(term, user_id) for term in terms)).label(
                "transcript_matched"
            ),
        )
        .join(Channel, Channel.id == Video.channel_id)
        .outerjoin(said, said.c.video_id == Video.id)
        .where(*allowed, *(_matches(term, user_id) for term in terms))
        .order_by(*order)
        .limit(limit)
        .offset(offset)
    )

    return SearchResult(
        total=total,
        rows=list(result.mappings()),
        terms=terms,
        corrected=corrected,
    )


async def _count(
    session: AsyncSession,
    user_id: int,
    allowed: list[ColumnElement[bool]],
    terms: list[str],
) -> int:
    total = await session.scalar(
        select(func.count())
        .select_from(Video)
        .where(*allowed, *(_matches(term, user_id) for term in terms))
    )
    return total or 0


async def related_videos(
    session: AsyncSession,
    user_id: int,
    vector: np.ndarray,
    terms: list[str],
    *,
    scope: Scope = "all",
    channel_ids: list[int] | None = None,
    collection_id: int | None = None,
) -> list[tuple[RowMapping, SpokenMoment | None]]:
    """The videos closest in meaning, leaving out those matching the words.

    Close in what they're about, or in something said in the user's own
    transcript, which then comes with the video.
    """
    said = _closest_passages(user_id, vector)
    about = VideoEmbedding.embedding.cosine_distance(vector)
    # Passages need a higher similarity, so compare how far each is above it.
    # LEAST ignores what's missing. It also keeps PostgreSQL off the
    # approximate index, which looks at the closest videos of all users first
    # and so misses some of this user's. Comparing 40,000 vectors exactly
    # takes about 12 ms.
    distance = func.least(
        about, said.c.distance + MIN_SPOKEN_SIMILARITY - MIN_SIMILARITY
    )
    matches_words = func.coalesce(
        and_(*(_matches(term, user_id) for term in terms)), False
    )
    result = await session.execute(
        select(
            *video_columns(user_id),
            said.c.distance.label("said_distance"),
            said.c.start_seconds.label("said_at"),
            said.c.text.label("said_text"),
        )
        .join(Channel, Channel.id == Video.channel_id)
        .outerjoin(
            VideoEmbedding,
            and_(
                VideoEmbedding.video_id == Video.id,
                VideoEmbedding.model_name == MODEL_NAME,
            ),
        )
        .outerjoin(said, said.c.video_id == Video.id)
        .where(
            *allowed_videos(user_id, scope, channel_ids, collection_id),
            distance <= 1 - MIN_SIMILARITY,
            ~matches_words,
        )
        .order_by(distance, Video.id.desc())
        .limit(MAX_RELATED)
    )
    return [
        (
            row,
            SpokenMoment(row["said_at"], row["said_text"])
            if row["said_distance"] is not None
            else None,
        )
        for row in result.mappings()
    ]


def _closest_passages(user_id: int, vector: np.ndarray) -> Subquery:
    """The passage closest in meaning in each of a user's transcripts."""
    distance = PassageEmbedding.embedding.cosine_distance(vector)
    return (
        select(
            Transcript.video_id,
            TranscriptPassage.start_seconds,
            TranscriptPassage.text,
            distance.label("distance"),
        )
        .join(
            TranscriptPassage,
            TranscriptPassage.transcript_id == Transcript.id,
        )
        .join(
            PassageEmbedding,
            and_(
                PassageEmbedding.transcript_id
                == TranscriptPassage.transcript_id,
                PassageEmbedding.position == TranscriptPassage.position,
                PassageEmbedding.model_name == MODEL_NAME,
            ),
        )
        .where(
            Transcript.user_id == user_id,
            distance <= 1 - MIN_SPOKEN_SIMILARITY,
        )
        .distinct(Transcript.video_id)
        .order_by(
            Transcript.video_id, distance, TranscriptPassage.position
        )
        .subquery()
    )


async def passages_about(
    session: AsyncSession,
    user_id: int,
    vector: np.ndarray | None,
    terms: list[str],
    collection_id: int | None = None,
    *,
    related: Sequence[str] = (),
    limit: int = 12,
) -> list[tuple[int, int]]:
    """Passages that may answer a question, best first.

    `related` words aren't in the question, but may be in the answer. Each is a transcript ID and position. Unlike in a search, a few that
    don't belong do no harm, as whoever answers can skip those.
    """
    position = TranscriptPassage.position
    passages = (
        select(TranscriptPassage.transcript_id, position)
        .join(Transcript, Transcript.id == TranscriptPassage.transcript_id)
        .join(Video, Video.id == Transcript.video_id)
        .join(Channel, Channel.id == Video.channel_id)
        .where(
            Transcript.user_id == user_id,
            *allowed_videos(user_id, "all", collection_id=collection_id),
        )
    )
    by_meaning = passages.join(
        PassageEmbedding,
        and_(
            PassageEmbedding.transcript_id == TranscriptPassage.transcript_id,
            PassageEmbedding.position == position,
            PassageEmbedding.model_name == MODEL_NAME,
        ),
    )
    return await _best_of_both(
        session,
        passages,
        by_meaning,
        None
        if vector is None
        else PassageEmbedding.embedding.cosine_distance(vector),
        [_in_passage(term) for term in terms],
        # Asking about a video or channel by name finds what's said there.
        [or_(_in_title(term), _in_channel_name(term)) for term in terms],
        [_in_passage(term) for term in related if term not in terms],
        limit,
    )


async def videos_about(
    session: AsyncSession,
    user_id: int,
    vector: np.ndarray | None,
    terms: list[str],
    collection_id: int | None = None,
    *,
    related: Sequence[str] = (),
    limit: int = 12,
) -> list[int]:
    """Videos whose title or description may answer a question, best first."""
    videos = (
        select(Video.id)
        .join(Channel, Channel.id == Video.channel_id)
        .where(*allowed_videos(user_id, "all", collection_id=collection_id))
    )
    by_meaning = videos.join(
        VideoEmbedding,
        and_(
            VideoEmbedding.video_id == Video.id,
            VideoEmbedding.model_name == MODEL_NAME,
        ),
    )
    named = [or_(_in_title(term), _in_channel_name(term)) for term in terms]
    found = await _best_of_both(
        session,
        videos,
        by_meaning,
        None
        if vector is None
        else VideoEmbedding.embedding.cosine_distance(vector),
        [_in_description(term) for term in terms],
        named,
        [
            or_(_in_title(term), _in_description(term))
            for term in related
            if term not in terms
        ],
        limit,
    )
    return [video_id for (video_id,) in found]


async def _best_of_both(
    session: AsyncSession,
    rows: Select[Any],
    by_meaning: Select[Any],
    distance: ColumnElement[float] | None,
    has_word: list[ColumnElement[bool]],
    is_named: list[ColumnElement[bool]],
    has_related: list[ColumnElement[bool]],
    limit: int,
) -> list[Any]:
    """Rank rows by meaning and by words, and merge the two rankings."""
    ids = list(rows.selected_columns)
    rankings = []

    if distance is not None:
        rankings.append(
            by_meaning.where(distance <= 1 - MIN_SIMILARITY)
            # Adding 0 keeps PostgreSQL off the approximate index, as in
            # related_videos().
            .order_by(distance + 0, *ids)
        )

    if has_word or has_related:
        either = [or_(*both) for both in zip(has_word, is_named)]
        either += has_related
        total, *counts = (
            await session.execute(
                rows.with_only_columns(
                    func.count(),
                    *(func.count().filter(has) for has in either),
                    maintain_column_froms=True,
                )
            )
        ).one()
        # A question is full of words like "say" that are said everywhere,
        # so the rarer a word, the more it counts.
        score: ColumnElement[Any] = literal(0.0)

        for count, has, named in zip(counts, has_word, is_named):
            if count:
                weight = math.log(1 + total / count)
                score += cast(has, Integer) * weight
                score += cast(named, Integer) * (weight / 2)

        for count, has in zip(counts[len(has_word) :], has_related):
            if count:
                weight = math.log(1 + total / count)
                score += cast(has, Integer) * (weight / 2)

        if any(counts):
            rankings.append(
                rows.where(or_(*either)).order_by(score.desc(), *ids)
            )

    points: dict[Any, float] = {}

    for ranking in rankings:
        found = await session.execute(ranking.limit(limit))

        for place, row in enumerate(found):
            # High in either ranking is good, and being in both is better.
            points[tuple(row)] = points.get(tuple(row), 0) + 1 / (10 + place)

    return sorted(points, key=lambda row: -points[row])


async def spoken_matches(
    session: AsyncSession,
    user_id: int,
    video_ids: list[int],
    terms: list[str],
) -> dict[int, SpokenMoment]:
    """Find the passage of each video that has the most of the words."""
    if not video_ids:
        return {}

    rows = await session.execute(
        select(
            Transcript.video_id,
            TranscriptPassage.start_seconds,
            TranscriptPassage.text,
        )
        .join(Transcript, Transcript.id == TranscriptPassage.transcript_id)
        .where(
            Transcript.user_id == user_id,
            Transcript.video_id.in_(video_ids),
            or_(*(_in_passage(term) for term in terms)),
        )
        .distinct(Transcript.video_id)
        .order_by(
            Transcript.video_id,
            _words_in_passage(terms).desc(),
            TranscriptPassage.position,
        )
    )
    return {
        video_id: SpokenMoment(
            start,
            # Another form of the word may have matched, like "fry" for
            # "frying". Then show how the passage begins.
            make_snippet(text, terms) or make_snippet(text, [text[0]]) or "",
        )
        for video_id, start, text in rows
    }


async def spoken_times(
    session: AsyncSession,
    user_id: int,
    video_ids: list[int],
    terms: list[str],
) -> dict[int, list[int]]:
    """Every moment of each video with as many of the words as the best one."""
    if not video_ids:
        return {}

    words = _words_in_passage(terms).label("words")
    rows = await session.execute(
        select(Transcript.video_id, TranscriptPassage.start_seconds, words)
        .join(Transcript, Transcript.id == TranscriptPassage.transcript_id)
        .where(
            Transcript.user_id == user_id,
            Transcript.video_id.in_(video_ids),
            TranscriptPassage.start_seconds.is_not(None),
            or_(*(_in_passage(term) for term in terms)),
        )
        .order_by(
            Transcript.video_id, words.desc(), TranscriptPassage.position
        )
    )
    times: dict[int, list[int]] = {}
    most: dict[int, int] = {}

    for video_id, start, count in rows:
        if count == most.setdefault(video_id, count):
            times.setdefault(video_id, []).append(start)

    return times


def make_snippet(description: str | None, terms: list[str]) -> str | None:
    """Cut out the part of a description around the first matching word."""
    if not description:
        return None

    flat = " ".join(description.split())
    # Whole-word starts first, so "ai" points at "AI" and not at "main".
    for prefix in (r"(?<!\w)", ""):
        pattern = prefix + "(?:" + "|".join(map(re.escape, terms)) + ")"
        match = re.search(pattern, flat, re.IGNORECASE)
        if match:
            break
    else:
        return None

    start = max(0, match.start() - SNIPPET_LENGTH // 3)
    end = start + SNIPPET_LENGTH

    # Don't start or end in the middle of a word, where there are spaces.
    if start:
        space = flat.find(" ", start, match.start())
        start = space + 1 if space != -1 else start
    if end < len(flat):
        space = flat.rfind(" ", match.end(), end)
        end = space if space != -1 else end

    return (
        ("…" if start else "")
        + flat[start:end]
        + ("…" if end < len(flat) else "")
    )


def allowed_videos(
    user_id: int,
    scope: Scope,
    channel_ids: list[int] | None = None,
    collection_id: int | None = None,
) -> list[ColumnElement[bool]]:
    conditions = [in_library(user_id, scope)]

    if channel_ids:
        conditions.append(Video.channel_id.in_(channel_ids))
    if collection_id is not None:
        conditions.append(
            Video.id.in_(
                select(CollectionVideo.video_id)
                .join(
                    Collection, Collection.id == CollectionVideo.collection_id
                )
                .where(
                    Collection.id == collection_id,
                    Collection.user_id == user_id,
                )
            )
        )

    return conditions


def in_library(user_id: int, scope: Scope) -> ColumnElement[bool]:
    """Whether a user may see a video. Every search must use this."""
    from_channels = Video.channel_id.in_(
        select(UserChannel.channel_id).where(UserChannel.user_id == user_id)
    )
    saved = Video.id.in_(
        select(VideoLibrary.video_id).where(VideoLibrary.user_id == user_id)
    )

    if scope == "channels":
        return from_channels
    if scope == "videos":
        return saved
    return or_(from_channels, saved)


def _matches(term: str, user_id: int) -> ColumnElement[bool]:
    """Whether a word appears anywhere.

    Matching channels and transcripts are looked up first and compared by ID,
    which lets PostgreSQL answer the whole condition from indexes.
    """
    channels = select(Channel.id).where(_in_channel_name(term))
    conditions = [
        Video.channel_id == func.any(func.array(channels.scalar_subquery())),
        _in_transcript(term, user_id),
    ]

    if _use_word_index(term):
        conditions.append(Video.search_vector.op("@@")(_word_query(term)))
    if _use_substring(term):
        conditions.append(_contains(Video.title, term))
    if _search_long_text(term):
        conditions.append(_contains(Video.description, term))

    return or_(*conditions)


def _in_title(term: str) -> ColumnElement[bool]:
    return _in_field(term, IN_TITLE, Video.title, _use_substring(term))


def _in_description(term: str) -> ColumnElement[bool]:
    return _in_field(
        term, IN_DESCRIPTION, Video.description, _search_long_text(term)
    )


def _in_transcript(term: str, user_id: int) -> ColumnElement[bool]:
    """Whether the user's own transcript has a word."""
    videos = (
        select(Transcript.video_id)
        .join(
            TranscriptPassage,
            TranscriptPassage.transcript_id == Transcript.id,
        )
        .where(Transcript.user_id == user_id, _in_passage(term))
        # Every video is compared with the whole list, so keep it short.
        .distinct()
    )
    return Video.id == func.any(func.array(videos.scalar_subquery()))


def _in_passage(term: str) -> ColumnElement[bool]:
    conditions = []

    if _use_word_index(term):
        conditions.append(
            TranscriptPassage.search_vector.op("@@")(_word_query(term))
        )
    if _search_long_text(term):
        conditions.append(_contains(TranscriptPassage.text, term))

    return or_(*conditions)


def _words_in_passage(terms: list[str]) -> ColumnElement[int]:
    """How many of the words a passage has, given that it has at least one."""
    if len(terms) == 1:
        return literal(1)

    count: ColumnElement[Any] = cast(_in_passage(terms[0]), Integer)

    for term in terms[1:]:
        count += cast(_in_passage(term), Integer)

    return count


def _in_field(
    term: str, weights: str, column: Any, substring: bool
) -> ColumnElement[bool]:
    conditions = []

    if _use_word_index(term):
        conditions.append(
            Video.search_vector.op("@@")(_word_query(term, weights))
        )
    if substring:
        conditions.append(func.coalesce(_contains(column, term), False))

    return or_(*conditions)


def _in_channel_name(term: str) -> ColumnElement[bool]:
    conditions = []

    if _use_word_index(term):
        conditions.append(
            func.to_tsvector(SIMPLE, Channel.title).op("@@")(_word_query(term))
        )
    if _use_substring(term):
        conditions.append(_contains(Channel.title, term))

    return or_(*conditions)


def _score(
    terms: list[str], said_together: ColumnElement[int]
) -> ColumnElement[Any]:
    """Prefer words in the title, and most of all the exact phrase.

    Long transcripts contain most words somewhere, so those only count for
    a little, and more when they're said close together.
    """
    score = _contains(Video.title, " ".join(terms))
    total: ColumnElement[Any] = cast(score, Integer) * 1.0

    for term in terms:
        total += cast(_in_title(term), Integer) * (1.0 / len(terms))
        if _use_word_index(term):
            total += func.ts_rank(Video.search_vector, _word_query(term))

    return total + func.coalesce(said_together, 0) * (0.1 / len(terms))


def _most_said_together(terms: list[str], user_id: int) -> Subquery:
    """The most words any one passage has, for each video that has some.

    Joined to rather than looked up per video, so that only the passages with
    a match are read.
    """
    return (
        select(
            Transcript.video_id,
            func.max(_words_in_passage(terms)).label("words"),
        )
        .join(
            TranscriptPassage,
            TranscriptPassage.transcript_id == Transcript.id,
        )
        .where(
            Transcript.user_id == user_id,
            or_(*(_in_passage(term) for term in terms)),
        )
        .group_by(Transcript.video_id)
        .subquery()
    )


async def _correct_spelling(
    session: AsyncSession,
    user_id: int,
    terms: list[str],
    allowed: list[ColumnElement[bool]],
) -> list[str]:
    """Replace words found nowhere with the closest word from a title."""
    corrected = []

    for term in terms:
        known = await session.scalar(
            select(
                select(Video.id)
                .where(*allowed, _matches(term, user_id))
                .exists()
            )
        )
        corrected.append(
            term if known else await _closest_word(session, term, allowed)
        )

    return corrected


async def _closest_word(
    session: AsyncSession, term: str, allowed: list[ColumnElement[bool]]
) -> str:
    if len(term) < 4:
        return term

    def words_in(column: Any) -> Any:
        return func.unnest(
            func.tsvector_to_array(func.to_tsvector(SIMPLE, column))
        ).label("word")

    videos = select(Video.channel_id, Video.title).where(*allowed).subquery()
    words = union_all(
        select(words_in(videos.c.title)),
        select(words_in(Channel.title)).where(
            Channel.id.in_(select(videos.c.channel_id))
        ),
    ).subquery()
    word = words.c.word
    distance = func.levenshtein(word, term)

    # Typos rarely hit the first letter, and "looking" isn't "cooking".
    # The CASE keeps levenshtein() away from words over its length limit.
    candidates = await session.execute(
        select(word, distance)
        .where(
            case(
                (
                    (func.left(word, 1) == term[0])
                    & func.length(word).between(len(term) - 2, len(term) + 2),
                    distance <= 2,
                ),
                else_=False,
            )
        )
        .group_by(word)
        .order_by(distance, func.count().desc(), word)
    )

    for candidate, edits in candidates:
        # In short words two edits change the meaning ("music", "magic"),
        # unless they only swap letters ("pyhton", "python").
        if (
            edits <= 1
            or len(term) >= 7
            or sorted(candidate) == sorted(term)
        ):
            return candidate

    return term


def _word_query(term: str, weights: str = "") -> ColumnElement[Any]:
    """Match a word's beginning, or its English stem."""
    quoted = "'" + term.replace("\\", "\\\\").replace("'", "''") + "'"
    # Beginnings of one or two letters would match far too much.
    prefix = "*" if len(term) >= 3 or not term.isascii() else ""
    labels = prefix + weights
    simple = func.to_tsquery(SIMPLE, f"{quoted}:{labels}" if labels else quoted)
    english = func.to_tsquery(
        ENGLISH, f"{quoted}:{weights}" if weights else quoted
    )
    either = simple.op("||")(english)

    if re.fullmatch(r"[0-9]+(\.[0-9]+)?", term):
        # PostgreSQL reads the 4 in "GPT-4" as minus four.
        negative = f"'-{term}'"
        either = either.op("||")(
            func.to_tsquery(
                SIMPLE, f"{negative}:{labels}" if labels else negative
            )
        )

    return either


def _contains(column: Any, value: str) -> ColumnElement[bool]:
    escaped = re.sub(r"([\\%_])", r"\\\1", value)
    pattern = f"%{escaped}%"

    # LIKE is several times faster, and Chinese or Hindi have no case.
    if value.lower() == value.upper():
        return column.like(pattern, escape="\\")

    return column.ilike(pattern, escape="\\")


def _is_symbolic(term: str) -> bool:
    """Names like C++ and C#, which the word index reduces to "c"."""
    return len(re.sub(r"\W", "", term)) == 1 and len(term) > 1


def _use_word_index(term: str) -> bool:
    return not (_is_symbolic(term) and term.isascii())


def _use_substring(term: str) -> bool:
    # Chinese and Japanese have no spaces, so words sit inside longer runs.
    return not term.isascii() or len(term) >= 4 or _is_symbolic(term)


def _search_long_text(term: str) -> bool:
    # Slower than the word index, so only where that index can't help.
    return not term.isascii() or _is_symbolic(term)
