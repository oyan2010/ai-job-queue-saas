"""API V1 Router definition."""
from fastapi import APIRouter
from app.api.v1 import auth, jobs, tenants, websockets, sse, metrics

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["Authentication & API Keys"])
api_router.include_router(jobs.router, prefix="/jobs", tags=["AI Job Queue"])
api_router.include_router(tenants.router, prefix="/tenants", tags=["Tenants & Billing"])
api_router.include_router(websockets.router, prefix="/ws", tags=["Real-Time WebSockets"])
api_router.include_router(sse.router, prefix="/sse", tags=["Server-Sent Events (SSE)"])
api_router.include_router(metrics.router, prefix="/metrics", tags=["Telemetry & Monitoring"])
