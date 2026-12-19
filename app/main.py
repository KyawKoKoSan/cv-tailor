"""CV Tailor API."""

from fastapi import FastAPI

from app import __version__
from app.applications.routes import router as applications_router
from app.batches.routes import router as batches_router
from app.jobs.routes import router as jobs_router
from app.match.routes import router as matches_router
from app.profile.routes import router as profile_router
from app.rewrite.routes import router as rewrite_router
from app.usage.routes import router as usage_router

app = FastAPI(
    title="CV Tailor",
    version=__version__,
    description="Turn a CV and a pasted job into an explainable match and an editable CV.",
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
)
app.include_router(profile_router, tags=["Profile"])
app.include_router(jobs_router)
app.include_router(matches_router)
app.include_router(rewrite_router)
app.include_router(applications_router)
app.include_router(batches_router)
app.include_router(usage_router)


@app.get("/")
async def root() -> dict[str, str]:
    """Links to the API list."""
    return {
        "message": "CV Tailor API",
        "docs": "/docs",
        "redoc": "/redoc",
        "openapi": "/openapi.json",
    }
