import asyncio
import logging
import re
import threading
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse

from ..core.config import config
from ..core.models import JobId, StreamRequest, StreamResponse, StreamChunkInfo
from ..core.chunking import chunk_text
from ..core.jobs import Job, registry
from ..core.cache import cache_key, get_cached, put_cached
from ..core.setup import local_voice_paths
from ..providers.base import StreamingTTSProvider

logger = logging.getLogger(__name__)
router = APIRouter()


def _get_provider():
    from ..app import get_provider
    return get_provider()


MIME = {"mp3": "audio/mpeg", "wav": "audio/wav"}


def _synthesize_chunks(
    *,
    job_id: str,
    chunks: list[str],
    req: StreamRequest,
    fmt: str,
):
    job = registry.get(job_id)
    if job is None:
        return

    chunk_dir = config.output_dir / job_id
    provider = _get_provider()
    options = req.voice_options()

    try:
        for index, chunk_text_str in enumerate(chunks):
            if job.is_cancelled():
                return

            key = cache_key(chunk_text_str, req.voice, req.rate, fmt, **options)
            cached = get_cached(key, fmt)

            if cached:
                audio_bytes = cached
            else:
                audio_bytes = provider.synthesize(chunk_text_str, req.voice, req.rate, fmt, **options)
                put_cached(key, fmt, audio_bytes)

            if job.is_cancelled():
                return

            chunk_path = chunk_dir / f"{index}.{fmt}"
            partial = chunk_path.with_suffix(".part")
            partial.write_bytes(audio_bytes)
            partial.replace(chunk_path)
            job.mark_chunk_ready()

        job.mark_complete()
    except Exception as exc:
        logger.exception("Background synthesis failed for job %s", job_id)
        job.fail(f"Synthesis error: {exc}")


def _encode_live(provider: StreamingTTSProvider, job: Job, req: StreamRequest, chunks: list[str]):
    partial = config.output_dir / job.job_id / "live.part"
    try:
        with partial.open("wb") as output:
            provider.write_audio(output, chunks, req.voice, req.rate, "mp3", req.tone, job.is_cancelled)
        if not job.is_cancelled():
            partial.replace(partial.with_name("0.mp3"))
            job.mark_chunk_ready()
            job.mark_complete()
    except Exception as exc:
        logger.exception("Live synthesis failed for job %s", job.job_id)
        job.fail(f"Synthesis error: {exc}")
    finally:
        partial.unlink(missing_ok=True)


@router.post("/stream", response_model=StreamResponse, response_model_exclude_none=True)
async def stream(req: StreamRequest):
    logger.info("Stream: %d chars", len(req.text))

    if not req.text.strip():
        raise HTTPException(400, "Empty text")

    local_voice_paths(req.voice)

    job_id = req.session_id or str(uuid.uuid4())
    chunks = chunk_text(
        req.text,
        voice=req.voice,
        strategy=req.chunking.strategy,
        target_chars=req.chunking.target_chars,
        max_chars=min(req.chunking.max_chars, config.max_input_length),
    )

    fmt = req.format if req.format in MIME else "mp3"
    chunk_dir = config.output_dir / job_id
    try:
        chunk_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise HTTPException(409, "Session ID already in use")
    provider = _get_provider().for_voice(req.voice) if req.live and fmt == "mp3" else None
    job = registry.create(job_id, live=isinstance(provider, StreamingTTSProvider))

    if isinstance(provider, StreamingTTSProvider):
        # The live URL follows a single encoder. The regular chunk URL is
        # published atomically at EOF for replay, seeking and export.
        job.set_total_chunks(1)
        threading.Thread(target=_encode_live, args=(provider, job, req, chunks), daemon=True).start()
        return StreamResponse(
            job_id=job_id, live_url=f"/audio/{job_id}/live.mp3",
            chunks=[StreamChunkInfo(index=0, url=f"/audio/{job_id}/0.mp3",
                                    text_range=[0, len(req.text)])],
        )

    job.set_total_chunks(len(chunks))

    chunk_infos = []
    offset = 0
    for i, chunk_text_str in enumerate(chunks):
        end = offset + len(chunk_text_str)
        chunk_infos.append(StreamChunkInfo(
            index=i,
            url=f"/audio/{job_id}/{i}.{fmt}",
            text_range=[offset, end],
        ))
        offset = end + 1

    thread = threading.Thread(
        target=_synthesize_chunks,
        kwargs={
            "job_id": job_id,
            "chunks": chunks,
            "req": req,
            "fmt": fmt,
        },
        daemon=True,
    )
    thread.start()

    return StreamResponse(job_id=job_id, chunks=chunk_infos)


@router.get("/audio/{job_id}/live.mp3")
async def live_audio(job_id: JobId):
    job = registry.get(job_id)
    if job is None or not job.live:
        raise HTTPException(404, "No live audio for this job")
    directory = config.output_dir / job_id
    partial = directory / "live.part"
    # Wait for the encoder's first bytes before committing a 200 response.
    # An early synthesis failure or cancellation can still return its status.
    while not job.done.is_set():
        try:
            if partial.stat().st_size:
                source = partial.open("rb")
                break
        except FileNotFoundError:
            # The writer has not opened the file yet, or just renamed it.
            pass
        await asyncio.sleep(0.02)
    else:
        if job.is_cancelled():
            raise HTTPException(409, "Job cancelled")
        if job.error:
            raise HTTPException(500, job.error)
        return FileResponse(directory / "0.mp3", media_type=MIME["mp3"])

    async def frames():
        # An open descriptor follows the file through its atomic rename.
        with source:
            while True:
                done = job.done.is_set()
                block = source.read(64 * 1024)
                if block:
                    yield block
                elif done:
                    if job.error:
                        raise RuntimeError(job.error)
                    break
                else:
                    await asyncio.sleep(0.02)

    return StreamingResponse(frames(), media_type=MIME["mp3"], headers={"Cache-Control": "no-store"})


@router.get("/audio/{job_id}/{filename}")
async def get_chunk_audio(job_id: JobId, filename: str):
    if not re.fullmatch(r"[0-9]+\.(mp3|wav)", filename):
        raise HTTPException(404, "Chunk not found")
    path = config.output_dir / job_id / filename
    if not path.exists():
        job = registry.get(job_id)
        if job is not None:
            snapshot = job.snapshot()
            if snapshot["error"]:
                raise HTTPException(500, str(snapshot["error"]))
            if snapshot["cancelled"]:
                raise HTTPException(409, "Job cancelled")
            if not snapshot["complete"]:
                raise HTTPException(425, "Chunk not ready")
        raise HTTPException(404, "Chunk not found")

    ext = path.suffix.lstrip(".")
    mime = MIME.get(ext, "application/octet-stream")
    return Response(content=path.read_bytes(), media_type=mime)
