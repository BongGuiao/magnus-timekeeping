import logging
from contextvars import ContextVar
from uuid import UUID

import jwt
from sqlalchemy import event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.sql.dml import Delete, Insert, Update
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.security import decode_access_token

logger = logging.getLogger(__name__)
application_actor: ContextVar[UUID | None] = ContextVar("application_audit_actor", default=None)
APPLICATION_TABLES = frozenset({
    "attendance.overtime_applications", "attendance.official_business_requests",
    "leave_mgmt.leave_applications", "attendance.correction_requests",
    "schedule.emergency_schedule_requests", "attendance.early_out_incentive_applications",
    "schedule.schedule_upload_batches", "attendance.attendance_records",
})


class ApplicationAuditActorMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        actor = None
        if scope["type"] == "http":
            header = dict(scope.get("headers", [])).get(b"authorization", b"")
            scheme, _, token = header.partition(b" ")
            if scheme.lower() == b"bearer" and token:
                try:
                    claims = decode_access_token(token.decode("ascii"))
                    actor = UUID(str(claims["sub"]))
                except (jwt.PyJWTError, UnicodeDecodeError, KeyError, ValueError, TypeError):
                    # Authentication remains the endpoint's responsibility; never trust an invalid token for audit attribution.
                    logger.debug("No verified actor for application audit context.")
        reset = application_actor.set(actor)
        try:
            await self.app(scope, receive, send)
        finally:
            application_actor.reset(reset)


def _stamp_application_actor(connection: Connection, statement, multiparams, params, execution_options) -> None:
    if connection.dialect.name != "postgresql" or not isinstance(statement, (Insert, Update, Delete)):
        return
    if statement.table.fullname not in APPLICATION_TABLES:
        return
    actor = application_actor.get()
    connection.execute(
        text("SELECT set_config('magnus.audit_actor', :actor, true)"),
        {"actor": str(actor) if actor is not None else ""},
    )


def install_application_audit_context(engine: Engine) -> None:
    if not event.contains(engine, "before_execute", _stamp_application_actor):
        event.listen(engine, "before_execute", _stamp_application_actor)
