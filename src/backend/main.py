import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from uuid import uuid4

# Psycopg's async connections do not work on Windows' default ProactorEventLoop.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from backend.agent import build_agent, latest_reply, openai_api_key
from backend.config import database_conninfo, load_settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    conninfo = database_conninfo(settings)
    app.state.agent = None
    app.state.startup_error = "The agent is not ready."

    if not conninfo:
        app.state.startup_error = (
            "Set DATABASE_URL in backend/.env to your Neon connection string. "
            "Copy the direct string from the Neon dashboard (the host should not contain -pooler) "
            "and keep sslmode=require."
        )
        yield
        return

    try:
        probe = await AsyncConnection.connect(
            conninfo,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
            connect_timeout=20,
        )
        await probe.close()
        async with AsyncConnectionPool(
            conninfo=conninfo,
            min_size=1,
            max_size=5,
            timeout=20,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
        ) as pool:
            checkpointer = AsyncPostgresSaver(
                pool,
                serde=JsonPlusSerializer(allowed_msgpack_modules=None),
            )
            await checkpointer.setup()
            app.state.agent = build_agent(checkpointer)
            app.state.startup_error = None
            yield
    except Exception as exc:
        if app.state.agent is not None:
            raise
        app.state.startup_error = (
            "Could not connect to Neon for conversation memory. "
            "Check DATABASE_URL in backend/.env. "
            "Use the direct Neon connection string and sslmode=require. "
            f"Details: {str(exc).splitlines()[0]}"
        )
        logger.exception("Postgres checkpointer failed to start")
        yield


app = FastAPI(title="Client negotiation practice", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.state.agent = None
app.state.startup_error = "The agent is still starting."


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    session_id: str | None = Field(
        default=None,
        max_length=128,
        description="Conversation id. Omit it on the first turn; send it back to continue the same thread.",
    )


class ChatResponse(BaseModel):
    session_id: str
    reply: str


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Client negotiation practice API"}


@app.get("/health")
def health(request: Request) -> dict[str, str]:
    if request.app.state.agent is None:
        raise HTTPException(status_code=503, detail=request.app.state.startup_error)
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    if request.app.state.agent is None:
        raise HTTPException(status_code=503, detail=request.app.state.startup_error)
    try:
        openai_api_key()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message is empty.")

    session_id = (body.session_id or "").strip() or str(uuid4())
    try:
        result = await request.app.state.agent.ainvoke(
            {"messages": [{"role": "user", "content": message}]},
            {"configurable": {"thread_id": session_id}},
        )
    except Exception as exc:
        logger.exception("Chat request failed")
        raise HTTPException(
            status_code=502,
            detail=f"The model request failed: {exc}",
        ) from exc

    return ChatResponse(session_id=session_id, reply=latest_reply(result["messages"]))


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    """Event loop for Uvicorn. On Windows this is the selector loop, which psycopg can use."""
    return asyncio.new_event_loop()


def main() -> None:
    uvicorn.run(
        "backend.main:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
        loop="backend.main:selector_loop_factory",
    )
