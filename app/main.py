"""CV Tailor API."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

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

frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
frontend_assets = frontend_dist / "assets"
if frontend_assets.is_dir():
    app.mount("/assets", StaticFiles(directory=frontend_assets), name="frontend-assets")


@app.get("/", response_model=None)
async def root() -> dict[str, str] | FileResponse:
    """Serve the dashboard when built, otherwise link to the API docs."""
    frontend_index = frontend_dist / "index.html"
    if frontend_index.is_file():
        return FileResponse(frontend_index)
    return {
        "message": "CV Tailor API",
        "docs": "/docs",
        "redoc": "/redoc",
        "openapi": "/openapi.json",
    }


@app.get("/favicon.svg", include_in_schema=False)
async def favicon() -> FileResponse:
    """Serve the dashboard favicon when the frontend has been built."""
    return FileResponse(frontend_dist / "favicon.svg")
