"""ASGI entry point for the InfraSage prototype."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.agent import ChatAgent
from backend.api.routes import router


def create_app(agent: ChatAgent | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.chat_agent = agent if agent is not None else ChatAgent()
        try:
            yield
        finally:
            if agent is None:
                app.state.chat_agent.close()

    app = FastAPI(title='InfraSage', lifespan=lifespan)
    app.include_router(router)
    return app


app = create_app()
