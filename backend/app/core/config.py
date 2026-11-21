import os
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode

class Settings(BaseSettings):
    MONGODB_URI: str = os.getenv("MONGODB_URI", "mongodb://mongodb:27017")
    DATABASE_NAME: str = "docintelli"
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    PINECONE_API_KEY: str = os.getenv("PINECONE_API_KEY", "")
    PINECONE_INDEX_NAME: str = os.getenv("PINECONE_INDEX_NAME", "docintelli")
    CLERK_ISSUER_URL: str = os.getenv("CLERK_ISSUER_URL", "")
    # Origins allowed in the token's `azp` claim (comma-separated in the environment).
    CLERK_AUTHORIZED_PARTIES: Annotated[list[str], NoDecode] = []
    CLERK_WEBHOOK_SECRET: str = os.getenv("CLERK_WEBHOOK_SECRET", "")
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:5173")
    # Shared between the api and the worker (a named volume in docker-compose).
    UPLOAD_DIR: str = "/data/uploads"
    MAX_UPLOAD_MB: int = 25
    MAX_PROJECTS_PER_USER: int = 20
    MAX_DOCUMENTS_PER_PROJECT: int = 100

    @field_validator("CLERK_AUTHORIZED_PARTIES", mode="before")
    @classmethod
    def _split_csv(cls, value):
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    class Config:
        env_file = ".env"

settings = Settings()
