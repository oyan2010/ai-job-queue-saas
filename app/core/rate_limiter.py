import time
from typing import Tuple, Dict, Any
from fastapi import HTTPException, status
from app.core.redis import get_redis_client
from app.config import settings


class RateLimiter:
    """
    Production-grade Redis Sliding Window Rate Limiter.
    Tracks requests per tenant using Redis sorted sets (ZSET).
    Timestamp is the score, allowing fine-grained sub-second sliding window eviction.
    """

    @classmethod
    async def check_rate_limit(
        cls,
        tenant_id: str,
        tier: str,
        window_seconds: int = 60
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Check whether the tenant has exceeded their tier's rate limit.
        Returns:
            (is_allowed, metadata_dict)
        """
        redis = await get_redis_client()
        now = time.time()
        clear_before = now - window_seconds
        
        tier_spec = settings.TIER_SPECS.get(tier.upper(), settings.TIER_SPECS["FREE"])
        max_requests = tier_spec["rate_limit_per_minute"]
        
        key = f"ratelimit:{tenant_id}"
        pipe = redis.pipeline()
        
        # 1. Remove timestamps older than window
        pipe.zremrangebyscore(key, 0, clear_before)
        # 2. Count current elements in window
        pipe.zcard(key)
        # 3. Add current request with high-precision unique identifier
        req_token = f"{now}:{time.perf_counter_ns()}"
        pipe.zadd(key, {req_token: now})
        # 4. Set TTL so idle keys clean up automatically
        pipe.expire(key, window_seconds + 5)
        
        results = await pipe.execute()
        current_count = results[1]
        
        remaining = max(0, max_requests - current_count - 1)
        reset_time = int(now + window_seconds)
        
        meta = {
            "limit": max_requests,
            "current": current_count + 1,
            "remaining": remaining,
            "reset": reset_time,
            "tier": tier.upper()
        }
        
        if current_count >= max_requests:
            return False, meta
            
        return True, meta


async def enforce_rate_limit(tenant_id: str, tier: str) -> Dict[str, Any]:
    """Dependency / Helper to enforce rate limit and raise HTTP 429 if exceeded."""
    allowed, meta = await RateLimiter.check_rate_limit(tenant_id, tier)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error": "Rate limit exceeded for current tier",
                "tier": meta["tier"],
                "limit": meta["limit"],
                "window": "60 seconds",
                "retry_after_seconds": meta["reset"] - int(time.time()),
                "upgrade_hint": "Upgrade to PRO or ENTERPRISE for higher throughput and priority queuing."
            },
            headers={
                "X-RateLimit-Limit": str(meta["limit"]),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(meta["reset"]),
                "Retry-After": str(max(1, meta["reset"] - int(time.time())))
            }
        )
    return meta
