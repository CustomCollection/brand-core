"""
Tests for Qikink Zero-Loss Pricing Engine, /api/pricing/calculate/, Manual Order
Review Workflow, Duplicate-Safe Admin Qikink Dispatch, and Unfold Admin Views.
"""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import Address
from apps.catalog.models import Category, PrintingMethod, ProviderProductMapping
from apps.common.exceptions import BadRequest
from apps.designer.models import DesignSession, PlacementDesign
from apps.fulfillment.models import FulfillmentOrder
from apps.fulfillment.services import (
    mark_order_call_confirmed,
    send_order_to_qikink,
    submit_design_session_to_qikink,
)
from apps.orders.models import Order
from apps.pricing.management.commands.seed_pricing_config import apply_seed_pricing_config
from apps.pricing.models import SitePricingConfig
from apps.pricing.services import calculate_qikink_pricing
from apps.products.models import Color, Size

User = get_user_model()


class QikinkPricingAndReviewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="customer@example.com",
            password="Password123!",
            first_name="Aarav",
            last_name="Patel",
        )
        self.admin_user = User.objects.create_superuser(
            email="admin@customcollection.in",
            password="AdminPassword123!",
            first_name="Admin",
            last_name="Ops",
        )
        self.address = Address.objects.create(
            user=self.user,
            full_name="Aarav Patel",
            phone="+91 98765-43210",
            address_line_1="42 Residency Road",
            city="Bengaluru",
            state="Karnataka",
            pincode="560025",
            is_default=True,
        )
        self.color = Color.objects.create(name="Black", hex_code="#151515")
        self.size = Size.objects.create(name="M", sort_order=2)
        self.category = Category.objects.create(
            name="Classic Crew T-Shirt",
            slug="classic-crew-t-shirt",
            sku_prefix="MRnHs",
            qikink_style_code="UC21",
            qikink_base_price=Decimal("185.00"),
            safety_buffer=Decimal("20.00"),
            profit=Decimal("220.00"),
            gst_percent=Decimal("5.00"),
            default_color=self.color,
        )
        self.category.colors.add(self.color)
        self.category.sizes.add(self.size)
        ProviderProductMapping.objects.create(
            category=self.category,
            color=self.color,
            size=self.size,
            provider="qikink",
            provider_sku="MRnHs-Bk-M",
        )
        apply_seed_pricing_config()
        self.dtf = PrintingMethod.objects.get(code="dtf")
        self.cfg = SitePricingConfig.get_config()

        self.session = DesignSession.objects.create(
            user=self.user,
            category=self.category,
            selected_color=self.color,
            selected_size=self.size,
            selected_printing_method=self.dtf,
            title="UC21 Graphic Drop",
        )
        PlacementDesign.objects.create(
            session=self.session,
            placement="fr",
            has_artwork=True,
            design_image_url="https://example-bucket.s3.ap-south-1.amazonaws.com/orders/print_files/fr.png",
            preview_mockup_url="https://example-bucket.s3.ap-south-1.amazonaws.com/orders/mockups/fr.png",
            width_inches=Decimal("12.00"),
            height_inches=Decimal("14.00"),
            dpi=300,
            design_code="DSG_UNIT001",
        )
        PlacementDesign.objects.create(
            session=self.session,
            placement="lp",
            has_artwork=True,
            design_image_url="https://example-bucket.s3.ap-south-1.amazonaws.com/orders/print_files/lp.png",
            preview_mockup_url="https://example-bucket.s3.ap-south-1.amazonaws.com/orders/mockups/lp.png",
            width_inches=Decimal("3.50"),
            height_inches=Decimal("3.50"),
            dpi=300,
            design_code="DSG_UNIT002",
        )

        self.api_client = APIClient()

    def test_exact_pricing_formula_and_zero_loss_floor(self):
        # Front 12x14 (168 * 0.75 = 126.00) + Pocket (50.00) = 176.00 print_total
        # qikink_subtotal = 185 + 176 = 361.00
        # gst = round(361 * 0.05, 2) = 18.05
        # shipping (surface) = 50.00, cod = 0.00
        # actual_qikink_cost = 361 + 18.05 + 50.00 = 429.05
        # customer_total = 429.05 + 20.00 + 220.00 = 669.05
        res = calculate_qikink_pricing(
            category=self.category,
            placements=[
                {"zone": "front", "width_in": 12, "height_in": 14},
                {"zone": "left_chest", "width_in": 3.5, "height_in": 3.5},
            ],
            is_cod=False,
            air_shipping=False,
        )
        self.assertEqual(res["public"]["print_total"], "176.00")
        self.assertEqual(res["public"]["gst_amount"], "18.05")
        self.assertEqual(res["public"]["shipping_cost"], "50.00")
        self.assertEqual(res["public"]["cod_fee"], "0.00")
        self.assertEqual(res["internal"]["actual_qikink_cost"], "429.05")
        self.assertEqual(res["public"]["total_price"], "669.05")

        # Small front print (5x5 -> 18.75) clamps to min_charge 80.00; profit=0 + air + COD still preserves safety_buffer
        self.category.profit = Decimal("0.00")
        self.category.save()
        res_zero = calculate_qikink_pricing(
            category=self.category,
            placements=[{"zone": "front", "width_in": 5, "height_in": 5}],
            is_cod=True,
            air_shipping=True,
        )
        self.assertEqual(res_zero["public"]["print_total"], "80.00")
        self.assertEqual(res_zero["public"]["shipping_cost"], "63.70")
        self.assertEqual(res_zero["public"]["cod_fee"], "40.12")
        self.assertGreater(
            res_zero["decimals"]["customer_total"],
            res_zero["decimals"]["actual_qikink_cost"],
        )
        self.assertEqual(res_zero["decimals"]["net_margin"], Decimal("20.00"))

    def test_public_pricing_endpoint_hides_profit_and_safety_buffer(self):
        res = self.api_client.post(
            "/api/pricing/calculate/",
            {
                "category_id": self.category.id,
                "placements": [
                    {"zone": "front", "width_in": 12, "height_in": 14},
                    {"zone": "left_sleeve", "width_in": 3, "height_in": 3},
                ],
                "is_cod": True,
                "air_shipping": True,
            },
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertNotIn("profit", data)
        self.assertNotIn("safety_buffer", data)
        self.assertNotIn("qikink_base_price", data)
        self.assertNotIn("actual_qikink_cost", data)
        self.assertEqual(data["base_display_price"], "425.00")
        self.assertEqual(data["print_total"], "176.00")
        self.assertEqual(data["shipping_cost"], "63.70")
        self.assertEqual(data["cod_fee"], "40.12")
        # Line items sum strictly equals total_price
        summed = (
            Decimal(data["base_display_price"])
            + Decimal(data["print_total"])
            + Decimal(data["gst_amount"])
            + Decimal(data["shipping_cost"])
            + Decimal(data["cod_fee"])
        )
        self.assertEqual(summed, Decimal(data["total_price"]))

    @override_settings(QIKINK_VERIFY_ASSET_URLS=False)
    @patch("apps.fulfillment.services.requests.post")
    def test_manual_review_lifecycle_prevents_auto_qikink_and_duplicates(self, mock_post):
        # 1. Customer places order -> queued as pending_review with 0 Qikink API calls
        fo = submit_design_session_to_qikink(
            design_session=self.session,
            address_id=self.address.id,
            quantity=1,
            gateway="COD",
            air_shipping=True,
            user=self.user,
            idempotency_key="manual-review-1",
        )
        mock_post.assert_not_called()
        order = fo.order
        self.assertIsNotNone(order)
        self.assertEqual(order.status, Order.Status.PENDING_REVIEW)
        self.assertEqual(order.customer_phone, "9876543210")
        self.assertFalse(order.call_confirmed)
        self.assertGreater(order.actual_qikink_cost, Decimal("0.00"))
        self.assertEqual(order.net_margin, Decimal("240.00"))  # buffer 20 + profit 220

        # 2. Admin marks Call Confirmed
        confirmed = mark_order_call_confirmed(order.id)
        self.assertEqual(confirmed.status, Order.Status.CONFIRMED_BY_CALL)
        self.assertTrue(confirmed.call_confirmed)

        # 3. Admin sends to Qikink -> failure records qikink_failed & error cleanly
        with patch("apps.fulfillment.services.QikinkAdapter.get_access_token", return_value="tok"):
            mock_post.return_value.status_code = 400
            mock_post.return_value.json.return_value = {"error": "Temporary sandbox glitch", "status_code": "400"}
            with self.assertRaises(BadRequest):
                send_order_to_qikink(order.id)

            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.QIKINK_FAILED)
            self.assertIn("Temporary sandbox glitch", order.qikink_error)

            # 4. Admin retries Send to Qikink -> succeeds and locks against duplicates
            mock_post.reset_mock()
            mock_post.return_value.status_code = 200
            mock_post.return_value.json.return_value = {
                "message": "Order created",
                "order_id": 65432198,
                "status_code": "200",
            }
            updated_order, updated_fo = send_order_to_qikink(order.id)
            self.assertEqual(updated_order.status, Order.Status.SENT_TO_QIKINK)
            self.assertEqual(updated_order.qikink_order_id, "65432198")
            self.assertIsNotNone(updated_order.sent_at)
            self.assertEqual(updated_fo.status, FulfillmentOrder.Status.CREATED)
            self.assertEqual(mock_post.call_count, 1)

            # 5. Second click is strictly blocked (0 extra Qikink HTTP calls)
            with self.assertRaises(BadRequest):
                send_order_to_qikink(order.id)
            self.assertEqual(mock_post.call_count, 1)

    @override_settings(QIKINK_VERIFY_ASSET_URLS=False)
    def test_unfold_admin_pages_render_cleanly(self):
        submit_design_session_to_qikink(
            design_session=self.session,
            address_id=self.address.id,
            quantity=1,
            gateway="Prepaid",
            user=self.user,
        )
        order = Order.objects.first()

        self.client.force_login(self.admin_user)
        for url in (
            "/admin/",
            "/admin/orders/order/",
            f"/admin/orders/order/{order.pk}/change/",
            "/admin/catalog/category/",
            "/admin/catalog/printingmethod/",
            "/admin/pricing/sitepricingconfig/",
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Admin page {url} returned {resp.status_code}")

    @override_settings(QIKINK_VERIFY_ASSET_URLS=False)
    def test_public_apis_never_leak_vendor_or_margin_fields_and_block_non_staff(self):
        from rest_framework.test import APIClient

        fo = submit_design_session_to_qikink(
            design_session=self.session,
            address_id=self.address.id,
            quantity=1,
            gateway="COD",
            user=self.user,
        )
        order = fo.order

        # 1. Customer order detail endpoint hides internal margins and vendor strings
        api_client = APIClient()
        api_client.force_authenticate(user=self.user)
        order_res = api_client.get(f"/api/v1/orders/{order.order_number}/")
        self.assertEqual(order_res.status_code, 200)
        order_body = str(order_res.json()).lower()
        for forbidden in ("profit", "safety_buffer", "actual_qikink_cost", "net_margin", "qikink"):
            self.assertNotIn(forbidden, order_body)

        # 2. Catalog endpoints do not expose Qikink SKU/print codes
        cat_res = api_client.get(f"/api/v1/catalog/categories/{self.category.slug}/")
        self.assertEqual(cat_res.status_code, 200)
        self.assertNotIn("qikink", str(cat_res.json()).lower())

        pm_res = api_client.get("/api/v1/catalog/printing-methods/")
        self.assertEqual(pm_res.status_code, 200)
        self.assertNotIn("qikink", str(pm_res.json()).lower())

        # 3. Non-staff regular user cannot hit admin review/dispatch endpoints
        self.client.force_login(self.user)
        for admin_url in (
            f"/admin/orders/order/{order.pk}/send-to-qikink/",
            f"/admin/orders/order/{order.pk}/confirm-call/",
        ):
            r = self.client.post(admin_url)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/admin/login/", r.url)

    @override_settings(
        QIKINK_BASE_URL="https://api.qikink.com",
        QIKINK_CLIENT_ID="cid_live",
        QIKINK_CLIENT_SECRET="secret_live",
        QIKINK_SANDBOX_SECRET="secret_sandbox",
    )
    def test_qikink_adapter_uses_live_secret_on_live_url(self):
        from apps.fulfillment.services import QikinkAdapter

        adapter = QikinkAdapter()
        self.assertFalse(adapter.is_sandbox)
        self.assertEqual(adapter.base_url, "https://api.qikink.com")
        self.assertEqual(adapter.client_secret, "secret_live")

    @override_settings(
        QIKINK_BASE_URL="https://sandbox.qikink.com",
        QIKINK_CLIENT_ID="cid_sbx",
        QIKINK_CLIENT_SECRET="",
        QIKINK_SANDBOX_SECRET="secret_sandbox",
    )
    def test_qikink_adapter_uses_sandbox_secret_on_sandbox_url(self):
        from apps.fulfillment.services import QikinkAdapter

        adapter = QikinkAdapter()
        self.assertTrue(adapter.is_sandbox)
        self.assertEqual(adapter.base_url, "https://sandbox.qikink.com")
        self.assertEqual(adapter.client_secret, "secret_sandbox")
