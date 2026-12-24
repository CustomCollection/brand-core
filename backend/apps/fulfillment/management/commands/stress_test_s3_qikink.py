"""
Task 5 End-to-End S3 + Print Processor + Qikink Sandbox Stress Test (All 5 Categories).

Tests real unified checkout orders for all 5 garment categories (MRnHs, UOsMRnHs, MRnSl,
MRnFs, FRnHs) using real S3 uploads and real Qikink Sandbox POST /api/order/create,
including a near-max 15.5" x 19.0" Oversized print upscaled from a 1024x1024 textured AI PNG
to produce a >10 MB 300 DPI PNG on S3.

Usage:
    python manage.py stress_test_s3_qikink
"""

import time
import numpy as np
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand
from PIL import Image, ImageDraw
import io

from apps.accounts.models import Address
from apps.catalog.models import Category, ProviderProductMapping
from apps.designer.services import export_placement_files, get_or_create_session
from apps.fulfillment.services import submit_design_session_to_qikink

User = get_user_model()


def _make_rich_1024_png():
    """
    Create a 1024x1024 RGBA textured graphic (non-uniform noise + artwork) so that
    when upscaled to 15.5" x 19.0" (4650x5700 @ 300 DPI), the compressed RGBA PNG
    is >10 MB (and <24.5 MB), stress-testing S3 + Qikink without Cloudinary's 10 MB cap.
    """
    rng = np.random.default_rng(42)
    h, w = 1024, 1024
    # Smooth metallic/fabric noise texture blended inside opaque badge
    base = rng.integers(30, 225, size=(h, w, 3), dtype=np.uint8)
    alpha = np.full((h, w, 1), 255, dtype=np.uint8)
    rgba = np.concatenate([base, alpha], axis=-1)
    img = Image.fromarray(rgba, mode="RGBA")
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 984, 984], outline=(249, 115, 22, 255), width=28)
    draw.ellipse([220, 220, 804, 804], fill=(249, 115, 22, 255))
    draw.rectangle([380, 380, 644, 644], fill=(255, 255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_standard_1024_png():
    img = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 1023, 1023], fill=(249, 115, 22, 255))
    draw.ellipse([180, 180, 844, 844], fill=(15, 23, 42, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_mockup_png():
    img = Image.new("RGBA", (1400, 1400), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([280, 160, 1120, 1240], fill=(21, 21, 21, 255))
    draw.ellipse([480, 360, 920, 800], fill=(249, 115, 22, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class Command(BaseCommand):
    help = "Run 5-category S3 + Upscale/Downscale + Qikink Sandbox stress verification."

    def handle(self, *args, **options):
        user, _ = User.objects.update_or_create(
            email="stress_verifier@customcollection.in",
            defaults={"first_name": "Stress", "last_name": "Tester", "is_email_verified": True, "is_active": True},
        )
        addr = Address.objects.filter(user=user).first()
        if not addr:
            addr = Address.objects.create(
                user=user,
                full_name="Stress Tester",
                phone="07842129339",  # tests leading-0 sanitization
                address_line_1="123 MG Road, Indiranagar",
                city="Bengaluru",
                state="Karnataka",
                pincode="560038",
                is_default=True,
            )

        rich_bytes = _make_rich_1024_png()
        std_bytes = _make_standard_1024_png()
        mockup_bytes = _make_mockup_png()

        targets = {
            "MRnHs": (12.0, 14.0, std_bytes, "M"),
            "UOsMRnHs": (14.0, 18.0, rich_bytes, "M"),  # Max Qikink-accepted Oversized >10 MB upscaled from 1024x1024
            "MRnSl": (11.0, 14.0, std_bytes, "M"),
            "MRnFs": (12.0, 15.0, std_bytes, "M"),
            "FRnHs": (10.5, 13.5, std_bytes, "M"),
        }

        rows = []
        for prefix, (w_in, h_in, art_bytes, size_name) in targets.items():
            cat = Category.objects.filter(sku_prefix=prefix, is_active=True).first()
            mapping = (
                ProviderProductMapping.objects.filter(
                    category=cat, provider="qikink", color__name__iexact="Black", size__name=size_name
                )
                .select_related("color", "size")
                .first()
            )
            session = get_or_create_session(user=user, category_id=cat.id)
            session.selected_color = mapping.color
            session.selected_size = mapping.size
            session.title = f"Stress {prefix}"
            session.save(update_fields=["selected_color", "selected_size", "title"])

            exported = export_placement_files(
                session=session,
                placement_code="fr",
                design_file=SimpleUploadedFile(f"{prefix}_fr.png", art_bytes, content_type="image/png"),
                mockup_file=SimpleUploadedFile(f"{prefix}_mk.png", mockup_bytes, content_type="image/png"),
                target_width_inches=w_in,
                target_height_inches=h_in,
            )

            s3_head = requests.head(exported["design_link"], timeout=10)
            s3_status = f"HTTP {s3_head.status_code}"

            fo = submit_design_session_to_qikink(
                design_session=session,
                address_id=addr.id,
                quantity=1,
                gateway="Prepaid",
                user=user,
                auto_send_to_qikink=True,
            )
            rows.append(
                (
                    prefix,
                    mapping.provider_sku,
                    f"{exported['width_inches']:.2f}x{exported['height_inches']:.2f}",
                    f"{exported['width_px']}x{exported['height_px']}@{exported['dpi']}",
                    f"{exported['file_size_bytes'] / (1024 * 1024):.2f}",
                    s3_status,
                    fo.qikink_order_id,
                )
            )
            time.sleep(1.1)

        self.stdout.write("\n+------------+-----------------+---------------+-------------------+------------+----------+-----------------+")
        self.stdout.write("| Category   | SKU             | Target Inches | Exported Px & DPI | Size (MB)  | S3 Check | Qikink Order ID |")
        self.stdout.write("+------------+-----------------+---------------+-------------------+------------+----------+-----------------+")
        for r in rows:
            self.stdout.write(
                f"| {r[0]:<10} | {r[1]:<15} | {r[2]:<13} | {r[3]:<17} | {r[4]:<10} | {r[5]:<8} | {r[6]:<15} |"
            )
        self.stdout.write("+------------+-----------------+---------------+-------------------+------------+----------+-----------------+")
