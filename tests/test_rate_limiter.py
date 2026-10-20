import pytest
from app.core.rate_limiter import RateLimiter


@pytest.mark.asyncio
async def test_sliding_window_rate_limiter():
    tenant_id = "test-tenant-free-123"
    tier = "FREE"  # Limit is 10 requests per minute
    
    # 1. Fire 10 requests -> all should be allowed
    for i in range(10):
        allowed, meta = await RateLimiter.check_rate_limit(tenant_id, tier, window_seconds=60)
        assert allowed is True
        assert meta["limit"] == 10
        assert meta["current"] == i + 1

    # 2. 11th request -> must be rejected (HTTP 429 threshold)
    allowed, meta = await RateLimiter.check_rate_limit(tenant_id, tier, window_seconds=60)
    assert allowed is False
    assert meta["current"] == 11
    assert meta["remaining"] == 0
