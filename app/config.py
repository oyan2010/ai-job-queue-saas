import os
from typing import Dict, Any
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    PROJECT_NAME: str = "OmniQueue AI - Async Generation & Multi-Tenant SaaS"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    DEBUG: bool = True
    ENVIRONMENT: str = "development"

    # Security & Tokens
    JWT_SECRET_KEY: str = "b6a84f509c2e431da294c798031d17967b07e59b2075fcfda4a4a581452eb8c1"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./omniqueue.db"

    # Redis Broker
    REDIS_URL: str = "redis://localhost:6379/0"
    USE_FAKE_REDIS_FALLBACK: bool = True

    # Multi-tenant Tier Specifications
    TIER_SPECS: Dict[str, Dict[str, Any]] = {
        "FREE": {
            "name": "Free Starter",
            "rate_limit_per_minute": 10,
            "max_concurrent_jobs": 2,
            "queue_name": "queue:low_priority",
            "initial_credits": 100,
            "priority_weight": 1,
            "can_webhook": False,
        },
        "PRO": {
            "name": "Pro Developer",
            "rate_limit_per_minute": 60,
            "max_concurrent_jobs": 8,
            "queue_name": "queue:high_priority",
            "initial_credits": 2000,
            "priority_weight": 5,
            "can_webhook": True,
        },
        "ENTERPRISE": {
            "name": "Enterprise Dedicated",
            "rate_limit_per_minute": 300,
            "max_concurrent_jobs": 30,
            "queue_name": "queue:critical_priority",
            "initial_credits": 25000,
            "priority_weight": 10,
            "can_webhook": True,
        }
    }

    # Job Cost in Credits
    JOB_CREDIT_COSTS: Dict[str, int] = {
        "audio_transcription": 5,     # Whisper style
        "audio_stem_separation": 10,  # AuCut style
        "video_face_anim": 25,        # OVTX / LivePortrait style
        "video_upscale": 30,          # Video 4K upscaler
        "image_bg_removal": 2,        # Rembg bulk
        "llm_enrichment": 3,          # Prompt parsing / summarization
    }

    # Worker Settings
    WORKER_CONCURRENCY: int = 4
    MAX_JOB_RETRIES: int = 3
    DEFAULT_JOB_TIMEOUT_SECONDS: int = 300
    WORKER_HEARTBEAT_INTERVAL: int = 5


settings = Settings()
