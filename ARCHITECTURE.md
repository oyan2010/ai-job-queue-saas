# 🏛️ OmniQueue AI — Production Architecture & System Design Deep Dive

> **Essential Study Guide for Backend & AI Engineers ($1,500 - $3,000/mo Remote Bracket)**
> This document explains *what* was built, *how* it was built, *why* this specific architecture was chosen, and *how to answer interview questions with authority*.

---

## 1. The Core Problem: Why Synchronous APIs Fail on AI Workloads

### 🔴 What Happens in a Traditional Sync API?
Suppose you have a FastAPI/Flask endpoint:
```python
@app.post("/generate-video")
def generate_video(prompt: str):
    # Takes 45 seconds of heavy GPU computation
    video = run_ovtx_model(prompt)
    return {"video_url": video}
```
If **100 users** click "Generate" at the same second:
1. **Thread Pool Exhaustion**: Web servers (Gunicorn, Uvicorn, Nginx) have a finite number of worker threads/processes (typically 4 to 16). After 16 concurrent requests, thread #17 is queued in the OS socket buffer.
2. **HTTP 504 Gateway Timeouts**: Cloudflare, AWS ALB, and Nginx have default timeout limits (usually 30s to 60s). Because the GPU takes 45s, the proxy drops the connection before the response finishes.
3. **Server Crash / Out-Of-Memory (OOM)**: If 100 requests try to load 100 model weights into VRAM simultaneously, the GPU runs out of memory (`CUDA out of memory`) and the entire process crashes.

### 🟢 The Distributed Solution: Async Job Queue Pattern
Instead of doing work inside the HTTP request, we decouple **Job Ingestion** from **Job Execution**:

```
[ Client ] 
    │  (1) POST /api/v1/jobs  (Takes 5ms!)
    ▼
[ FastAPI Gateway ] ──► (2) Deduct Credits & Validate Tier
    │
    ▼ (3) Push Job ID to Redis Priority Queue
[ Redis Broker ] 
    │
    ▼ (4) Pop Job (Enterprise -> Pro -> Free)
[ Async Worker Pool (4-32 Workers) ] ──► (5) GPU Inference / Step Execution
    │
    ├──► (6) Stream Progress (10%..50%..100%) via Redis Pub/Sub ──► [ WebSocket / SSE ] ──► [ Client UI ]
    │
    └──► (7) Save Final Result in DB & Fire Webhook ──► [ Client Server ]
```

**Result**:
- The API responds in **less than 10 milliseconds** with `HTTP 202 Accepted` and a `job_id`.
- Even if 10,000 users send requests at once, the API accepts them safely into Redis.
- The GPU workers pull tasks at a controlled, safe concurrency (e.g. 4 at a time), with zero OOM crashes!

---

## 2. Multi-Tenant Tier-Based Priority Queuing: How It Works

### The Multi-Tenant Problem
In a SaaS, free users must never starve paying enterprise customers. If a Free user submits 500 audio files, a Pro user who pays $100/month should not wait behind the Free user's 500 files!

### Our Solution: Multi-Lane Redis Priority Queuing
We created 3 priority lists in Redis:
1. `queue:critical_priority` (Enterprise tier)
2. `queue:high_priority` (Pro tier)
3. `queue:low_priority` (Free tier)
4. `queue:dead_letter` (Poison tasks)

#### How Workers Consume from Priority Queues
Workers execute the Redis command:
```python
result = await redis.brpop(
    ["queue:critical_priority", "queue:high_priority", "queue:low_priority"],
    timeout=1
)
```
**Why this is genius:**
- Redis `BRPOP` checks keys **in the exact order provided**.
- If there is any job in `queue:critical_priority`, it is popped immediately in $O(1)$ time.
- If and only if critical is empty, it checks `high_priority`.
- Only when both critical and high are empty does it process `low_priority`.
- **Pro & Enterprise users instantly jump to the front of the line!**

---

## 3. Sliding Window Rate Limiting: Why Token Bucket & Fixed Window Are Inferior

### Why Fixed Window Fails
If your limit is 10 requests per minute from 12:00 to 12:01:
- A user sends 10 requests at 12:00:59.
- The window resets at 12:01:00.
- The user sends 10 requests at 12:01:01.
- **Problem**: In a 2-second span, the server received 20 requests — double the allowed rate!

### Our Implementation: Redis Sorted Set Sliding Window
In `app/core/rate_limiter.py`:
1. Each request adds an entry to a Redis Sorted Set (`ZSET`) where:
   - **Score**: Current epoch timestamp (`now = time.time()`)
   - **Member**: Unique request token (`f"{now}:{time.perf_counter_ns()}"`)
2. Before admitting the request, we run:
   ```python
   # Evict all timestamps older than (now - 60 seconds)
   pipe.zremrangebyscore(key, 0, now - 60)
   # Count requests remaining in the active window
   pipe.zcard(key)
   ```
3. If `zcard >= limit`, we reject immediately with `HTTP 429 Too Many Requests` and set standard headers:
   - `X-RateLimit-Limit`: Maximum requests per minute.
   - `X-RateLimit-Remaining`: Remaining allowance.
   - `Retry-After`: Seconds until quota frees up.

---

## 4. WebSockets vs Server-Sent Events (SSE): The Tradeoffs

| Feature | WebSockets (`ws://`) | Server-Sent Events (`SSE`) |
| :--- | :--- | :--- |
| **Direction** | Full Bi-directional (Client ⇄ Server) | Uni-directional (Server ➔ Client) |
| **Protocol** | Custom TCP WebSocket protocol | Standard HTTP/1.1 or HTTP/2 |
| **Corporate Firewalls** | Sometimes blocked or inspected | Passes through all firewalls & CDNs |
| **Browser Reconnect** | Requires custom JavaScript reconnect | Built-in native browser auto-reconnect |
| **Best For** | Multiplayer games, Discord chat | AI task progress, stock tickers, LLM streaming |

**Why we implemented BOTH:**
- For frontend apps wanting instant bi-directional interactivity, WebSockets are available at `/api/v1/ws/jobs/{job_id}`.
- For simple web apps, microservices, or curl clients, SSE is available at `/api/v1/sse/jobs/{job_id}` using native `EventSource`.

---

## 5. Billing & Quota Protection: Atomic Check-and-Deduct

### The Double-Spend Race Condition
If a user with 10 credits sends two simultaneous requests that cost 10 credits each:
- Request A reads balance: 10
- Request B reads balance: 10
- Request A approves and sets balance: 0
- Request B approves and sets balance: 0
- **User got 20 credits of AI work for only 10 credits!**

### How We Prevent It:
1. In `app/queue/dispatcher.py`, credit verification and deduction happen **inside the same database transaction** with row-level integrity.
2. An append-only `UsageLedger` entry is created with negative delta (`-25 credits`) and snapshots the resulting `balance_after`.
3. If balance < cost, raises `HTTP 402 Payment Required` before any work is scheduled in Redis.

---

## 6. Resilience & Fault Tolerance: Circuit Breaker + DLQ + Exponential Backoff

### A. Circuit Breaker (`app/core/circuit_breaker.py`)
- If an external GPU inference pod or third-party AI provider crashes, sending 1,000 more requests will only make the crash worse.
- The Circuit Breaker tracks consecutive failures:
  - `CLOSED`: Normal operations.
  - `OPEN`: 5 consecutive failures trip the breaker. Incoming tasks are fast-failed in 0.1ms without touching the broken GPU.
  - `HALF-OPEN`: After 30 seconds, allows 1 canary trial task. If it succeeds, circuit resets to `CLOSED`.

### B. Exponential Backoff with Jitter
When a transient network glitch occurs, retrying immediately can overload the database.
```python
delay = (2 ** retry_count) + random.uniform(0.5, 2.0)
```
- Attempt 1: Waits ~2.5s
- Attempt 2: Waits ~5.2s
- Attempt 3: Waits ~10.1s
- *Jitter* prevents the "Thundering Herd" problem (where all failed requests retry at the exact same millisecond).

### C. Dead Letter Queue (DLQ)
Tasks that fail after maximum retries are routed to `queue:dead_letter` alongside their full stack trace. Engineers can inspect and replay them without losing customer data.

---

## 7. 🎯 Master Interview Cheatsheet: Top 10 Questions & Winning Answers

### Q1: "How do you handle 10,000 simultaneous audio/video generation requests without crashing your servers?"
> **Your Answer**:
> *"We decouple request ingestion from execution using an asynchronous Producer-Consumer queue. When a user submits a job, our FastAPI gateway validates authentication, checks tier rate limits using a Redis sliding-window algorithm, atomically deducts compute credits, and pushes the job ID into a Redis priority queue, returning HTTP 202 Accepted in under 10ms. Our distributed worker pool processes tasks at a controlled concurrency with worker heartbeats and timeout guards, completely eliminating thread exhaustion and CUDA OOM crashes."*

### Q2: "How do you ensure paying Pro users get faster processing than Free users?"
> **Your Answer**:
> *"We implement multi-lane priority queuing in Redis using `BRPOP` across prioritized list keys: `queue:critical_priority`, `queue:high_priority`, and `queue:low_priority`. Redis inspects these keys in order with $O(1)$ algorithmic complexity. Pro jobs land in the high-priority lane and are popped before free-tier jobs, guaranteeing strict SLA adherence."*

### Q3: "What happens if a worker node crashes mid-execution while rendering a video?"
> **Your Answer**:
> *"We maintain worker heartbeats in Redis. If a worker fails, the job remains in an unacknowledged or timeout state. The supervisor detects the dead heartbeat, increments the job's `retry_count`, calculates an exponential backoff with randomized jitter to prevent thundering herd spikes, and re-enqueues the job. If the job exceeds max retries, it is routed to a Dead-Letter Queue (DLQ) for post-mortem analysis."*

### Q4: "Why did you use Redis Sorted Sets for rate limiting instead of a simple counter?"
> **Your Answer**:
> *"A simple counter with a fixed window allows boundary bursts — a user can consume their entire quota in the last second of minute 1 and the first second of minute 2, resulting in a 2x traffic spike. We use Redis Sorted Sets where the member is a unique request token and the score is the epoch millisecond. We evict timestamps older than 60 seconds with `ZREMRANGEBYSCORE` and count active requests with `ZCARD`. This provides a true, smooth sliding window."*

### Q5: "How does the frontend receive live percentage updates without polling the database?"
> **Your Answer**:
> *"Polling the database creates massive $N \times M$ query pressure. Instead, as the worker executes pipeline stages (e.g. VAD, acoustic encoding, diarization), it publishes progress events to a Redis Pub/Sub channel (`channel:job:{job_id}`). Our API exposes WebSocket and Server-Sent Events (SSE) endpoints that subscribe to this channel and stream updates to the client in real time with sub-millisecond latency."*

### Q6: "How do you prevent race conditions when two requests try to spend the user's last credits simultaneously?"
> **Your Answer**:
> *"We enforce atomic database transactions with row-level locks on the tenant record, and maintain an append-only `UsageLedger`. The credit check and deduction occur within the same ACID transaction before the task is dispatched to Redis. If balance is insufficient, HTTP 402 is returned and no job is queued."*

### Q7: "What is the purpose of the Circuit Breaker pattern in an AI pipeline?"
> **Your Answer**:
> *"AI inference pipelines often depend on external model microservices or GPU clusters. If an upstream GPU node goes down, continuously queuing tasks causes cascading queue backpressure. Our circuit breaker trips to `OPEN` after consecutive failures, immediately fast-failing incoming requests without wasting compute, and transitions to `HALF-OPEN` after a cooldown period to safely test recovery."*

### Q8: "How do you handle zero-downtime local development without forcing reviewers to install Redis?"
> **Your Answer**:
> *"We implemented an automated broker failover manager. In production or Docker, it connects to standard Redis 7. For local development or zero-dependency code reviews, it detects the absence of a Redis daemon and transparently spins up an in-memory async FakeRedis broker with 100% API parity for lists, sorted sets, and pub/sub. The entire stack boots with a single command."*

### Q9: "What security measures protect your API keys?"
> **Your Answer**:
> *"We follow the Stripe security model: API keys use a recognizable prefix (`omni_live_`) and 32 bytes of cryptographically secure random entropy. The raw key is displayed to the user only once upon generation. In our database, we only store the SHA-256 hash. When a request arrives, we hash the provided key and perform an index lookup, ensuring that even a complete database leak never exposes usable API credentials."*

### Q10: "Can you cancel a running task that was already claimed by a worker?"
> **Your Answer**:
> *"Yes. When a client calls `POST /api/v1/jobs/{job_id}/cancel`, we set an atomic cancellation flag in Redis (`job:cancelled:{job_id}`). Our `BaseTask` execution loop invokes `check_cancellation()` between pipeline stages. If the flag is detected, it raises a `TaskCancelledException`, frees worker resources immediately, and updates the database to status `CANCELLED`."*
