from fastapi import APIRouter
from sqlalchemy import exists, select

from app.api.deps import AIDep, CurrentUser, QueryEmbedderDep, SessionDep
from app.models import Transcript
from app.schemas.ask import Answer, AskStatus, Question
from app.services.ai_client import configured_services
from app.services.answers import answer_question, find_sources


router = APIRouter(prefix="/ask", tags=["ask"])


@router.get("")
async def ask_status(session: SessionDep, user: CurrentUser) -> AskStatus:
    """Whether questions can be asked, and which service answers them."""
    services = [service.name for service in configured_services()]
    has_transcripts = await session.scalar(
        select(exists().where(Transcript.user_id == user.id))
    )
    return AskStatus(
        ready=bool(services),
        services=services,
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
    # PostgreSQL text can't hold NUL characters.
    question = body.question.replace("\x00", " ")
    sources = await find_sources(
        session,
        user.id,
        question,
        await embed(question),
        body.source,
        body.collection_id,
    )
    # Writing takes seconds, so don't hold on to a database connection.
    await session.commit()

    return Answer.model_validate(
        await answer_question(question, sources, ai.write)
    )
