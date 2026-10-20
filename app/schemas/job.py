from datetime import datetime
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field, ConfigDict


class JobCreateRequest(BaseModel):
    job_type: str = Field(
        ...,
        json_schema_extra={"example": "audio_transcription"},
        description="Type of AI job: audio_transcription, video_face_anim, video_upscale, image_bg_removal, llm_enrichment"
    )
    payload: Dict[str, Any] = Field(
        ...,
        json_schema_extra={"example": {
            "audio_url": "https://assets.example.com/interview.mp3",
            "model_size": "whisper-large-v3",
            "language": "ur",
            "diarization": True
        }},
        description="Payload parameters passed to the async generation worker"
    )
    webhook_url: Optional[str] = Field(
        default=None,
        json_schema_extra={"example": "https://api.yourdomain.com/webhooks/omni"},
        description="Optional webhook endpoint to receive notification when job finishes"
    )


class JobResponse(BaseModel):
    id: str
    tenant_id: str
    job_type: str
    status: str
    priority: str
    progress: int
    payload: Dict[str, Any]
    result: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    retry_count: int
    max_retries: int
    execution_time_seconds: float
    webhook_url: Optional[str]
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    
    # Live streaming connection URLs
    websocket_url: str
    sse_url: str

    model_config = ConfigDict(from_attributes=True)


class JobProgressUpdate(BaseModel):
    job_id: str
    status: str
    progress: int
    step_description: str
    eta_seconds: Optional[int] = None
    timestamp: float


class JobListResponse(BaseModel):
    total: int
    page: int
    limit: int
    jobs: List[JobResponse]
