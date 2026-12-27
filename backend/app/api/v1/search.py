from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, QueryEmbedderDep, SessionDep
from app.schemas.search import (
    RelatedVideo,
    SearchHit,
    SearchMoment,
    SearchPage,
    SpokenMatch,
)
from app.services.search import (
    Scope,
    Sort,
    SpokenMoment,
    make_snippet,
    related_videos,
    search_videos,
    spoken_matches,
    spoken_times,
)


router = APIRouter(prefix="/search", tags=["search"])


def _spoken(moment: SpokenMoment | None) -> SpokenMatch | None:
    return SpokenMatch.model_validate(moment) if moment else None


@router.get("")
async def search(
    session: SessionDep,
    user: CurrentUser,
    embed: QueryEmbedderDep,
    q: Annotated[str, Query(max_length=200)],
    scope: Scope = "all",
    channel_id: Annotated[
        list[int] | None,
        Query(max_length=500, description="Only these channels."),
    ] = None,
    collection_id: Annotated[
        int | None,
        Query(
            ge=1,
            le=2_147_483_647,
            description="Only this collection of yours.",
        ),
    ] = None,
    sort: Sort = "relevance",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> SearchPage:
    """Search your channels' videos, your saved videos, or both."""
    # PostgreSQL text can't hold NUL characters.
    query = q.replace("\x00", " ")
    result = await search_videos(
        session,
        user.id,
        query,
        scope=scope,
        channel_ids=channel_id,
        collection_id=collection_id,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    said_in = [row["id"] for row in result.rows if row["transcript_matched"]]
    spoken = await spoken_matches(session, user.id, said_in, result.terms)
    times = await spoken_times(session, user.id, said_in, result.terms)
    items = []

    for row in result.rows:
        moment = spoken.get(row["id"])
        places = ("title", "channel", "description", "transcript")
        items.append(
            SearchHit(
                **row,
                matched_in=[p for p in places if row[f"{p}_matched"]],
                snippet=(
                    make_snippet(row["description"], result.terms)
                    if row["description_matched"]
                    else None
                ),
                spoken=(
                    SearchMoment(
                        start_seconds=moment.start_seconds,
                        snippet=moment.snippet,
                        times=times.get(row["id"], []),
                    )
                    if moment
                    else None
                ),
            )
        )

    related = []

    # Only worth showing when the exact matches don't fill the first page.
    if result.terms and offset == 0 and result.total < limit:
        vector = await embed(result.corrected or query)

        if vector is not None:
            related = await related_videos(
                session,
                user.id,
                vector,
                result.terms,
                scope=scope,
                channel_ids=channel_id,
                collection_id=collection_id,
            )

    return SearchPage(
        total=result.total,
        corrected=result.corrected,
        terms=result.terms,
        items=items,
        related=[
            RelatedVideo(**row, spoken=_spoken(moment))
            for row, moment in related
        ],
    )
