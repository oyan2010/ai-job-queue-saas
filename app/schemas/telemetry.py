from typing import Dict, Any, List
from pydantic import BaseModel


class QueueMetric(BaseModel):
    queue_name: str
    pending_jobs: int
    priority_level: str


class WorkerStatus(BaseModel):
    worker_id: str
    status: str
    active_job_id: str | None = None
    tasks_completed: int
    last_heartbeat: float


class SystemHealthResponse(BaseModel):
    status: str
    version: str
    redis_broker_connected: bool
    is_fake_redis_mode: bool
    active_workers: int
    total_queued_jobs: int
    queues: List[QueueMetric]
    system_load: Dict[str, Any]
