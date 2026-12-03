import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from celery_app import app
from app.attendance.application.automatic_notices import issue_automatic_notices
from app.core.config import settings
from app.core.database import DATABASE_URL, init_db_models

logger = logging.getLogger(__name__)
TASK_NAME = "app.tasks.automatic_notice_tasks.issue_automatic_notices"
ISSUANCE_LOCK_KEY = "automatic-notice-issuance"


async def issue_automatic_notices_at(now: datetime) -> dict[str, int]:
    init_db_models()
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session, session.begin():
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": ISSUANCE_LOCK_KEY},
            )
            counts = await issue_automatic_notices(session, now)
    finally:
        await engine.dispose()
    logger.info("Automatic notice issuance completed: %s", counts)
    return counts


@app.task(name=TASK_NAME)
def refresh_automatic_notices() -> dict[str, int]:
    if not settings.AUTOMATIC_NOTICES_ENABLED:
        return {"disabled": 1}
    return asyncio.run(issue_automatic_notices_at(datetime.now(timezone.utc)))
