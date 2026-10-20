# ⚡ OmniQueue AI — Enterprise Async Generation Service & Multi-Tenant SaaS Engine

[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Redis](https://img.shields.io/badge/Redis-7.0+-DC382D?style=flat&logo=redis&logoColor=white)](https://redis.io)
[![Tests Passing](https://img.shields.io/badge/Tests-100%25%20Passed-10B981?style=flat&logo=pytest&logoColor=white)](#tests)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> **High-Throughput Distributed Task Processing Platform for AI Workloads.**  
> Solves the fundamental production scaling challenge: *"How do you process hundreds of heavy AI audio, video, and image generation requests concurrently without thread blocking, gateway timeouts, or GPU out-of-memory crashes?"*

---

## 🌟 Key Architecture Capabilities

- **🚀 Async Task Ingestion (HTTP 202 Accepted)**: Non-blocking job scheduling responding in $<10\text{ms}$. Eliminates HTTP 504 timeouts on heavy GPU tasks.
- **🏢 Multi-Tenant SaaS Architecture**: Complete tenant isolation, RBAC (Admin, Developer, Viewer), and hashed API keys (`omni_live_...`).
- **🎯 Tier-Based Priority Queues**: Strict multi-lane Redis queuing (`Critical` for Enterprise, `High` for Pro, `Low` for Free) so paying customers jump ahead of free users.
- **⏱️ Redis Sliding-Window Rate Limiting**: Sub-second sliding window eviction using Redis Sorted Sets (`ZSET`), returning standardized `X-RateLimit-*` and `Retry-After` headers.
- **💳 Atomic Credit Ledger & Billing Protection**: Race-condition-proof compute credit check and deduction with immutable transaction audit log.
- **📡 Real-Time Telemetry (WebSockets + SSE)**: Instant streaming of step-by-step pipeline progress ($0\% \rightarrow 100\%$) and logs via Redis Pub/Sub.
- **🛡️ Industrial Resilience**: Circuit Breaker pattern, exponential backoff retries with jitter, Dead Letter Queue (DLQ), and in-flight job cancellation.
- **💻 Zero-Config Local Dev**: Intelligent broker failover — connects to production Redis 7 when available, or automatically activates high-fidelity in-memory `fakeredis` for instant local execution.
- **🎛️ Live Cockpit Dashboard**: Embedded dark-tech Web UI with real-time queue monitors, task launcher, and live WebSocket telemetry.

---

## 📊 System Architecture

```
                                  ┌───────────────────────────┐
                                  │   Clients / Webhooks UI   │
                                  └─────────────┬─────────────┘
                                                │
                 ┌──────────────────────────────┴──────────────────────────────┐
                 │ (1) POST /api/v1/jobs (<10ms)                               │ (5) WebSocket / SSE Stream
                 ▼                                                             ▲     (Sub-millisecond latency)
    ┌─────────────────────────┐                                                │
    │  FastAPI Gateway Layer  │                                                │
    │  • JWT / API Key Auth   │                                                │
    │  • Sliding-Window Rate  │                                                │
    │  • Atomic Quota Deduct  │                                                │
    └────────────┬────────────┘                                                │
                 │ (2) Push Job ID                                             │
                 ▼                                                             │
    ┌─────────────────────────────────────────────────────────┐                │
    │                   Redis Priority Broker                 │                │
    │  ┌───────────────────────┐  ┌────────────────────────┐  │                │
    │  │ Critical (Enterprise) │  │ High Priority (Pro)    │  │                │
    │  └───────────────────────┘  └────────────────────────┘  │                │
    │  ┌───────────────────────┐  ┌────────────────────────┐  │                │
    │  │ Low Priority (Free)   │  │ Dead Letter Queue(DLQ) │  │                │
    │  └───────────────────────┘  └────────────────────────┘  │                │
    └────────────┬────────────────────────────▲───────────────┘                │
                 │ (3) O(1) Priority BRPOP    │ (Poison tasks)                 │
                 ▼                            │                                │
    ┌─────────────────────────────────────────┴───────────────┐                │
    │               Distributed Async Worker Pool             │                │
    │  • Worker 1 (Audio: Whisper / AuCut)                    │                │
    │  • Worker 2 (Video: OVTX / LivePortrait)                ├────────────────┘
    │  • Worker 3 (Image: Rembg Cutout)                       │ (4) Publish Progress Events
    │  • Circuit Breaker + Timeout Guard + Exponential Retry  │     to Redis Pub/Sub
    └────────────────────────────┬────────────────────────────┘
                                 │
                                 ▼ (6) Write Status & Result
                    ┌─────────────────────────┐
                    │ Async Database Storage  │
                    │ SQLite / PostgreSQL     │
                    └─────────────────────────┘
```

---

## 🛠️ Tech Stack & Distributed Tools

| Layer | Technologies Used |
| :--- | :--- |
| **API Gateway** | FastAPI, Starlette, Uvicorn, Pydantic v2 |
| **Distributed Broker** | Redis 7, Redis Pub/Sub, Celery / ARQ architecture, Fakeredis |
| **Persistence** | SQLAlchemy 2.0 (Async), aiosqlite, asyncpg-ready |
| **Authentication & RBAC**| PyJWT, Passlib, Bcrypt, Cryptographic SHA-256 API Key hashing |
| **Streaming Telemetry** | WebSockets (`ws://`), Server-Sent Events (`text/event-stream`) |
| **Testing & QA** | Pytest, Pytest-asyncio, HTTPX ASGI Transport |
| **DevOps & Containers** | Docker, Docker Compose, Multi-stage builds |

---

## 🚀 Quickstart: Run in 60 Seconds

### Option A: Direct Local Boot (Zero Dependencies Required)
No Redis or Docker installation needed — our engine detects your environment and automatically initializes the in-memory broker!

```bash
# 1. Clone repository
git clone https://github.com/your-username/ai-job-queue-saas.git
cd ai-job-queue-saas

# 2. Install dependencies
pip install -r requirements.txt

# 3. Launch application
python -m app.main
```

Open your browser at:
- **Interactive SaaS Cockpit**: [http://localhost:8000](http://localhost:8000)
- **Swagger API Documentation**: [http://localhost:8000/docs](http://localhost:8000/docs)

---

### Option B: Production Docker Compose
```bash
docker-compose up --build
```
This boots:
1. `api`: FastAPI application on port 8000
2. `redis`: Redis 7 Alpine with persistence on port 6379
3. `worker`: Autonomous worker container consuming tasks

---

## 🧪 Automated Test Suite

Run the full end-to-end test suite verifying rate limiting, priority queues, quota protection, and authentication:

```bash
pytest -v
```

Output:
```
tests/test_auth.py::test_tenant_signup_and_login PASSED             [ 25%]
tests/test_credit_ledger.py::test_credit_quota_and_ledger PASSED    [ 50%]
tests/test_queue.py::test_job_submission_and_priority_routing PASSED[ 75%]
tests/test_rate_limiter.py::test_sliding_window_rate_limiter PASSED [100%]

============================== 4 passed in 8.88s ==============================
```

---

## 📖 API Usage Guide

### 1. Submit an Asynchronous AI Job
```bash
curl -X POST "http://localhost:8000/api/v1/jobs" \
  -H "Authorization: Bearer <YOUR_ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "job_type": "audio_transcription",
    "payload": {
      "audio_url": "https://assets.sample.com/speech.mp3",
      "model_size": "whisper-large-v3",
      "language": "ur",
      "diarization": true
    }
  }'
```

**Response (HTTP 202 Accepted in 6ms):**
```json
{
  "id": "e8a2a0d9-b4f7-41ec-8c43-f112e4313d10",
  "tenant_id": "8bb38054-c918-4d51-9331-50eef533c7df",
  "job_type": "audio_transcription",
  "status": "QUEUED",
  "priority": "HIGH",
  "progress": 0,
  "websocket_url": "ws://localhost:8000/api/v1/ws/jobs/e8a2a0d9-b4f7-41ec-8c43-f112e4313d10",
  "sse_url": "http://localhost:8000/api/v1/sse/jobs/e8a2a0d9-b4f7-41ec-8c43-f112e4313d10"
}
```

### 2. Stream Live Progress via WebSockets
```javascript
const ws = new WebSocket("ws://localhost:8000/api/v1/ws/jobs/e8a2a0d9-b4f7-41ec-8c43-f112e4313d10");

ws.onmessage = (event) => {
  const data = JSON.parse(event.data);
  console.log(`[${data.progress}%] ${data.message}`);
};
```

---

## 📚 Deep Dive System Design Documentation

For a comprehensive explanation of architectural decisions, failure recovery, and top interview questions:
👉 Read [**ARCHITECTURE.md**](./ARCHITECTURE.md)
