"""Cloudy's English Caramel-2 voices. No MLX import or network access at startup."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import tempfile
from typing import BinaryIO, Callable, get_args

from .base import StreamingTTSProvider
from ..core import model_lifecycle
from ..core.audio import wav_from_pcm
from ..core.cache import cache_key, get_cached, put_cached
from ..core.chunking import chunk_text
from ..core.dependencies import resolve_executable
from ..core.model_catalog import CARAMEL_VOICES
from ..core.models import Tone
from ..core.setup import has_local_voice, local_voice_paths, voice_asset_ids

SAMPLE_RATE = 48000
# MLX streams and compiled steps stay on one thread, including model eviction.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="caramel")
_engine = None
_DIGITS = "zero one two three four five six seven eight nine".split()
_IDENTIFIER = re.compile(r"\b(port|code|pin)(\s+)([0-9]+)\b", re.I)
_YEAR = re.compile(r"\b(in|since|by|until|during|from)(\s+)((?:19|20)[0-9]{2})\b", re.I)


def spoken_text(text: str) -> str:
    """Expand common misreadings without rewriting arbitrary quantities or URLs."""
    from num2words import num2words

    def identifier(match):
        label, space, number = match.groups()
        return label + space + " ".join(_DIGITS[int(digit)] for digit in number)

    def year(match):
        prep, space, number = match.groups()
        return prep + space + num2words(int(number), to="year").replace("-", " ")

    text = _IDENTIFIER.sub(identifier, text)
    text = _YEAR.sub(year, text)
    return re.sub(r"\bMP3\b", "M P three", text, flags=re.I)


def _release():
    global _engine
    _engine = None
    import mlx.core as mx
    mx.clear_cache()


def _frames(chunks: list[str], voice: str, tone: Tone, root: Path, cancelled: Callable[[], bool]):
    global _engine
    for text in chunks:
        if cancelled():
            return
        # Cache only complete utterances at native speed. Playback, speed changes
        # and export can reuse the same inference without caching a partial job.
        key = cache_key(text, voice, 1.0, "pcm", tone)
        cached = get_cached(key, "pcm")
        if cached:
            yield cached
            continue
        if _engine is None:
            from ..third_party.caramel2.engine import CaramelEngine
            _engine = CaramelEngine(root)
        pcm = bytearray()
        for phrase in chunk_text(spoken_text(text), voice=voice):
            for samples in _engine.stream(phrase, voice, style=tone):
                if cancelled():
                    return
                frame = (samples.clip(-1, 1) * 32767).astype("<i2").tobytes()
                pcm.extend(frame)
                yield frame
        if not cancelled():
            put_cached(key, "pcm", pcm)


def _render(destination: BinaryIO, chunks: list[str], voice: str, tone: Tone, root: Path,
            rate: float, fmt: str, cancelled: Callable[[], bool]) -> None:
    if cancelled():
        return
    frames = _frames(chunks, voice, tone, root, cancelled)
    if fmt == "wav" and rate == 1:
        for frame in frames:
            destination.write(frame)
        return
    ffmpeg = resolve_executable("ffmpeg", env_var="LV_FFMPEG_PATH")
    if not ffmpeg:
        raise RuntimeError("Caramel-2 needs ffmpeg for MP3 or speed changes")
    command = [str(ffmpeg), "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0",
               "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "pipe:0"]
    if rate != 1:
        command.extend(["-af", f"atempo={rate}"])
    if fmt == "mp3":
        command.extend(["-c:a", "libmp3lame", "-b:a", "128k", "-f", "mp3"])
    else:
        command.extend(["-f", "s16le"])
    # Write directly to the growing job file. No stdout pipe to fill while
    # inference is running, and the encoder stays continuous across sentences.
    command.extend(["-flush_packets", "1", "pipe:1"])
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=destination, stderr=errors
    ) as proc:
        try:
            with proc.stdin:
                for frame in frames:
                    proc.stdin.write(frame)
                    proc.stdin.flush()
        except BrokenPipeError:
            if not proc.wait():
                raise
        if proc.wait():
            errors.seek(0)
            raise RuntimeError(f"ffmpeg error: {errors.read().decode(errors='replace')}")


class CaramelProvider(StreamingTTSProvider):
    name = "caramel"
    model_name = "caramel-2"

    def owns_voice(self, voice: str) -> bool:
        return voice in CARAMEL_VOICES

    def is_ready(self) -> bool:
        return has_local_voice(self.name)

    def list_voices(self) -> list[dict]:
        return [
            {"id": voice, "label": label, "language": "en",
             "gender": "f" if voice.endswith("-female") else "m",
             "sample_rate": SAMPLE_RATE, "tones": get_args(Tone)}
            for voice, label in CARAMEL_VOICES.items()
        ]

    def release_assets(self, assets: set[str]) -> None:
        if "caramel-model" in assets and _engine is not None:
            _worker.submit(_release).result()

    def write_audio(self, destination: BinaryIO, chunks: list[str], voice: str, rate: float,
                    fmt: str, tone: Tone, cancelled: Callable[[], bool] = lambda: False) -> None:
        with model_lifecycle.using(set(voice_asset_ids(voice))):
            root = local_voice_paths(voice)["caramel-config"].parent
            _worker.submit(_render, destination, chunks, voice, tone, root, rate, fmt, cancelled).result()

    def synthesize(self, text: str, voice: str, rate: float, audio_format: str,
                   *, tone: Tone = "normal") -> bytes:
        chunks = chunk_text(text, voice=voice)
        with tempfile.TemporaryFile() as audio:
            self.write_audio(audio, chunks, voice, rate, audio_format, tone)
            audio.seek(0)
            data = audio.read()
        return wav_from_pcm(data, SAMPLE_RATE) if audio_format == "wav" else data
