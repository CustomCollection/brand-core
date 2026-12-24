"""
5-Category Qikink Sandbox Verification Suite (Phase 1.5 Task 3).

1. Tests all 5 categories (MRnHs, UOsMRnHs, MRnSl, MRnFs, FRnHs) against
   POST https://sandbox.qikink.com/api/order/create using real 300 DPI
   exported AWS S3 URLs (design_link + mockup_link).
2. Tests a multi-placement order (fr + bk + lp) to verify Qikink accepts
   multiple items in designs[].
3. Validates mapped colors per category against Qikink Sandbox and prints a
   pass/fail table flagging any rejected color SKUs.

Usage:
    python manage.py verify_qikink_catalog
    python manage.py verify_qikink_catalog --skip-colors
"""

import io
import time
from PIL import Image, ImageDraw
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand

from apps.catalog.models import Category, ProviderProductMapping
from apps.common.exceptions import BadRequest
from apps.designer.services import export_placement_files, get_or_create_session
from apps.fulfillment.services import (
    DTF_PRINT_TYPE_ID,
    QikinkAdapter,
    format_qikink_design_code,
    format_qikink_order_number,
    normalize_shipping_address,
    submit_design_session_to_qikink,
)


def _make_sample_pngs(print_size=(2000, 2000), margin=100):
    """Create a 300 DPI transparent print PNG and composite mockup PNG."""
    w, h = print_size
    print_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(print_img)
    draw.ellipse([margin, margin, w - margin, h - margin], fill=(249, 115, 22, 255))
    inner_x0, inner_y0 = int(w * 0.28), int(h * 0.28)
    inner_x1, inner_y1 = int(w * 0.72), int(h * 0.72)
    draw.rectangle([inner_x0, inner_y0, inner_x1, inner_y1], fill=(255, 255, 255, 255))
    p_buf = io.BytesIO()
    print_img.save(p_buf, format="PNG", dpi=(300, 300))

    mockup_img = Image.new("RGBA", (1000, 1000), (255, 255, 255, 255))
    mdraw = ImageDraw.Draw(mockup_img)
    mdraw.rectangle([200, 120, 800, 880], fill=(21, 21, 21, 255))
    mdraw.ellipse([370, 270, 630, 530], fill=(249, 115, 22, 255))
    m_buf = io.BytesIO()
    mockup_img.save(m_buf, format="PNG")
    return p_buf.getvalue(), m_buf.getvalue()


SAMPLE_SHIPPING_ADDRESS = {
    "first_name": "Sandbox",
    "last_name": "Verifier",
    "address1": "123 MG Road, Indiranagar",
    "phone": "9876543210",
    "email": "sandbox@customcollection.in",
    "city": "Bengaluru",
    "zip": "560038",
    "province": "Karnataka",
    "country_code": "IN",
}


class Command(BaseCommand):
    help = "Verify all 5 garment categories, multi-placement designs[], and color SKUs against Qikink Sandbox."

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-colors",
            action="store_true",
            help="Skip per-color SKU probing across every mapped color for all 5 categories.",
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=1.1,
            help="Seconds to pause between API requests to respect Qikink's 60 req/min rate limit.",
        )

    def _pick_default_mapping(self, category):
        for size_name in ("M", "S", "L"):
            m = (
                ProviderProductMapping.objects.filter(
                    category=category,
                    provider="qikink",
                    color__name__iexact="Black",
                    size__name=size_name,
                )
                .select_related("color", "size")
                .first()
            )
            if m:
                return m
        return (
            ProviderProductMapping.objects.filter(category=category, provider="qikink")
            .select_related("color", "size")
            .first()
        )

    def handle(self, *args, **options):
        delay = max(0.2, float(options["delay"]))
        categories = list(Category.objects.filter(is_active=True).order_by("sort_order", "name"))
        if not categories:
            self.stderr.write(self.style.ERROR("No active categories found. Run seed_catalog first."))
            return

        fr_print_bytes, mockup_bytes = _make_sample_pngs((2000, 2000), margin=100)
        lp_print_bytes, _ = _make_sample_pngs((1100, 1100), margin=100)

        results = []
        ref_urls = None  # Reuse exported 300 DPI URLs for color probes

        self.stdout.write("\n=== 1. ALL-CATEGORY SANDBOX ORDER VERIFICATION (DTF print_type_id=17) ===")
        for cat in categories:
            mapping = self._pick_default_mapping(cat)
            if not mapping:
                results.append((cat.sku_prefix, "-", "fr", "NO_SKU", "Missing ProviderProductMapping"))
                continue

            session = get_or_create_session(category_id=cat.id)
            session.selected_color = mapping.color
            session.selected_size = mapping.size
            session.save(update_fields=["selected_color", "selected_size"])

            exported = export_placement_files(
                session,
                "fr",
                SimpleUploadedFile(f"{cat.sku_prefix}_fr.png", fr_print_bytes, content_type="image/png"),
                SimpleUploadedFile(f"{cat.sku_prefix}_mockup.png", mockup_bytes, content_type="image/png"),
            )
            if ref_urls is None:
                ref_urls = exported

            try:
                fo = submit_design_session_to_qikink(
                    design_session=session,
                    shipping_address=SAMPLE_SHIPPING_ADDRESS,
                    quantity=1,
                    gateway="Prepaid",
                    auto_send_to_qikink=True,
                )
                results.append((cat.sku_prefix, mapping.provider_sku, "fr", "200", f"order_id={fo.qikink_order_id}"))
            except BadRequest as exc:
                results.append((cat.sku_prefix, mapping.provider_sku, "fr", "ERR", str(exc)))

            time.sleep(delay)

        self.stdout.write("\n=== 2. MULTI-PLACEMENT SANDBOX ORDER VERIFICATION (fr + bk + lp) ===")
        crew_cat = Category.objects.filter(sku_prefix="MRnHs", is_active=True).first() or categories[0]
        crew_mapping = self._pick_default_mapping(crew_cat)
        if crew_mapping:
            mp_session = get_or_create_session(category_id=crew_cat.id)
            mp_session.selected_color = crew_mapping.color
            mp_session.selected_size = crew_mapping.size
            mp_session.save(update_fields=["selected_color", "selected_size"])

            for code, pbytes in (("fr", fr_print_bytes), ("bk", fr_print_bytes), ("lp", lp_print_bytes)):
                export_placement_files(
                    mp_session,
                    code,
                    SimpleUploadedFile(f"mp_{code}.png", pbytes, content_type="image/png"),
                    SimpleUploadedFile(f"mp_{code}_mockup.png", mockup_bytes, content_type="image/png"),
                )
            try:
                fo = submit_design_session_to_qikink(
                    design_session=mp_session,
                    shipping_address=SAMPLE_SHIPPING_ADDRESS,
                    quantity=1,
                    gateway="Prepaid",
                    auto_send_to_qikink=True,
                )
                results.append(
                    (f"{crew_cat.sku_prefix} (MULTI)", crew_mapping.provider_sku, "fr+bk+lp", "200", f"order_id={fo.qikink_order_id}")
                )
            except BadRequest as exc:
                results.append((f"{crew_cat.sku_prefix} (MULTI)", crew_mapping.provider_sku, "fr+bk+lp", "ERR", str(exc)))
            time.sleep(delay)

        self.stdout.write("\n+----------------------+--------------------+------------+--------+----------------------------------------+")
        self.stdout.write("| Category             | SKU Tested         | Placements | Status | Qikink Order ID / Error                |")
        self.stdout.write("+----------------------+--------------------+------------+--------+----------------------------------------+")
        for cat_lbl, sku_lbl, plc_lbl, st_lbl, msg_lbl in results:
            self.stdout.write(f"| {cat_lbl:<20} | {sku_lbl:<18} | {plc_lbl:<10} | {st_lbl:<6} | {msg_lbl[:38]:<38} |")
        self.stdout.write("+----------------------+--------------------+------------+--------+----------------------------------------+")

        if options["skip_colors"] or not ref_urls:
            return

        self.stdout.write("\n=== 3. PER-CATEGORY COLOR SKU VALIDATION ===")
        adapter = QikinkAdapter()
        clean_addr = normalize_shipping_address(SAMPLE_SHIPPING_ADDRESS)
        color_failures = []
        color_passes = []

        for cat in categories:
            # Pick one representative mapping per mapped color (prefer size M -> S -> first)
            mappings_by_color = {}
            for m in (
                ProviderProductMapping.objects.filter(category=cat, provider="qikink")
                .select_related("color", "size")
                .order_by("color__name", "size__sort_order")
            ):
                cname = m.color.name
                if cname not in mappings_by_color or m.size.name == "M":
                    mappings_by_color[cname] = m

            cat_ok = 0
            cat_fail = []
            for cname, m in mappings_by_color.items():
                payload = {
                    "order_number": format_qikink_order_number(),
                    "qikink_shipping": "1",
                    "gateway": "Prepaid",
                    "total_order_value": f"{cat.base_price:.2f}",
                    "line_items": [
                        {
                            "search_from_my_products": 0,
                            "print_type_id": DTF_PRINT_TYPE_ID,
                            "quantity": "1",
                            "price": f"{cat.base_price:.2f}",
                            "sku": m.provider_sku[:50],
                            "designs": [
                                {
                                    "design_code": format_qikink_design_code(f"CLR_{cat.sku_prefix}_{cname[:8]}"),
                                    "width_inches": f"{ref_urls['width_inches']:.2f}",
                                    "height_inches": f"{ref_urls['height_inches']:.2f}",
                                    "placement_sku": "fr",
                                    "design_link": ref_urls["design_link"],
                                    "mockup_link": ref_urls["mockup_link"],
                                }
                            ],
                        }
                    ],
                    "shipping_address": clean_addr,
                }
                try:
                    fo = adapter.create_order(payload=payload)
                    cat_ok += 1
                    color_passes.append((cat.sku_prefix, cname, m.provider_sku, fo.qikink_order_id))
                except BadRequest as exc:
                    err = str(exc)
                    cat_fail.append((cat.sku_prefix, cname, m.provider_sku, err))
                    color_failures.append((cat.sku_prefix, cname, m.provider_sku, err))
                time.sleep(delay)

            self.stdout.write(
                f"  {cat.sku_prefix:<10} ({cat.name}): {cat_ok}/{len(mappings_by_color)} colors valid in Sandbox"
                + (f" | Rejected: {[f'{c} ({s})' for _, c, s, _ in cat_fail]}" if cat_fail else "")
            )

        if color_failures:
            self.stdout.write("\nFlagged Rejected Color SKUs:")
            self.stdout.write("+------------+----------------------+--------------------+----------------------------------------+")
            self.stdout.write("| Prefix     | Color                | SKU                | Qikink Error                           |")
            self.stdout.write("+------------+----------------------+--------------------+----------------------------------------+")
            for pfx, cname, sku, err in color_failures:
                self.stdout.write(f"| {pfx:<10} | {cname:<20} | {sku:<18} | {err[:38]:<38} |")
            self.stdout.write("+------------+----------------------+--------------------+----------------------------------------+")
        else:
            self.stdout.write(self.style.SUCCESS(f"\nAll {len(color_passes)} category x color SKUs passed Qikink Sandbox validation!"))
