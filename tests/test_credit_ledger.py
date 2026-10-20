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
async def test_credit_quota_and_ledger():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        uid = uuid.uuid4().hex[:6]
        # 1. Register Free Tenant (starts with 100 credits)
        signup_res = await client.post("/api/v1/auth/signup", json={
            "organization_name": f"Credit Test Org {uid}",
            "email": f"credit_{uid}@test.ai",
            "password": "Password123!",
            "tier": "FREE"
        })
        assert signup_res.status_code == 201, signup_res.text
        token = signup_res.json()["access_token"]

        # 2. Check initial balance
        me_res = await client.get("/api/v1/tenants/me", headers={"Authorization": f"Bearer {token}"})
        assert me_res.json()["credit_balance"] == 100

        # 3. Submit video generation job (costs 25 credits)
        job_res = await client.post(
            "/api/v1/jobs",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "job_type": "video_face_anim",
                "payload": {"source": "img.png"}
            }
        )
        assert job_res.status_code == 202

        # 4. Check that balance was deducted to 75
        me_res2 = await client.get("/api/v1/tenants/me", headers={"Authorization": f"Bearer {token}"})
        assert me_res2.json()["credit_balance"] == 75

        # 5. Check ledger audit trail
        ledger_res = await client.get("/api/v1/tenants/ledger", headers={"Authorization": f"Bearer {token}"})
        assert ledger_res.status_code == 200
        entries = ledger_res.json()
        assert len(entries) >= 2
        # Most recent entry should be deduction of -25
        assert entries[0]["credits_change"] == -25
        assert entries[0]["balance_after"] == 75
