"""FastAPI application entry for the AgentOS sidecar."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agentos import __version__
from agentos.api.accounts import router as accounts_router
from agentos.api.auth import require_session_token
from agentos.api.events import EventHub
from agentos.api.notifications import router as notifications_router
from agentos.api.settings import router as settings_router
from agentos.api.work import router as work_router
from agentos.api.ws import router as events_router
from agentos.persistence import connect, initialize_database
from agentos.persistence import accounts as accounts_repo
from agentos.persistence import notifications as notifications_repo
from agentos.workers.outlook_inbox import run_outlook_inbox_poller
from agentos.workers.simulator import run_notification_simulator
from agentos.workers.work_sync import run_work_sync


@asynccontextmanager
async def lifespan(app: FastAPI):
    connection = connect()
    initialize_database(connection)
    notifications_repo.seed_if_empty(connection)
    notifications_repo.delete_simulated_notifications(connection)
    if accounts_repo.get_account(connection, "outlook"):
        notifications_repo.delete_demo_notifications(connection)
    app.state.db = connection
    app.state.events = EventHub()
    app.state.work_lock = asyncio.Lock()
    simulator_task = asyncio.create_task(run_notification_simulator(app))
    inbox_task = asyncio.create_task(run_outlook_inbox_poller(app))
    work_task = asyncio.create_task(run_work_sync(app))
    try:
        yield
    finally:
        for task in (simulator_task, inbox_task, work_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        connection.close()


app = FastAPI(
    title="AgentOS background service",
    version=__version__,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)

# Loopback-only service; every route still requires the session token.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(notifications_router)
app.include_router(events_router)
app.include_router(accounts_router)
app.include_router(settings_router)
app.include_router(work_router)


@app.get("/health", dependencies=[Depends(require_session_token)])
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "agentos",
        "version": __version__,
    }
