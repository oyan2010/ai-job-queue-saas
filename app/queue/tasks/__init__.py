"""AI generation task executors."""
from app.queue.tasks.ai_audio import AudioProcessingTask
from app.queue.tasks.ai_video import VideoProcessingTask
from app.queue.tasks.ai_image import ImageProcessingTask

TASK_REGISTRY = {
    "audio_transcription": AudioProcessingTask,
    "audio_stem_separation": AudioProcessingTask,
    "video_face_anim": VideoProcessingTask,
    "video_upscale": VideoProcessingTask,
    "image_bg_removal": ImageProcessingTask,
    "llm_enrichment": AudioProcessingTask,
}

__all__ = [
    "TASK_REGISTRY",
    "AudioProcessingTask",
    "VideoProcessingTask",
    "ImageProcessingTask"
]
