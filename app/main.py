import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.config import settings
from app.core.database import init_db
from app.core.redis import get_redis_client, close_redis_client
from app.queue.worker import global_worker_manager
from app.api.v1 import api_router

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("omniqueue.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application Lifespan Events.
    1. Runs database schema migrations/initialization.
    2. Initializes Redis broker connection (or activates in-memory fallback).
    3. Starts concurrent async worker pool.
    4. Handles graceful teardown on process termination.
    """
    logger.info("Initializing OmniQueue AI SaaS Engine...")
    
    # 1. Init Database
    await init_db()
    logger.info("Database schema verified.")

    # 2. Init Redis Broker
    await get_redis_client()

    # 3. Spawn Distributed Worker Pool
    global_worker_manager.start_all()
    logger.info("Worker pool ready to process async generation tasks.")

    yield

    # Shutdown sequence
    logger.info("Initiating graceful shutdown sequence...")
    await global_worker_manager.stop_all()
    await close_redis_client()
    logger.info("OmniQueue AI Engine halted cleanly.")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="""
    ## Distributed Async AI Task Queue & Multi-Tenant SaaS Engine
    
    Built for high-concurrency AI generation workloads (Audio Transcription, Video Animation, Image Cutout).
    
    ### Key Architecture Features:
    * **Async Generation Service**: Handles 100+ concurrent requests without HTTP thread blocking.
    * **Multi-Tenant SaaS**: Tenant isolation, RBAC (Admin, Dev), and API Keys.
    * **Tier-Based Priority Queuing**: Enterprise (Critical) & Pro (High) tasks jump ahead of Free tier.
    * **Rate Limiting**: Redis Sliding-Window counter with HTTP 429 backoff headers.
    * **Atomic Credit Ledger**: Check-and-deduct compute quota to prevent race conditions.
    * **Real-Time Telemetry**: Bi-directional WebSockets & Server-Sent Events (SSE) streaming progress.
    * **Resilience**: Exponential backoff retries, Dead Letter Queue (DLQ), and Circuit Breaker.
    """,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc"
)

# Enable CORS for frontend clients
allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000"
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Include API v1 Router
app.include_router(api_router, prefix=settings.API_V1_STR)

# Mount Static Dashboard
static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/", include_in_schema=False)
async def serve_dashboard():
    """Serve the interactive SaaS Dashboard and real-time cockpit."""
    index_file = static_dir / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "OmniQueue AI Engine is running. Visit /docs for OpenAPI specs."}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
