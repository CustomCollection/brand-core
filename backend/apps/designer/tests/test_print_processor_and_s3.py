"""
Unit tests for print_processor (upscaling, downscaling, alpha-safety, 24.5MB DPI guardrail)
and AWS S3 storage (boto3 rules: no ACL, explicit headers, fail-fast).
"""

import io
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError
from django.test import SimpleTestCase, override_settings
from PIL import Image, ImageDraw

from apps.common.s3_storage import (
    PREFIX_PRINT_FILES,
    S3UploadError,
    _get_s3_client,
    upload_bytes_to_s3,
)
from apps.designer.print_processor import (
    HighQualityLocalUpscaler,
    optimize_mockup_image,
    prepare_print_png,
)


def _png_bytes(img: Image.Image) -> io.BytesIO:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


class PrintProcessorTests(SimpleTestCase):
    def test_upscale_1024_ai_png_to_14_inches_300_dpi_clean_alpha(self):
        # 1024x1024 RGBA image with crisp red circle on transparent canvas (no border padding)
        img = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 0, 1023, 1023], fill=(240, 60, 40, 255))
        draw.ellipse([128, 128, 895, 895], fill=(255, 255, 255, 255))

        res = prepare_print_png(
            _png_bytes(img),
            target_width_inches=14.0,
            target_height_inches=14.0,
            max_width_inches=14.0,
            max_height_inches=18.0,
            upscaler=HighQualityLocalUpscaler(),
        )

        self.assertEqual(res.operation, "upscaled")
        self.assertEqual(res.width_px, 4200)
        self.assertEqual(res.height_px, 4200)
        self.assertEqual(res.width_inches, 14.0)
        self.assertEqual(res.height_inches, 14.0)
        self.assertEqual(res.actual_dpi, 300)
        self.assertLessEqual(res.file_size_bytes, 24_500_000)

        out = Image.open(io.BytesIO(res.png_bytes))
        self.assertEqual(out.mode, "RGBA")
        self.assertEqual(out.size, (4200, 4200))
        dpi = out.info.get("dpi")
        self.assertIsNotNone(dpi)
        self.assertAlmostEqual(dpi[0], 300, delta=1)
        self.assertAlmostEqual(dpi[1], 300, delta=1)

    def test_alpha_safety_premultiplied_upscale_prevents_black_halo(self):
        # Bright red circle surrounded by transparent black (0,0,0,0)
        src = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        draw = ImageDraw.Draw(src)
        draw.ellipse([30, 30, 170, 170], fill=(255, 20, 20, 255))

        upscaled = HighQualityLocalUpscaler().upscale(src, (600, 600))
        self.assertEqual(upscaled.size, (600, 600))

        # Semi-transparent boundary pixels must remain reddish, NOT dark black/grey
        px = upscaled.load()
        semi_pixels = []
        for y in range(600):
            for x in range(600):
                r, g, b, a = px[x, y]
                if 40 < a < 210:
                    semi_pixels.append((r, g, b, a))
        self.assertGreater(len(semi_pixels), 50)
        avg_r = sum(p[0] for p in semi_pixels) / len(semi_pixels)
        self.assertGreater(avg_r, 200)

    def test_downscale_8000px_upload_to_4x4_pocket_300_dpi(self):
        # High-res 8000x8000 RGBA upload placed at 4.0" x 4.0" -> target 1200x1200 px
        big = Image.new("RGBA", (8000, 8000), (20, 120, 220, 255))
        res = prepare_print_png(
            _png_bytes(big),
            target_width_inches=4.0,
            target_height_inches=4.0,
            max_width_inches=4.0,
            max_height_inches=4.0,
        )

        self.assertEqual(res.operation, "downscaled")
        self.assertEqual(res.width_px, 1200)
        self.assertEqual(res.height_px, 1200)
        self.assertEqual(res.width_inches, 4.0)
        self.assertEqual(res.height_inches, 4.0)
        self.assertEqual(res.actual_dpi, 300)

    def test_proportional_trim_preserves_exact_printed_inches(self):
        # 1000x1000 transparent canvas with centered 500x500 opaque square, target 10" x 10"
        img = Image.new("RGBA", (1000, 1000), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([250, 250, 749, 749], fill=(10, 200, 80, 255))

        res = prepare_print_png(
            _png_bytes(img),
            target_width_inches=10.0,
            target_height_inches=10.0,
        )
        self.assertEqual(res.width_inches, 5.0)
        self.assertEqual(res.height_inches, 5.0)
        self.assertEqual(res.width_px, 1500)
        self.assertEqual(res.height_px, 1500)

    def test_optimize_mockup_caps_1200px_and_size(self):
        large = Image.new("RGBA", (2400, 2400), (255, 255, 255, 255))
        m_bytes, ct = optimize_mockup_image(_png_bytes(large), max_dim=1200, max_bytes=1_500_000)
        im = Image.open(io.BytesIO(m_bytes))
        self.assertLessEqual(max(im.size), 1200)
        self.assertLessEqual(len(m_bytes), 1_500_000)
        self.assertIn(ct, ("image/png", "image/jpeg"))

    def test_prepare_print_png_enforces_14x18_qikink_cap_proportionally(self):
        img = Image.new("RGBA", (800, 800), (20, 120, 220, 255))
        # Request 16x20 (exceeds Qikink 14x18 cap) -> proportionally scaled to 14.0 x 17.5? No, 16x20 scale=14/16=0.875 -> 14.0 x 17.5
        res = prepare_print_png(
            _png_bytes(img),
            target_width_inches=16.0,
            target_height_inches=20.0,
        )
        self.assertLessEqual(res.width_inches, 14.0)
        self.assertLessEqual(res.height_inches, 18.0)
        self.assertEqual(res.width_inches, 14.0)
        self.assertEqual(res.height_inches, 17.5)
        self.assertEqual(res.width_px, 4200)
        self.assertEqual(res.height_px, 5250)


@override_settings(
    AWS_ACCESS_KEY_ID="AKIA_TEST",
    AWS_SECRET_ACCESS_KEY="secret_test",
    AWS_STORAGE_BUCKET_NAME="customcollection-test-bucket",
    AWS_S3_REGION_NAME="ap-south-1",
)
class S3StorageTests(SimpleTestCase):
    def setUp(self):
        _get_s3_client.cache_clear()

    def tearDown(self):
        _get_s3_client.cache_clear()

    @patch("apps.common.s3_storage.boto3.client")
    def test_s3_upload_sets_headers_without_acl(self, mock_boto_client):
        client = MagicMock()
        mock_boto_client.return_value = client

        url = upload_bytes_to_s3(
            b"pngbytes",
            prefix=PREFIX_PRINT_FILES,
            filename="front_print.png",
            content_type="image/png",
        )

        self.assertTrue(
            url.startswith("https://customcollection-test-bucket.s3.ap-south-1.amazonaws.com/orders/print_files/")
        )
        self.assertLessEqual(len(url), 512)

        client.put_object.assert_called_once()
        kwargs = client.put_object.call_args.kwargs
        self.assertNotIn("ACL", kwargs)
        self.assertEqual(kwargs["ContentType"], "image/png")
        self.assertEqual(kwargs["CacheControl"], "public, max-age=31536000")

    @patch("apps.common.s3_storage.boto3.client")
    def test_s3_upload_raises_on_error_no_localhost_fallback(self, mock_boto_client):
        client = MagicMock()
        client.put_object.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied", "Message": "Denied"}},
            "PutObject",
        )
        mock_boto_client.return_value = client

        with self.assertRaises(S3UploadError):
            upload_bytes_to_s3(b"pngbytes", prefix=PREFIX_PRINT_FILES, filename="fail.png")
