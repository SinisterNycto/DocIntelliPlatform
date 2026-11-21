from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import chat, documents, projects, webhooks
from app.core.config import Settings
from app.core.config import settings as default_settings
from app.core.database import get_db, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db(get_db())
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or default_settings

    app = FastAPI(
        title="Documentation Intelligence Platform API",
        description="API for ingesting docs, managing projects, and RAG chat.",
        version="1.0.0",
        lifespan=lifespan,
    )

    origins = [
        "http://localhost:5173",  # Frontend dev server
        "http://127.0.0.1:5173",
    ]
    if settings.FRONTEND_URL and settings.FRONTEND_URL not in origins:
        origins.append(settings.FRONTEND_URL)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
    app.include_router(documents.router, prefix="/api/documents", tags=["documents"])
    app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
    app.include_router(webhooks.router, prefix="/api/webhooks", tags=["webhooks"])

    @app.get("/")
    def read_root():
        return {"message": "Welcome to the Documentation Intelligence Platform API"}

    return app


app = create_app()
