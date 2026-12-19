"""
Tests for 300 DPI print-ready PNG trimming & size guardrail.
"""

import io
from PIL import Image, ImageDraw
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.catalog.models import Category
from apps.designer.services import export_placement_files, get_or_create_session


class DesignerExportTests(TestCase):
    def test_trim_transparent_margins_and_300_dpi(self):
        cat = Category.objects.create(name="Test Tee", slug="test-tee", base_price=599)
        session = get_or_create_session(category_id=cat.id)

        # 1200x1200 canvas with a 600x300 (2" x 1" @ 300 DPI) opaque rectangle in center
        img = Image.new("RGBA", (1200, 1200), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([300, 450, 899, 749], fill=(255, 0, 0, 255))
        pbuf = io.BytesIO()
        img.save(pbuf, format="PNG")

        mbuf = io.BytesIO()
        Image.new("RGBA", (500, 500), (255, 255, 255, 255)).save(mbuf, format="PNG")

        res = export_placement_files(
            session,
            "fr",
            SimpleUploadedFile("design.png", pbuf.getvalue(), content_type="image/png"),
            SimpleUploadedFile("mockup.png", mbuf.getvalue(), content_type="image/png"),
        )
        self.assertEqual(res["width_px"], 600)
        self.assertEqual(res["height_px"], 300)
        self.assertEqual(res["width_inches"], 2.0)
        self.assertEqual(res["height_inches"], 1.0)
        self.assertLess(res["file_size_bytes"], 25 * 1024 * 1024)
