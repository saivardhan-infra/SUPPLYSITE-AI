from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.buyers import router as buyers_router
from app.api.collective_purchase_workflow import router as workflow_router
from app.api.fairness import router as fairness_router
from app.api.negotiations import router as negotiations_router
from app.api.vehicles import router as vehicles_router
from app.database import Base, engine
from app.models.vehicle import Vehicle


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if engine is None:
        raise RuntimeError(
            "DATABASE_URL must be configured before starting the application."
        )

    Base.metadata.create_all(bind=engine, tables=[Vehicle.__table__])
    yield


app = FastAPI(title="Suplicit AI API", lifespan=lifespan)
frontend_origin = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").strip()
parsed_frontend_origin = urlsplit(frontend_origin)
if (
    not frontend_origin
    or frontend_origin == "*"
    or parsed_frontend_origin.scheme not in {"http", "https"}
    or not parsed_frontend_origin.netloc
    or parsed_frontend_origin.path
    or parsed_frontend_origin.query
    or parsed_frontend_origin.fragment
    or parsed_frontend_origin.username is not None
    or parsed_frontend_origin.password is not None
):
    raise ValueError(
        "FRONTEND_ORIGIN must be one explicit HTTP(S) origin; wildcards and paths are not allowed."
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=[frontend_origin],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.include_router(buyers_router, prefix="/buyers", tags=["buyers"])
app.include_router(workflow_router)
app.include_router(fairness_router, prefix="/fairness", tags=["fairness"])
app.include_router(
    negotiations_router,
    prefix="/negotiations",
    tags=["negotiations"],
)
app.include_router(vehicles_router, prefix="/vehicles", tags=["vehicles"])


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "message": "Welcome to Suplicit AI",
        "project": "Suplicit AI",
        "status": "running",
    }


@app.get("/health")
def read_health() -> dict[str, str]:
    return {"status": "healthy"}


@app.get("/health/db")
def read_database_health() -> dict[str, str]:
    if engine is None:
        raise HTTPException(
            status_code=503,
            detail="Database connection unavailable",
        )

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Database connection unavailable",
        ) from None

    return {"status": "connected"}