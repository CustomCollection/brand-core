"""
End-to-end Qikink Sandbox Smoke Test Command (Phase 1 Verification).

Generates a sample 300 DPI transparent PNG and composite mockup PNG, uploads
both to AWS S3, creates a DesignSession for a seeded category, submits an
order to Qikink Sandbox (`POST /api/order/create`), and prints the sanitized
request payload and Qikink Sandbox response.

Usage:
    python manage.py test_qikink_sandbox [--sku MRnHs-Bk-M]
"""

import io
import json
from PIL import Image, ImageDraw
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand

from apps.catalog.models import Category, ProviderProductMapping
from apps.designer.services import export_placement_files, get_or_create_session
from apps.fulfillment.services import submit_design_session_to_qikink


class Command(BaseCommand):
    help = "Run an end-to-end Qikink Sandbox DTF order test and print request/response."

    def add_arguments(self, parser):
        parser.add_argument(
            "--sku",
            type=str,
            default="MRnHs-Bk-M",
            help="Known valid Qikink blank SKU to test (e.g. MRnHs-Bk-M or UOsMRnHs-Bk-S)",
        )

    def handle(self, *args, **options):
        target_sku = options["sku"]
        mapping = (
            ProviderProductMapping.objects.filter(provider="qikink", provider_sku=target_sku)
            .select_related("category", "color", "size")
            .first()
        )
        if not mapping:
            mapping = (
                ProviderProductMapping.objects.filter(provider="qikink")
                .select_related("category", "color", "size")
                .first()
            )
        if not mapping:
            self.stderr.write(self.style.ERROR("No ProviderProductMapping rows found. Run seed_catalog first."))
            return

        category = mapping.category
        session = get_or_create_session(category_id=category.id)
        session.selected_color = mapping.color
        session.selected_size = mapping.size
        session.save(update_fields=["selected_color", "selected_size"])

        # Generate sample 300 DPI transparent print PNG (6"x6" = 1800x1800px) with transparent margin to test trimming
        print_img = Image.new("RGBA", (2000, 2000), (0, 0, 0, 0))
        draw = ImageDraw.Draw(print_img)
        draw.ellipse([100, 100, 1900, 1900], fill=(249, 115, 22, 255))
        draw.rectangle([500, 600, 1500, 1400], fill=(255, 255, 255, 255))
        p_buf = io.BytesIO()
        print_img.save(p_buf, format="PNG", dpi=(300, 300))

        # Generate sample composite mockup PNG (1000x1000)
        mockup_img = Image.new("RGBA", (1000, 1000), (255, 255, 255, 255))
        mdraw = ImageDraw.Draw(mockup_img)
        mdraw.rectangle([200, 120, 800, 880], fill=(21, 21, 21, 255))
        mdraw.ellipse([370, 270, 630, 530], fill=(249, 115, 22, 255))
        m_buf = io.BytesIO()
        mockup_img.save(m_buf, format="PNG")

        design_upload = SimpleUploadedFile("fr_print_300dpi.png", p_buf.getvalue(), content_type="image/png")
        mockup_upload = SimpleUploadedFile("fr_mockup.png", m_buf.getvalue(), content_type="image/png")

        exported = export_placement_files(session, "fr", design_upload, mockup_upload)
        self.stdout.write(f"Exported placement: {json.dumps(exported, indent=2)}")

        shipping_address = {
            "first_name": "Sandbox",
            "last_name": "Tester",
            "address1": "123 MG Road, Indiranagar",
            "phone": "9876543210",
            "email": "sandbox@customcollection.in",
            "city": "Bengaluru",
            "zip": "560038",
            "province": "Karnataka",
            "country_code": "IN",
        }

        fo = submit_design_session_to_qikink(
            design_session=session,
            shipping_address=shipping_address,
            quantity=1,
            gateway="Prepaid",
            auto_send_to_qikink=True,
        )

        self.stdout.write("\n=== SANITIZED QIKINK REQUEST PAYLOAD ===")
        self.stdout.write(json.dumps(fo.request_payload, indent=2))
        self.stdout.write("\n=== QIKINK SANDBOX API RESPONSE ===")
        self.stdout.write(json.dumps(fo.response_payload, indent=2))
        self.stdout.write(
            self.style.SUCCESS(
                f"\nSUCCESS: Qikink Order ID = {fo.qikink_order_id}, order_number = {fo.qikink_order_number}"
            )
        )
