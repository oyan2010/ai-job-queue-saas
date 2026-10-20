import uuid
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.core.database import init_db


@pytest_asyncio.fixture(autouse=True)
async def setup_test_db():
    await init_db()


@pytest.mark.asyncio
async def test_tenant_signup_and_login():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        uid = uuid.uuid4().hex[:6]
        test_email = f"lead_{uid}@nebulalabs.ai"

        # 1. Signup a new Pro Tenant
        signup_payload = {
            "organization_name": f"Nebula Labs {uid}",
            "email": test_email,
            "password": "SecurePassword999!",
            "tier": "PRO"
        }
        res = await client.post("/api/v1/auth/signup", json=signup_payload)
        assert res.status_code == 201, res.text
        data = res.json()
        assert "access_token" in data
        assert data["tier"] == "PRO"
        assert data["credit_balance"] == 2000
        token = data["access_token"]

        # 2. Login with registered credentials
        login_payload = {
            "email": test_email,
            "password": "SecurePassword999!"
        }
        login_res = await client.post("/api/v1/auth/login", json=login_payload)
        assert login_res.status_code == 200
        login_data = login_res.json()
        assert login_data["tenant_id"] == data["tenant_id"]

        # 3. Create programmatic API key
        key_res = await client.post(
            "/api/v1/auth/api-keys",
            headers={"Authorization": f"Bearer {token}"},
            json={"name": "Worker Node Alpha"}
        )
        assert key_res.status_code == 201
        key_data = key_res.json()
        assert key_data["key_prefix"].startswith("omni_live_")
        assert key_data["api_key"] is not None
        raw_key = key_data["api_key"]

        # 4. Authenticate using programmatic X-API-Key header
        me_res = await client.get(
            "/api/v1/tenants/me",
            headers={"X-API-Key": raw_key}
        )
        assert me_res.status_code == 200
        tenant_info = me_res.json()
        assert f"Nebula Labs {uid}" in tenant_info["name"]
