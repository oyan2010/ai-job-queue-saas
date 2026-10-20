import asyncio
import json
import logging
import random
import time
import uuid
import httpx
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from sqlalchemy import select
from app.core.database import AsyncSessionLocal
from app.models.job import Job
from app.queue.broker import QueueBroker
from app.queue.tasks import TASK_REGISTRY
from app.queue.tasks.base import TaskCancelledException
from app.config import settings

logger = logging.getLogger("omniqueue.worker")


class AsyncWorker:
    """
    Distributed Task Consumer.
    Fetches jobs from Redis Priority Queues, executes heavy AI pipeline tasks,
    handles real-time progress broadcast, retries with exponential backoff,
    dead-letter queue routing, and webhook delivery.
    """

    def __init__(self, worker_id: Optional[str] = None):
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:6]}"
        self.is_running = False
        self.tasks_completed = 0
        self.active_job_id: Optional[str] = None
        self.last_heartbeat = time.time()

    async def start(self) -> None:
        """Start worker consumption loop."""
        self.is_running = True
        logger.info(f"[{self.worker_id}] Async worker spawned and listening for priority jobs...")
        
        while self.is_running:
            self.last_heartbeat = time.time()
            try:
                # 1. Pop next job with strict priority order
                pop_result = await QueueBroker.pop_next_job(timeout=1)
                if not pop_result:
                    await asyncio.sleep(0.1)
                    continue

                queue_name, job_id = pop_result
                self.active_job_id = job_id
                logger.info(f"[{self.worker_id}] Claimed job {job_id} from {queue_name}")

                # 2. Process task
                await self.process_job(job_id)

            except asyncio.CancelledError:
                logger.info(f"[{self.worker_id}] Worker loop received cancellation request.")
                break
            except Exception as exc:
                logger.error(f"[{self.worker_id}] Unexpected error in worker loop: {exc}", exc_info=True)
                await asyncio.sleep(1)
            finally:
                self.active_job_id = None

        logger.info(f"[{self.worker_id}] Worker stopped. Total tasks processed: {self.tasks_completed}")

    def stop(self) -> None:
        """Signal worker to stop consuming."""
        self.is_running = False

    async def process_job(self, job_id: str) -> None:
        """Execute and monitor a single AI job."""
        async with AsyncSessionLocal() as session:
            stmt = select(Job).where(Job.id == job_id)
            result = await session.execute(stmt)
            job = result.scalar_one_or_none()

            if not job:
                logger.warning(f"[{self.worker_id}] Job {job_id} not found in database.")
                return

            # Check if cancelled before starting
            if await QueueBroker.is_cancelled(job_id):
                job.status = "CANCELLED"
                job.error_message = "Task cancelled by client prior to execution."
                await session.commit()
                await QueueBroker.broadcast_progress(job_id, 0, "CANCELLED", "Task cancelled.")
                return

            # Transition to PROCESSING
            job.status = "PROCESSING"
            job.started_at = datetime.now(timezone.utc)
            await session.commit()

            start_clock = time.time()
            task_cls = TASK_REGISTRY.get(job.job_type)

            if not task_cls:
                job.status = "FAILED"
                job.error_message = f"Unknown job type: '{job.job_type}'"
                await session.commit()
                await QueueBroker.push_to_dlq(job_id, job.error_message)
                return

            try:
                payload_dict = json.loads(job.payload) if isinstance(job.payload, str) else job.payload
                task_instance = task_cls(job_id=job.id, payload=payload_dict)

                # Execute with timeout guard
                result_data = await asyncio.wait_for(
                    task_instance.run(),
                    timeout=settings.DEFAULT_JOB_TIMEOUT_SECONDS
                )

                # Job Completed successfully
                exec_time = round(time.time() - start_clock, 3)
                job.status = "COMPLETED"
                job.progress = 100
                job.result = json.dumps(result_data)
                job.execution_time_seconds = exec_time
                job.completed_at = datetime.now(timezone.utc)
                await session.commit()

                self.tasks_completed += 1
                logger.info(f"[{self.worker_id}] Job {job.id} COMPLETED in {exec_time}s")

                # Broadcast final COMPLETED event
                await QueueBroker.broadcast_progress(
                    job_id=job.id,
                    progress=100,
                    status="COMPLETED",
                    message="Job processing finished successfully.",
                    extra=result_data
                )

                # Deliver webhook if configured
                if job.webhook_url:
                    asyncio.create_task(self.deliver_webhook(job.id, job.webhook_url, result_data))

            except TaskCancelledException as ce:
                job.status = "CANCELLED"
                job.error_message = str(ce)
                await session.commit()
                await QueueBroker.broadcast_progress(job.id, job.progress, "CANCELLED", str(ce))

            except asyncio.TimeoutError:
                logger.error(f"[{self.worker_id}] Job {job.id} timed out after {settings.DEFAULT_JOB_TIMEOUT_SECONDS}s")
                await self.handle_failure(session, job, "Execution timed out exceeding SLA limit.")

            except Exception as exc:
                logger.error(f"[{self.worker_id}] Job {job.id} failed with error: {exc}")
                await self.handle_failure(session, job, str(exc))

    async def handle_failure(self, session, job: Job, error_reason: str) -> None:
        """Handle retry with exponential backoff or dead-letter queue routing."""
        job.retry_count += 1
        
        if job.retry_count < job.max_retries:
            # Exponential backoff with jitter: 2^retry + jitter
            delay = (2 ** job.retry_count) + random.uniform(0.5, 2.0)
            logger.warning(
                f"[{self.worker_id}] Scheduling retry {job.retry_count}/{job.max_retries} for Job {job.id} in {delay:.1f}s"
            )
            job.status = "QUEUED"
            job.error_message = f"Attempt {job.retry_count} failed: {error_reason}. Retrying..."
            await session.commit()

            await QueueBroker.broadcast_progress(
                job.id,
                job.progress,
                "RETRYING",
                f"Attempt {job.retry_count} failed. Backing off for {delay:.1f}s..."
            )

            # Re-enqueue after backoff
            await asyncio.sleep(delay)
            queue_name = settings.TIER_SPECS.get(job.priority, {}).get("queue_name", "queue:low_priority")
            await QueueBroker.enqueue_job(queue_name, job.id)
        else:
            # Exceeded retries -> Dead Letter Queue
            job.status = "FAILED"
            job.error_message = f"Exceeded max retries ({job.max_retries}). Last error: {error_reason}"
            job.completed_at = datetime.now(timezone.utc)
            await session.commit()

            await QueueBroker.push_to_dlq(job.id, job.error_message)
            await QueueBroker.broadcast_progress(
                job.id,
                job.progress,
                "FAILED",
                f"Task failed permanently: {job.error_message}"
            )

    async def deliver_webhook(self, job_id: str, webhook_url: str, result_data: Dict[str, Any]) -> None:
        """Send asynchronous webhook notification with payload to subscriber URL."""
        payload = {
            "event": "job.completed",
            "job_id": job_id,
            "timestamp": time.time(),
            "data": result_data
        }
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(webhook_url, json=payload)
                logger.info(f"Webhook delivered for job {job_id} to {webhook_url} (HTTP {resp.status_code})")
        except Exception as exc:
            logger.warning(f"Failed to deliver webhook for job {job_id} to {webhook_url}: {exc}")


class WorkerManager:
    """Manages worker pool lifecycle within application context."""

    def __init__(self, concurrency: int = settings.WORKER_CONCURRENCY):
        self.concurrency = concurrency
        self.workers: List[AsyncWorker] = []
        self.tasks: List[asyncio.Task] = []

    def start_all(self) -> None:
        """Spawn worker coroutines."""
        for i in range(self.concurrency):
            worker = AsyncWorker(worker_id=f"worker-{i+1}")
            self.workers.append(worker)
            task = asyncio.create_task(worker.start())
            self.tasks.append(task)
        logger.info(f"WorkerManager started {self.concurrency} concurrent async workers.")

    async def stop_all(self) -> None:
        """Gracefully terminate all workers."""
        for w in self.workers:
            w.stop()
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.workers.clear()
        self.tasks.clear()
        logger.info("WorkerManager successfully halted all workers.")

    def get_stats(self) -> List[Dict[str, Any]]:
        """Return live telemetry for all workers."""
        return [
            {
                "worker_id": w.worker_id,
                "status": "BUSY" if w.active_job_id else "IDLE",
                "active_job_id": w.active_job_id,
                "tasks_completed": w.tasks_completed,
                "last_heartbeat": round(w.last_heartbeat, 1)
            }
            for w in self.workers
        ]


global_worker_manager = WorkerManager()
