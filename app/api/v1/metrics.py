import os
import psutil
from fastapi import APIRouter
from app.queue.broker import QueueBroker
from app.queue.worker import global_worker_manager
from app.core.redis import is_using_fake_redis
from app.schemas.telemetry import SystemHealthResponse, QueueMetric
from app.config import settings

router = APIRouter()


@router.get("", response_model=SystemHealthResponse)
async def get_system_telemetry():
    """
    Live system telemetry & distributed queue monitoring.
    Exposes worker status, pending queues depth, and memory consumption.
    """
    queue_metrics_raw = await QueueBroker.get_queue_metrics()
    workers_raw = global_worker_manager.get_stats()
    
    total_queued = sum(q["pending_jobs"] for q in queue_metrics_raw if "dead_letter" not in q["queue_name"])

    # System memory / CPU
    process = psutil.Process(os.getpid())
    memory_info = process.memory_info()

    return SystemHealthResponse(
        status="HEALTHY",
        version=settings.VERSION,
        redis_broker_connected=True,
        is_fake_redis_mode=is_using_fake_redis(),
        active_workers=len(workers_raw),
        total_queued_jobs=total_queued,
        queues=[
            QueueMetric(
                queue_name=q["queue_name"],
                pending_jobs=q["pending_jobs"],
                priority_level=q["priority_level"]
            )
            for q in queue_metrics_raw
        ],
        system_load={
            "cpu_percent": psutil.cpu_percent(),
            "process_memory_mb": round(memory_info.rss / (1024 * 1024), 2),
            "worker_concurrency": settings.WORKER_CONCURRENCY
        }
    )
