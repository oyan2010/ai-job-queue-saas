import uuid
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.core.database import init_db
from app.queue.broker import QueueBroker


@pytest_asyncio.fixture(autouse=True)
async def setup_test_db():
    await init_db()


@pytest.mark.asyncio
async def test_job_submission_and_priority_routing():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        uid = uuid.uuid4().hex[:6]
        # 1. Register Pro Tenant
        signup_res = await client.post("/api/v1/auth/signup", json={
            "organization_name": f"Pro Studio {uid}",
            "email": f"pro_{uid}@studio.ai",
            "password": "Password123!",
            "tier": "PRO"
        })
        assert signup_res.status_code == 201, signup_res.text
        token = signup_res.json()["access_token"]

        # 2. Submit AI Job
        job_payload = {
            "job_type": "audio_transcription",
            "payload": {
                "audio_url": "https://assets.sample.com/speech.mp3",
                "model_size": "whisper-large-v3",
                "diarization": False
            }
        }
        res = await client.post(
            "/api/v1/jobs",
            headers={"Authorization": f"Bearer {token}"},
            json=job_payload
        )
        assert res.status_code == 202
        job_data = res.json()
        assert job_data["priority"] == "HIGH"
        assert job_data["status"] == "QUEUED"
        assert "websocket_url" in job_data
        assert "sse_url" in job_data

        job_id = job_data["id"]

        # 3. Test job cancellation signal
        cancel_res = await client.post(
            f"/api/v1/jobs/{job_id}/cancel",
            headers={"Authorization": f"Bearer {token}"}
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "CANCELLED"
        assert await QueueBroker.is_cancelled(job_id) is True
