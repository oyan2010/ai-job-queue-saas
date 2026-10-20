import abc
import asyncio
import json
import logging
from typing import Dict, Any
from app.queue.broker import QueueBroker

logger = logging.getLogger("omniqueue.task.base")


class TaskCancelledException(Exception):
    """Raised when a task detects it has been aborted by the user."""
    pass


class BaseTask(abc.ABC):
    """
    Abstract Base Class for all AI Generation Tasks.
    Enforces progress reporting, cancellation awareness, and error isolation.
    """

    def __init__(self, job_id: str, payload: Dict[str, Any]):
        self.job_id = job_id
        self.payload = payload

    async def check_cancellation(self) -> None:
        """Poll Redis cancellation registry. Aborts task if cancelled flag exists."""
        if await QueueBroker.is_cancelled(self.job_id):
            logger.info(f"Task {self.job_id} detected cancellation signal. Aborting.")
            raise TaskCancelledException(f"Job {self.job_id} was cancelled by tenant.")

    async def report_progress(
        self,
        progress: int,
        status: str = "PROCESSING",
        message: str = "",
        extra: Dict[str, Any] = None
    ) -> None:
        """
        Stream progress to Redis Pub/Sub for WebSockets & SSE subscribers.
        Also checks for user cancellation.
        """
        await self.check_cancellation()
        await QueueBroker.broadcast_progress(
            job_id=self.job_id,
            progress=progress,
            status=status,
            message=message,
            extra=extra
        )

    @abc.abstractmethod
    async def run(self) -> Dict[str, Any]:
        """
        Execute the task logic and return the result payload.
        Must be implemented by subclasses.
        """
        pass
