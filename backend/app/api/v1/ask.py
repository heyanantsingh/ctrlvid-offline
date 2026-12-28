from fastapi import APIRouter
from sqlalchemy import exists, select

from app.api.deps import AIDep, CurrentUser, QueryEmbedderDep, SessionDep
from app.models import Transcript
from app.schemas.ask import Answer, AskStatus, Question
from app.services.ai_client import configured_services, reading_services
from app.services.answers import Exchange, Request, answer_question


router = APIRouter(prefix="/ask", tags=["ask"])


@router.get("")
async def ask_status(session: SessionDep, user: CurrentUser) -> AskStatus:
    """Whether questions can be asked, and which service answers them."""
    readers = reading_services()
    services = [one.name for one in readers + configured_services()]
    has_transcripts = await session.scalar(
        select(exists().where(Transcript.user_id == user.id))
    )
    return AskStatus(
        ready=bool(services),
        # Gemini has two models, but is one service.
        services=list(dict.fromkeys(services)),
        reads_all=bool(readers),
        has_transcripts=bool(has_transcripts),
    )


@router.post("")
async def ask(
    body: Question,
    session: SessionDep,
    user: CurrentUser,
    embed: QueryEmbedderDep,
    ai: AIDep,
) -> Answer:
    """Answer a question from your transcripts, or from descriptions."""
    request = Request(
        user_id=user.id,
        # PostgreSQL text can't hold NUL characters.
        question=body.question.replace("\x00", " "),
        kind=body.source,
        collection_id=body.collection_id,
        earlier=[Exchange(**dict(one)) for one in body.earlier],
    )
    return Answer.model_validate(
        await answer_question(session, request, embed, ai)
    )
