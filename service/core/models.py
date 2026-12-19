from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from .model_catalog import CARAMEL_SUPPORTED, CARAMEL_VOICES
from .setup import voice_asset_ids


Tone = Literal["normal", "thinking", "happy", "excited", "serious", "shout"]
JobId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]+$", max_length=255)]


class SpeechSettings(BaseModel):
    voice: str = "af_bella"
    rate: float = 1.0
    format: str = "mp3"
    tone: Tone = "normal"

    def voice_options(self) -> dict:
        return {"tone": self.tone} if self.voice in CARAMEL_VOICES else {}

    @model_validator(mode="after")
    def validate_voice(self):
        if self.voice in CARAMEL_VOICES:
            if not CARAMEL_SUPPORTED:
                raise ValueError("Caramel-2 requires the Apple Silicon MLX runtime")
            if not 0.5 <= self.rate <= 2.0:
                raise ValueError("Caramel-2 rate must be between 0.5 and 2.0")
        elif self.tone != "normal":
            raise ValueError("Tone selection requires a Caramel-2 voice")
        # Reject unknown IDs at the request boundary before resolving files.
        voice_asset_ids(self.voice)
        return self


class SynthesizeRequest(SpeechSettings):
    text: str
    lang: str = "en"
    session_id: str | None = None
    normalize_audio: bool = True


class StreamChunkingConfig(BaseModel):
    strategy: str = "sentence"
    target_chars: int = Field(default=500, gt=0)
    max_chars: int = Field(default=1000, gt=0)


class StreamRequest(SpeechSettings):
    text: str
    live: bool = False
    chunking: StreamChunkingConfig = Field(default_factory=StreamChunkingConfig)
    session_id: JobId | None = None


class StopRequest(BaseModel):
    job_id: str


class DependencyStatus(BaseModel):
    name: str
    available: bool = True
    required: bool = True
    detail: str = ""
    location: str | None = None


class HealthResponse(BaseModel):
    status: str = "ok"
    engine: str = ""
    model: str = ""
    ready: bool = True
    platform: str = ""
    dependencies: list[DependencyStatus] = Field(default_factory=list)


class VoiceInfo(BaseModel):
    id: str
    label: str
    language: str = "en"
    gender: str = "f"
    sample_rate: int = 24000
    available: bool = False
    tones: list[Tone] | None = None


class VoicesResponse(BaseModel):
    voices: list[VoiceInfo]


class StreamChunkInfo(BaseModel):
    index: int
    url: str
    text_range: list[int]


class StreamResponse(BaseModel):
    job_id: str
    chunks: list[StreamChunkInfo]
    live_url: str | None = None


class PreprocessRequest(BaseModel):
    markdown: str


class PreprocessResponse(BaseModel):
    text: str


class ExportRequest(SpeechSettings):
    job_id: JobId | None = None
    text: str | None = None
    chunking: StreamChunkingConfig = Field(default_factory=StreamChunkingConfig)
