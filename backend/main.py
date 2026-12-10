"""ASGI entry point for the InfraSage prototype."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.agent import ChatAgent
from backend.api.auth import require_sign_in, router as auth_router
from backend.api.routes import STATIC_DIR, router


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
    # Optional sign-in (INFRASAGE_CONSOLE_TOKEN): /api/ routes refuse an unsigned request.
    app.middleware('http')(require_sign_in)
    app.include_router(auth_router)
    app.include_router(router)
    # The console's stylesheets and scripts; index.html itself is served by the router.
    app.mount('/static', StaticFiles(directory=STATIC_DIR), name='static')
    return app


app = create_app()
