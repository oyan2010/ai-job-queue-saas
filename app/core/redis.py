import json
import logging
from typing import Optional, Any
import redis.asyncio as aioredis
from app.config import settings

logger = logging.getLogger("omniqueue.redis")

_redis_client: Optional[aioredis.Redis] = None
_is_fake_redis: bool = False


async def get_redis_client() -> aioredis.Redis:
    """
    Get or create an async Redis connection.
    Features automated failover: If the primary Redis daemon is unreachable
    (common in local dev on Windows), it gracefully spins up an in-memory
    FakeRedis instance so everything functions with zero external dependencies.
    """
    global _redis_client, _is_fake_redis
    if _redis_client is not None:
        return _redis_client

    try:
        client = aioredis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_timeout=1.5,
            socket_connect_timeout=1.5
        )
        # Test connection
        await client.ping()
        _redis_client = client
        _is_fake_redis = False
        logger.info(f"Connected to production Redis broker at: {settings.REDIS_URL}")
    except Exception as exc:
        if settings.USE_FAKE_REDIS_FALLBACK:
            import fakeredis.aioredis
            logger.warning(
                f"External Redis connection failed ({exc}). "
                "Activating high-fidelity Async FakeRedis in-memory broker."
            )
            # Create a shared fake server so all connections share state
            fake_server = fakeredis.FakeServer()
            _redis_client = fakeredis.aioredis.FakeRedis(
                server=fake_server,
                decode_responses=True
            )
            _is_fake_redis = True
        else:
            raise exc

    return _redis_client


async def close_redis_client() -> None:
    """Gracefully close Redis connection pool."""
    global _redis_client
    if _redis_client is not None:
        try:
            await _redis_client.close()
        except Exception:
            pass
        _redis_client = None


def is_using_fake_redis() -> bool:
    """Returns True if the system is operating in simulated in-memory Redis mode."""
    return _is_fake_redis


async def publish_event(channel: str, message: dict) -> int:
    """Publish a JSON-encoded event to a Redis Pub/Sub channel."""
    client = await get_redis_client()
    payload = json.dumps(message)
    return await client.publish(channel, payload)
