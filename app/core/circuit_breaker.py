import time
import logging
from typing import Optional

logger = logging.getLogger("omniqueue.circuit_breaker")


class CircuitBreakerOpenException(Exception):
    """Raised when the circuit breaker is open and refusing execution."""
    pass


class CircuitBreaker:
    """
    In-memory / Distributed Circuit Breaker Pattern.
    Prevents cascading failure when an external model inference service crashes.
    Transitions: CLOSED -> OPEN -> HALF-OPEN -> CLOSED.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_time_seconds: int = 30
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_time = recovery_time_seconds
        
        self.failure_count = 0
        self.last_failure_time: Optional[float] = None
        self.state = "CLOSED"  # CLOSED, OPEN, HALF-OPEN

    def record_success(self) -> None:
        """Reset failure counter on healthy completion."""
        if self.state != "CLOSED":
            logger.info(f"CircuitBreaker [{self.name}] recovered! State transitioning to CLOSED.")
        self.failure_count = 0
        self.state = "CLOSED"

    def record_failure(self) -> None:
        """Increment failure counter and trip breaker if threshold reached."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        logger.warning(
            f"CircuitBreaker [{self.name}] failure recorded. Count: {self.failure_count}/{self.failure_threshold}"
        )
        if self.failure_count >= self.failure_threshold:
            self.state = "OPEN"
            logger.error(f"CircuitBreaker [{self.name}] TRIPPED to OPEN! Fast-failing incoming tasks.")

    def check_state(self) -> None:
        """Check if request can proceed or must be rejected."""
        if self.state == "CLOSED":
            return

        now = time.time()
        if self.state == "OPEN":
            if self.last_failure_time and (now - self.last_failure_time) > self.recovery_time:
                self.state = "HALF-OPEN"
                logger.info(f"CircuitBreaker [{self.name}] entered HALF-OPEN state (canary trial).")
                return
            raise CircuitBreakerOpenException(
                f"Model service '{self.name}' is temporarily unavailable. Circuit breaker is OPEN."
            )


# Global circuit breakers for AI subsystems
audio_breaker = CircuitBreaker("ai_audio_worker", failure_threshold=4, recovery_time_seconds=20)
video_breaker = CircuitBreaker("ai_video_worker", failure_threshold=3, recovery_time_seconds=30)
image_breaker = CircuitBreaker("ai_image_worker", failure_threshold=5, recovery_time_seconds=15)
