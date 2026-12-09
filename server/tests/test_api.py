import asyncio
import io
import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from server.access_tokens import AccessTokenStore
from server.app import BoundedScanQueue, ScanProgressRegistry, create_app
from server.surya_engine import OCRSegment, SuryaOCREngine


class FakeOCREngine:
    def __init__(self, segments):
        self.segments = segments
        self.received_image_sizes = []

    def recognize(self, images):
        self.received_image_sizes = [image.size for image in images]
        return self.segments


def create_png(width=4, height=3):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color=(200, 30, 80)).save(buffer, format="PNG")
    return buffer.getvalue()


class AccessTokenStoreTests(unittest.TestCase):
    def test_tokens_are_hashed_and_revocation_takes_effect(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tokens.json"
            store = AccessTokenStore(path)
            token = store.add("owner")

            stored_data = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn(token, path.read_text(encoding="utf-8"))
            self.assertEqual(stored_data[0]["label"], "owner")
            self.assertEqual(store.authenticate(token), stored_data[0]["sha256"])
            self.assertTrue(store.revoke("owner"))
            self.assertIsNone(store.authenticate(token))


class SuryaAPIShapeTests(unittest.TestCase):
    def test_reads_text_from_blocks_html_from_list_based_predictor(self):
        class FakePredictor:
            def __call__(self, images):
                self.received_images = images
                return [
                    SimpleNamespace(
                        blocks=[
                            SimpleNamespace(
                                html="<p>Cetaphil</p><p>Shower oil</p>",
                                bbox=[10, 20, 90, 60],
                                confidence=0.95,
                            )
                        ]
                    )
                ]

        engine = object.__new__(SuryaOCREngine)
        engine._predictor = FakePredictor()
        image = Image.new("RGB", (100, 100))

        segments = engine.recognize([image])

        self.assertEqual(engine._predictor.received_images, [image])
        self.assertEqual([segment.text for segment in segments], ["Cetaphil", "Shower oil"])
        self.assertEqual(segments[0].bbox, (0.1, 0.2, 0.9, 0.6))
        self.assertEqual(segments[0].confidence, 0.95)
        image.close()


class ScanEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        token_path = Path(self.temp_directory.name) / "tokens.json"
        self.token_store = AccessTokenStore(token_path)
        self.token = self.token_store.add("test-phone")
        self.engine = FakeOCREngine(
            [
                OCRSegment(
                    "Cetaphil shower oil",
                    (0.05, 0.1, 0.9, 0.3),
                    0.97,
                    0,
                ),
                OCRSegment("500 ml", (0.1, 0.7, 0.8, 0.9), 0.92, 0),
            ]
        )
        self.app = create_app(
            ocr_engine=self.engine,
            token_store=self.token_store,
            max_upload_bytes=1024,
            max_pixels=100,
            max_dimension=2,
            rate_limit_requests=10,
            max_request_bytes=1500,
        )
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.temp_directory.cleanup()

    def scan(self, contents=None, *, filename="label.png", headers=None):
        return self.client.post(
            "/v1/scan",
            headers=headers or self.headers,
            files={
                "images": (
                    filename,
                    contents if contents is not None else create_png(),
                    "image/png",
                )
            },
        )

    def test_health_requires_a_valid_token(self):
        response = self.client.get("/health", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ready"})

        rejected = self.client.get(
            "/health",
            headers={"Authorization": "Bearer wrong-token"},
        )
        self.assertEqual(rejected.status_code, 401)

    def test_health_reports_model_loading(self):
        self.app.state.model_status = "loading"

        response = self.client.get("/health", headers=self.headers)

        self.assertEqual(response.status_code, 503)
        self.assertIn("loading", response.json()["detail"])

    def test_scan_returns_ocr_keywords_query_and_timing(self):
        response = self.scan()

        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["lines"][0]["text"], "Cetaphil shower oil")
        self.assertEqual(data["lines"][0]["confidence"], 0.97)
        self.assertEqual(data["query"].split()[:3], ["Cetaphil", "shower", "oil"])
        self.assertTrue(data["keywords"])
        self.assertIn("ocr_ms", data["timing"])
        self.assertLessEqual(max(self.engine.received_image_sizes[0]), 2)

    def test_scan_progress_is_authenticated_and_reports_completion(self):
        scan_id = str(uuid.uuid4())
        response = self.scan(
            headers={
                **self.headers,
                "X-Scan-ID": scan_id,
            }
        )

        self.assertEqual(response.status_code, 200, response.text)
        progress = self.client.get(
            f"/v1/scan/{scan_id}/progress",
            headers=self.headers,
        )
        self.assertEqual(progress.status_code, 200)
        self.assertEqual(progress.json(), {"stage": "complete"})
        rejected = self.client.get(
            f"/v1/scan/{scan_id}/progress",
            headers={"Authorization": "Bearer wrong-token"},
        )
        self.assertEqual(rejected.status_code, 401)

    def test_scan_rejects_malformed_progress_id(self):
        response = self.scan(
            headers={
                **self.headers,
                "X-Scan-ID": "not-a-uuid",
            }
        )

        self.assertEqual(response.status_code, 400)

    def test_empty_ocr_returns_no_query(self):
        self.engine.segments = []

        response = self.scan()

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["lines"], [])
        self.assertEqual(response.json()["keywords"], [])
        self.assertEqual(response.json()["query"], "")

    def test_scan_accepts_two_photos_for_combined_front_and_back_text(self):
        self.engine.segments = [
            OCRSegment("Cetaphil", (0.1, 0.1, 0.9, 0.3), 0.97, 0),
            OCRSegment("Shower Oil 500 ml", (0.1, 0.2, 0.9, 0.4), 0.93, 1),
        ]
        response = self.client.post(
            "/v1/scan",
            headers=self.headers,
            files=[
                ("images", ("front.png", create_png(), "image/png")),
                ("images", ("back.png", create_png(), "image/png")),
            ],
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.engine.received_image_sizes), 2)
        self.assertEqual(response.json()["lines"][1]["image_index"], 1)
        self.assertIn("500 ml", response.json()["query"])

    def test_rejects_bad_file_type_and_oversized_upload(self):
        bad_file = self.scan(b"not an image", filename="not-image.bin")
        self.assertEqual(bad_file.status_code, 415)

        large_file = self.scan(b"x" * 1025)
        self.assertEqual(large_file.status_code, 413)

    def test_request_body_limit_runs_before_multipart_parsing(self):
        response = self.scan(b"x" * 2000)
        self.assertEqual(response.status_code, 413)

    def test_rejects_image_over_pixel_limit(self):
        response = self.scan(create_png(width=11, height=10))
        self.assertEqual(response.status_code, 413)

    def test_scan_rate_limit_is_enforced(self):
        self.app.state.rate_limiter.limit = 1
        self.assertEqual(self.scan().status_code, 200)
        self.assertEqual(self.scan().status_code, 429)


class ModelStartupTests(unittest.TestCase):
    def test_health_is_available_while_surya_loads_in_background(self):
        with tempfile.TemporaryDirectory() as directory:
            token_store = AccessTokenStore(Path(directory) / "tokens.json")
            token = token_store.add("test-phone")
            app = create_app(token_store=token_store)

            def delayed_engine():
                time.sleep(0.2)
                return FakeOCREngine([])

            with patch("server.app.SuryaOCREngine", side_effect=delayed_engine):
                with TestClient(app) as client:
                    headers = {"Authorization": f"Bearer {token}"}
                    loading_response = client.get("/health", headers=headers)
                    self.assertEqual(loading_response.status_code, 503)
                    self.assertIn("loading", loading_response.json()["detail"])

                    deadline = time.monotonic() + 2
                    while time.monotonic() < deadline:
                        ready_response = client.get("/health", headers=headers)
                        if ready_response.status_code == 200:
                            break
                        time.sleep(0.02)
                    self.assertEqual(ready_response.status_code, 200)


class ScanQueueTests(unittest.TestCase):
    def test_scans_run_serially_and_the_queue_has_a_limit(self):
        async def exercise_queue():
            queue = BoundedScanQueue(capacity=2)
            self.assertTrue(await queue.reserve())
            self.assertTrue(await queue.reserve())
            self.assertFalse(await queue.reserve())

            await queue.active_scan.acquire()
            waiting_scan = asyncio.create_task(queue.active_scan.acquire())
            await asyncio.sleep(0)
            self.assertFalse(waiting_scan.done())

            queue.active_scan.release()
            await waiting_scan
            queue.active_scan.release()
            await queue.release()
            await queue.release()

        asyncio.run(exercise_queue())


class ScanProgressRegistryTests(unittest.TestCase):
    def test_old_progress_entries_expire(self):
        registry = ScanProgressRegistry(retention_seconds=1)
        registry.set("scan-1", "reading_text")

        with patch("server.app.time.monotonic", return_value=time.monotonic() + 2):
            self.assertIsNone(registry.get("scan-1"))


if __name__ == "__main__":
    unittest.main()
