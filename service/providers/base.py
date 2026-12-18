from abc import ABC, abstractmethod
from typing import BinaryIO, Callable

from ..core.models import Tone


class TTSProvider(ABC):
    name: str = "base"
    model_name: str = ""

    @abstractmethod
    def is_ready(self) -> bool:
        ...

    @abstractmethod
    def list_voices(self) -> list[dict]:
        ...

    def owns_voice(self, voice: str) -> bool:
        """Whether this provider handles the given voice ID. Used by
        RouterProvider to dispatch; default providers return False."""
        return False

    def for_voice(self, voice: str) -> "TTSProvider":
        return self

    @abstractmethod
    def synthesize(self, text: str, voice: str, rate: float, audio_format: str) -> bytes:
        """Return audio bytes in the requested format (wav or mp3)."""
        ...

    def synthesize_chunks(
        self, chunks: list[str], voice: str, rate: float, audio_format: str
    ) -> list[bytes]:
        """Synthesize multiple chunks. Default: sequential calls to synthesize()."""
        return [self.synthesize(chunk, voice, rate, audio_format) for chunk in chunks]

    def cancel(self, job_id: str) -> None:
        """Cancel a running job. Default: no-op (override for async engines)."""
        pass


class StreamingTTSProvider(TTSProvider):
    """An engine that can encode a whole document incrementally into one file."""

    @abstractmethod
    def write_audio(
        self, destination: BinaryIO, chunks: list[str], voice: str, rate: float,
        fmt: str, tone: Tone, cancelled: Callable[[], bool] = lambda: False,
    ) -> None:
        ...
