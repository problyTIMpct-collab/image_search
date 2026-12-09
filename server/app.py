from __future__ import annotations

import asyncio
import io
import logging
import re
import threading
import time
import uuid
import warnings
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Callable, Sequence

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from server.access_tokens import AccessTokenStore, TokenStoreError
from server.keyword_extractor import OCRLine, build_search
from server.surya_engine import OCRSegment, SuryaOCREngine


logger = logging.getLogger("beautylens.server")
register_heif_opener()
_MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_MAX_IMAGE_PIXELS = 24_000_000
_MAX_IMAGE_DIMENSION = 2048
_MAX_IMAGES_PER_SCAN = 2
_ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP", "HEIF", "HEIC"}
_HANGUL_PATTERN = re.compile(r"[\uac00-\ud7af]")
_VIETNAMESE_PATTERN = re.compile(r"[ăâđêôơưĂÂĐÊÔƠƯ]")


class InvalidImageError(Exception):
    pass


class ImageTooLargeError(Exception):
    pass


class RequestBodyLimitMiddleware:
    def __init__(self, app, *, max_body_bytes: int):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_length = next(
            (
                value
                for name, value in scope.get("headers", [])
                if name.lower() == b"content-length"
            ),
            None,
        )
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                declared_length = 0
            if declared_length > self.max_body_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": "The request body exceeds the server limit."},
                )
                await response(scope, receive, send)
                return

        received_bytes = 0

        async def limited_receive():
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail="The request body exceeds the server limit.",
                    )
            return message

        await self.app(scope, limited_receive, send)


@dataclass
class SlidingWindowRateLimiter:
    limit: int
    window_seconds: int

    def __post_init__(self) -> None:
        self._requests: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, token_digest: str) -> bool:
        now = time.monotonic()
        requests = self._requests[token_digest]
        while requests and now - requests[0] >= self.window_seconds:
            requests.popleft()
        if len(requests) >= self.limit:
            return False
        requests.append(now)
        return True


class BoundedScanQueue:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.active_scan = asyncio.Semaphore(1)
        self.guard = asyncio.Lock()
        self.outstanding = 0

    async def reserve(self) -> bool:
        async with self.guard:
            if self.outstanding >= self.capacity:
                return False
            self.outstanding += 1
            return True

    async def release(self) -> None:
        async with self.guard:
            self.outstanding -= 1


class ScanProgressRegistry:
    def __init__(self, *, retention_seconds: float = 120, max_entries: int = 128):
        self.retention_seconds = retention_seconds
        self.max_entries = max_entries
        self._entries: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def set(self, scan_id: str, stage: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._remove_expired(now)
            if scan_id not in self._entries and len(self._entries) >= self.max_entries:
                oldest_id = min(self._entries, key=lambda key: self._entries[key][1])
                del self._entries[oldest_id]
            self._entries[scan_id] = (stage, now)

    def get(self, scan_id: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            self._remove_expired(now)
            entry = self._entries.get(scan_id)
            return entry[0] if entry is not None else None

    def _remove_expired(self, now: float) -> None:
        expired = [
            scan_id
            for scan_id, (_, updated_at) in self._entries.items()
            if now - updated_at >= self.retention_seconds
        ]
        for scan_id in expired:
            del self._entries[scan_id]


def _validate_bearer_token(
    authorization: str | None, token_store: AccessTokenStore
) -> str:
    if not authorization:
        raise HTTPException(status_code=401, detail="A bearer access token is required.")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.casefold() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="A bearer access token is required.")
    try:
        if not token_store.has_tokens():
            raise HTTPException(
                status_code=503,
                detail="No server access tokens are configured.",
            )
        digest = token_store.authenticate(token.strip())
    except TokenStoreError as error:
        logger.error("Access token configuration could not be read (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="The server access-token configuration cannot be read.",
        ) from None
    if digest is None:
        raise HTTPException(
            status_code=401,
            detail="The access token is invalid or has been revoked.",
        )
    return digest


def _decode_and_resize(
    contents: bytes,
    *,
    max_pixels: int,
    max_dimension: int,
) -> Image.Image:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(contents)) as source:
                if source.format not in _ALLOWED_IMAGE_FORMATS:
                    raise InvalidImageError("Unsupported image format.")
                width, height = source.size
                if width <= 0 or height <= 0 or width * height > max_pixels:
                    raise ImageTooLargeError("Image exceeds the pixel limit.")
                oriented = ImageOps.exif_transpose(source)
                oriented.thumbnail(
                    (max_dimension, max_dimension),
                    Image.Resampling.LANCZOS,
                )
                return oriented.convert("RGB")
    except ImageTooLargeError:
        raise
    except InvalidImageError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ImageTooLargeError("Image exceeds the pixel limit.") from error
    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise InvalidImageError("The uploaded file is not a readable image.") from error


def _detect_language(text: str) -> str:
    if _HANGUL_PATTERN.search(text):
        return "ko"
    if _VIETNAMESE_PATTERN.search(text):
        return "vi"
    return "en"


def _run_scan(
    engine: SuryaOCREngine,
    payloads: Sequence[bytes],
    *,
    max_pixels: int,
    max_dimension: int,
    upload_ms: float,
    started_at: float,
    progress_callback: Callable[[str], None] | None = None,
) -> dict[str, object]:
    decode_started = time.perf_counter()
    images: list[Image.Image] = []
    try:
        for payload in payloads:
            images.append(
                _decode_and_resize(
                    payload,
                    max_pixels=max_pixels,
                    max_dimension=max_dimension,
                )
            )
        decode_ms = (time.perf_counter() - decode_started) * 1000

        if progress_callback is not None:
            progress_callback("reading_text")
        ocr_started = time.perf_counter()
        segments: list[OCRSegment] = engine.recognize(images)
        ocr_ms = (time.perf_counter() - ocr_started) * 1000

        text = "\n".join(segment.text for segment in segments if segment.text.strip())
        language = _detect_language(text)
        if progress_callback is not None:
            progress_callback("finding_keywords")
        keyword_started = time.perf_counter()
        result = build_search(
            text,
            language=language,
            ocr_lines=[
                OCRLine(segment.text, segment.bbox) for segment in segments
            ],
            image_size=(1, 1),
        )
        keyword_ms = (time.perf_counter() - keyword_started) * 1000
        return {
            "lines": [
                {
                    "text": segment.text,
                    "bbox": list(segment.bbox) if segment.bbox is not None else None,
                    "confidence": segment.confidence,
                    "image_index": segment.image_index,
                }
                for segment in segments
            ],
            "keywords": [
                {
                    "text": keyword.text,
                    "score": keyword.score,
                    "rank_score": keyword.rank_score,
                }
                for keyword in result.keywords
            ],
            "query": result.query,
            "alternatives": result.alternatives,
            "brand": result.brand,
            "product_type": result.product_type,
            "language": language,
            "timing": {
                "upload_ms": round(upload_ms, 2),
                "decode_ms": round(decode_ms, 2),
                "ocr_ms": round(ocr_ms, 2),
                "keyword_ms": round(keyword_ms, 2),
                "total_ms": round((time.perf_counter() - started_at) * 1000, 2),
            },
        }
    finally:
        for image in images:
            image.close()


def _is_gpu_out_of_memory(error: Exception) -> bool:
    message = str(error).casefold()
    return "out of memory" in message and any(
        term in message for term in ("cuda", "gpu", "vllm", "device")
    )


def create_app(
    *,
    ocr_engine: SuryaOCREngine | None = None,
    token_store: AccessTokenStore | None = None,
    max_upload_bytes: int = _MAX_UPLOAD_BYTES,
    max_pixels: int = _MAX_IMAGE_PIXELS,
    max_dimension: int = _MAX_IMAGE_DIMENSION,
    rate_limit_requests: int = 10,
    rate_limit_window_seconds: int = 60,
    max_outstanding_scans: int = 3,
    max_request_bytes: int | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        loading_task: asyncio.Task[None] | None = None
        if ocr_engine is None:
            async def load_model() -> None:
                try:
                    engine = await asyncio.to_thread(SuryaOCREngine)
                except Exception as error:
                    application.state.model_status = "error"
                    application.state.model_error = (
                        "GPU out of memory"
                        if _is_gpu_out_of_memory(error)
                        else "Surya failed to start"
                    )
                    logger.error("Surya startup failed (%s)", type(error).__name__)
                else:
                    application.state.ocr_engine = engine
                    application.state.model_status = "ready"

            loading_task = asyncio.create_task(load_model())
        try:
            yield
        finally:
            if loading_task is not None:
                await loading_task
            close = getattr(application.state.ocr_engine, "close", None)
            if callable(close):
                await asyncio.to_thread(close)

    application = FastAPI(
        title="BeautyLens OCR Server",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.add_middleware(
        RequestBodyLimitMiddleware,
        max_body_bytes=max_request_bytes
        or max_upload_bytes * _MAX_IMAGES_PER_SCAN + 1024 * 1024,
    )
    application.state.ocr_engine = ocr_engine
    application.state.model_status = "ready" if ocr_engine is not None else "loading"
    application.state.model_error = None
    application.state.token_store = token_store or AccessTokenStore()
    application.state.rate_limiter = SlidingWindowRateLimiter(
        rate_limit_requests,
        rate_limit_window_seconds,
    )
    application.state.scan_queue = BoundedScanQueue(max_outstanding_scans)
    application.state.scan_progress = ScanProgressRegistry()

    @application.get("/health")
    async def health(authorization: str | None = Header(default=None)):
        _validate_bearer_token(authorization, application.state.token_store)
        if application.state.model_status != "ready":
            if application.state.model_error == "GPU out of memory":
                message = "The OCR model ran out of GPU memory."
            elif application.state.model_error:
                message = "The OCR model could not start; check the server log."
            else:
                message = "The OCR model is loading; try again shortly."
            raise HTTPException(status_code=503, detail=message)
        return {"status": "ready"}

    @application.get("/v1/scan/{scan_id}/progress")
    async def scan_progress(
        scan_id: str,
        authorization: str | None = Header(default=None),
    ):
        _validate_bearer_token(authorization, application.state.token_store)
        try:
            normalized_scan_id = str(uuid.UUID(scan_id))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid scan ID.") from None
        stage = application.state.scan_progress.get(normalized_scan_id)
        if stage is None:
            raise HTTPException(status_code=404, detail="Scan progress was not found.")
        return {"stage": stage}

    @application.post("/v1/scan")
    async def scan(
        images: list[UploadFile] = File(...),
        authorization: str | None = Header(default=None),
        scan_id_header: str | None = Header(default=None, alias="X-Scan-ID"),
    ):
        started_at = time.perf_counter()
        reserved = False
        scan_id: str | None = None
        try:
            token_digest = _validate_bearer_token(
                authorization,
                application.state.token_store,
            )
            if scan_id_header is not None:
                try:
                    scan_id = str(uuid.UUID(scan_id_header))
                except ValueError:
                    raise HTTPException(status_code=400, detail="Invalid scan ID.") from None
            if not application.state.rate_limiter.allow(token_digest):
                raise HTTPException(
                    status_code=429,
                    detail="Scan rate limit reached. Wait before trying again.",
                )
            if application.state.model_status != "ready":
                message = (
                    "The OCR model is loading; try again shortly."
                    if application.state.model_status == "loading"
                    else "The OCR model is unavailable; check the server log."
                )
                raise HTTPException(
                    status_code=503,
                    detail=message,
                )
            if not images or len(images) > _MAX_IMAGES_PER_SCAN:
                raise HTTPException(
                    status_code=400,
                    detail="Upload one or two images per scan.",
                )
            reserved = await application.state.scan_queue.reserve()
            if not reserved:
                raise HTTPException(
                    status_code=429,
                    detail="The scan queue is full. Try again shortly.",
                )
            if scan_id is not None:
                application.state.scan_progress.set(scan_id, "waiting")

            upload_started = time.perf_counter()
            payloads: list[bytes] = []
            for upload in images:
                contents = await upload.read(max_upload_bytes + 1)
                if len(contents) > max_upload_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            "Each image must be "
                            f"{max_upload_bytes // (1024 * 1024)} MB or smaller."
                        ),
                    )
                payloads.append(contents)
            upload_ms = (time.perf_counter() - upload_started) * 1000

            async with application.state.scan_queue.active_scan:
                try:
                    progress_callback = (
                        lambda stage: application.state.scan_progress.set(scan_id, stage)
                        if scan_id is not None
                        else None
                    )
                    return await asyncio.to_thread(
                        _run_scan,
                        application.state.ocr_engine,
                        payloads,
                        max_pixels=max_pixels,
                        max_dimension=max_dimension,
                        upload_ms=upload_ms,
                        started_at=started_at,
                        progress_callback=progress_callback,
                    )
                except ImageTooLargeError as error:
                    raise HTTPException(
                        status_code=413,
                        detail="Image dimensions exceed the server limit.",
                    ) from error
                except InvalidImageError as error:
                    raise HTTPException(
                        status_code=415,
                        detail="The upload is not a supported, readable image.",
                    ) from error
                except Exception as error:
                    logger.error("Scan processing failed (%s)", type(error).__name__)
                    if _is_gpu_out_of_memory(error):
                        application.state.model_status = "error"
                        application.state.model_error = "GPU out of memory"
                        raise HTTPException(
                            status_code=503,
                            detail=(
                                "The GPU ran out of memory. Close other GPU tasks "
                                "and restart the server."
                            ),
                        ) from None
                    raise HTTPException(
                        status_code=500,
                        detail="OCR processing failed. The photo was not saved.",
                    ) from None
        finally:
            if scan_id is not None:
                application.state.scan_progress.set(scan_id, "complete")
            if reserved:
                await application.state.scan_queue.release()
            for upload in images:
                await upload.close()

    return application


app = create_app()
