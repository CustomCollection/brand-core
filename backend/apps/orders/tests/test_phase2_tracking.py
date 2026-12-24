"""
Phase 2 unit & integration tests for Unified Order Flow and 15-Minute TTL Qikink Tracking.
"""

from decimal import Decimal
from datetime import timedelta
from unittest.mock import MagicMock, patch

import razorpay
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Address
from apps.catalog.models import Category, ProviderProductMapping
from apps.common.exceptions import BadRequest
from apps.designer.models import DesignSession, PlacementDesign
from apps.fulfillment.models import FulfillmentOrder
from apps.fulfillment.services import (
    map_qikink_status,
    sanitize_indian_phone,
    send_order_to_qikink,
    submit_design_session_to_qikink,
    sync_order_tracking,
)
from apps.orders.models import Order, OrderItem, Shipment
from apps.payments.models import Payment
from apps.pricing.management.commands.seed_pricing_config import apply_seed_pricing_config
from apps.pricing.services import calculate_qikink_pricing
from apps.products.models import Color, Size

User = get_user_model()


class Phase2OrderAndTrackingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="buyer@example.com",
            password="Password123!",
            first_name="Rohan",
            last_name="Sharma",
        )
        self.address = Address.objects.create(
            user=self.user,
            full_name="Rohan Sharma",
            phone="+91 98765-43210",
            address_line_1="123 MG Road, Indiranagar",
            city="Bengaluru",
            state="Karnataka",
            pincode="560038",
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
        apply_seed_pricing_config()
        self.category.colors.add(self.color)
        self.category.sizes.add(self.size)
        ProviderProductMapping.objects.create(
            category=self.category,
            color=self.color,
            size=self.size,
            provider="qikink",
            provider_sku="MRnHs-Bk-M",
        )

        self.session = DesignSession.objects.create(
            user=self.user,
            category=self.category,
            selected_color=self.color,
            selected_size=self.size,
            title="Classic Crew T-Shirt — Black",
        )
        PlacementDesign.objects.create(
            session=self.session,
            placement="fr",
            has_artwork=True,
            design_image_url="https://res.cloudinary.com/demo/image/upload/print_fr.png",
            preview_mockup_url="https://res.cloudinary.com/demo/image/upload/mockup_fr.png",
            width_inches="10.00",
            height_inches="12.00",
            dpi=300,
            design_code="DSG_TEST1234",
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_phone_sanitization_and_status_mapping(self):
        self.assertEqual(sanitize_indian_phone("+91 98765-43210"), "9876543210")
        self.assertEqual(sanitize_indian_phone("09876543210"), "9876543210")
        self.assertEqual(sanitize_indian_phone("07842129339"), "7842129339")
        with self.assertRaises(BadRequest):
            sanitize_indian_phone("12345")

        self.assertEqual(map_qikink_status("PIcked Up"), ("shipped", Order.Status.SHIPPED))
        self.assertEqual(map_qikink_status("S-Printed"), ("printing", Order.Status.PRINTING))
        self.assertEqual(map_qikink_status("Stitched/QC"), ("packed", Order.Status.PACKED))
        self.assertEqual(map_qikink_status("Out for Delivery"), ("out_for_delivery", Order.Status.OUT_FOR_DELIVERY))
        self.assertEqual(map_qikink_status("RTO Initiated"), ("returned", Order.Status.RETURNED))
        self.assertEqual(map_qikink_status("Returned"), ("returned", Order.Status.RETURNED))
        self.assertEqual(map_qikink_status("Exception"), ("exception", None))

    @override_settings(QIKINK_VERIFY_ASSET_URLS=False)
    @patch("apps.fulfillment.services.QikinkAdapter.get_access_token", return_value="mock-token")
    @patch("apps.fulfillment.services.requests.post")
    def test_unified_order_creation_snapshot_and_idempotency(self, mock_post, _mock_token):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            "message": "Order created successfully",
            "order_id": 987654321,
            "status_code": "200",
        }

        fo = submit_design_session_to_qikink(
            design_session=self.session,
            address_id=self.address.id,
            quantity=1,
            gateway="Prepaid",
            user=self.user,
            idempotency_key="idem-key-123",
            auto_send_to_qikink=True,
        )

        self.assertEqual(fo.qikink_order_id, "987654321")
        self.assertEqual(fo.status, FulfillmentOrder.Status.CREATED)
        self.assertIsNotNone(fo.order)
        self.assertEqual(fo.order.status, Order.Status.SENT_TO_QIKINK)
        self.assertEqual(fo.request_payload["shipping_address"]["phone"], "9876543210")
        self.assertEqual(fo.order.items.first().design_snapshot["placements"][0]["design_code"], "DSG_TEST1234")

        # Retrying with same idempotency_key does not duplicate Qikink POST
        fo2 = submit_design_session_to_qikink(
            design_session=self.session,
            address_id=self.address.id,
            quantity=1,
            gateway="Prepaid",
            user=self.user,
            idempotency_key="idem-key-123",
            auto_send_to_qikink=True,
        )
        self.assertEqual(fo.id, fo2.id)
        self.assertEqual(mock_post.call_count, 1)

        # Mutating saved design later must NOT mutate past OrderItem snapshot
        self.session.title = "Edited Title Later"
        self.session.save()
        item = OrderItem.objects.get(order=fo.order)
        self.assertEqual(item.product_name, "Classic Crew T-Shirt — Black")

    @override_settings(QIKINK_VERIFY_ASSET_URLS=False)
    @patch("apps.fulfillment.services.QikinkAdapter.get_access_token", return_value="mock-token")
    @patch("apps.fulfillment.services.requests.post")
    def test_qikink_failure_records_failed_fulfillment_without_ghost_order(self, mock_post, _mock_token):
        mock_post.return_value.status_code = 400
        mock_post.return_value.json.return_value = {
            "error": "Invalid Print Type ID for This SKU",
            "status_code": "400",
        }

        with self.assertRaises(BadRequest):
            submit_design_session_to_qikink(
                design_session=self.session,
                address_id=self.address.id,
                quantity=1,
                gateway="Prepaid",
                user=self.user,
                idempotency_key="idem-fail-1",
                auto_send_to_qikink=True,
            )

        self.assertEqual(Order.objects.count(), 0)
        failed_fo = FulfillmentOrder.objects.get(idempotency_key="idem-fail-1")
        self.assertEqual(failed_fo.status, FulfillmentOrder.Status.FAILED)
        self.assertIn("Invalid Print Type ID", failed_fo.error_message)

    @override_settings(QIKINK_BASE_URL="https://api.qikink.com")
    @patch("apps.fulfillment.services.QikinkAdapter.fetch_order_by_id")
    def test_15_minute_ttl_tracking_cycle_and_terminal_and_fallback(self, mock_fetch):
        order = Order.objects.create(
            user=self.user,
            shipping_address={"full_name": "Rohan Sharma"},
            subtotal=599,
            shipping_cost=99,
            total=698,
            status=Order.Status.CONFIRMED,
        )
        fo = FulfillmentOrder.objects.create(
            order=order,
            design_session=self.session,
            provider="qikink",
            environment="live",
            qikink_order_number="CC_TESTORDER1",
            qikink_order_id="12345678",
            sku="MRnHs-Bk-M",
            status=FulfillmentOrder.Status.CREATED,
            fulfillment_status="confirmed",
            last_synced_at=None,
        )

        # 1. First view (last_synced_at=None) calls Qikink once and saves status + timestamp
        mock_fetch.return_value = {
            "order_id": 12345678,
            "status": "PIcked Up",
            "shipping_type": "Delhivery Air",
            "shipping": {
                "awb": "AWB998877",
                "courier_provider_name": "Delhivery",
                "tracking_link": "https://track.example.com/AWB998877",
            },
        }
        res1 = self.client.get(f"/api/v1/orders/{order.order_number}/")
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(mock_fetch.call_count, 1)
        data1 = res1.json()["data"]
        self.assertFalse(data1["fulfillment_tracking"]["from_cache"])
        self.assertEqual(data1["status"], "shipped")
        self.assertEqual(data1["fulfillment_tracking"]["awb_number"], "AWB998877")
        self.assertEqual(data1["fulfillment_tracking"]["courier_name"], "Delhivery")
        self.assertTrue(Shipment.objects.filter(order=order, tracking_number="AWB998877").exists())

        # 2. Second view within 15 minutes makes 0 Qikink API calls and returns cached DB state
        mock_fetch.reset_mock()
        res2 = self.client.get(f"/api/v1/orders/{order.order_number}/")
        self.assertEqual(res2.status_code, 200)
        mock_fetch.assert_not_called()
        data2 = res2.json()["data"]
        self.assertTrue(data2["fulfillment_tracking"]["from_cache"])
        self.assertEqual(data2["fulfillment_tracking"]["sync_reason"], "ttl_cache")

        # 3. View after 15+ minutes triggers Qikink again and updates DB
        fo.refresh_from_db()
        fo.last_synced_at = timezone.now() - timedelta(minutes=20)
        fo.save(update_fields=["last_synced_at"])
        mock_fetch.return_value = {
            "order_id": 12345678,
            "status": "Out for Delivery",
            "shipping": {
                "awb": "AWB998877",
                "courier_provider_name": "Delhivery",
                "tracking_link": "https://track.example.com/AWB998877",
            },
        }
        res3 = self.client.get(f"/api/v1/orders/{order.order_number}/")
        self.assertEqual(res3.status_code, 200)
        self.assertEqual(mock_fetch.call_count, 1)
        self.assertEqual(res3.json()["data"]["status"], "out_for_delivery")

        # 4. Qikink timeout/error fallback after stale TTL keeps cached state intact without crashing
        fo.refresh_from_db()
        fo.last_synced_at = timezone.now() - timedelta(minutes=25)
        fo.save(update_fields=["last_synced_at"])
        mock_fetch.side_effect = TimeoutError("Read timed out")
        res_err = self.client.get(f"/api/v1/orders/{order.order_number}/")
        self.assertEqual(res_err.status_code, 200)
        err_data = res_err.json()["data"]
        self.assertEqual(err_data["status"], "out_for_delivery")
        self.assertEqual(err_data["fulfillment_tracking"]["awb_number"], "AWB998877")
        self.assertIn("timed out", err_data["fulfillment_tracking"]["sync_error"])

        # 5. Terminal orders (delivered / cancelled / returned) make 0 Qikink API calls regardless of elapsed time
        mock_fetch.reset_mock()
        mock_fetch.side_effect = None
        for terminal_st in ("delivered", "cancelled", "returned"):
            fo.fulfillment_status = terminal_st
            fo.last_synced_at = timezone.now() - timedelta(days=5)
            fo.save(update_fields=["fulfillment_status", "last_synced_at"])
            tracking = sync_order_tracking(order)
            self.assertEqual(tracking["sync_reason"], "terminal")
            self.assertTrue(tracking["from_cache"])
        mock_fetch.assert_not_called()

    @override_settings(QIKINK_BASE_URL="https://sandbox.qikink.com")
    @patch("apps.fulfillment.services.QikinkAdapter.fetch_order_by_id")
    def test_sandbox_mode_skips_live_get_order_cleanly(self, mock_fetch):
        order = Order.objects.create(
            user=self.user,
            shipping_address={"full_name": "Rohan Sharma"},
            subtotal=599,
            shipping_cost=99,
            total=698,
            status=Order.Status.CONFIRMED,
        )
        FulfillmentOrder.objects.create(
            order=order,
            design_session=self.session,
            provider="qikink",
            environment="sandbox",
            qikink_order_number="CC_SANDBOX1",
            qikink_order_id="51999999",
            sku="MRnHs-Bk-M",
            status=FulfillmentOrder.Status.CREATED,
            fulfillment_status="confirmed",
        )

        res = self.client.get(f"/api/v1/orders/{order.order_number}/")
        self.assertEqual(res.status_code, 200)
        mock_fetch.assert_not_called()
        sbx_data = res.json()["data"]
        self.assertEqual(sbx_data["fulfillment_tracking"]["tracking_mode"], "sandbox")
        self.assertEqual(sbx_data["fulfillment_tracking"]["sync_reason"], "sandbox_unavailable")

    @override_settings(
        QIKINK_VERIFY_ASSET_URLS=False,
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="rzp_test_secret",
    )
    @patch("apps.fulfillment.services.get_razorpay_client")
    @patch("apps.fulfillment.services.QikinkAdapter.get_access_token", return_value="mock-token")
    @patch("apps.fulfillment.services.requests.post")
    def test_prepaid_razorpay_flow_verifies_before_qikink_and_avoids_ghost_orders(
        self, mock_post, _mock_token, mock_rzp_client_fn
    ):
        expected_pricing = calculate_qikink_pricing(
            category=self.category,
            placements=[{"zone": "fr", "width_in": 10.0, "height_in": 12.0}],
            is_cod=False,
            air_shipping=False,
            quantity=1,
        )
        expected_paise = int(expected_pricing["decimals"]["customer_total"] * 100)

        rzp_client = MagicMock()
        rzp_client.order.create.return_value = {"id": "order_RzpTest123"}
        rzp_client.order.fetch.return_value = {
            "id": "order_RzpTest123",
            "amount": expected_paise,
            "notes": {"session_id": str(self.session.id)},
        }
        mock_rzp_client_fn.return_value = rzp_client

        # 1. Create Prepaid Razorpay order: NO platform Order or Qikink call yet
        res_create = self.client.post(
            "/api/v1/fulfillment/create-prepaid-payment/",
            {
                "session_id": str(self.session.id),
                "address_id": self.address.id,
                "size_id": self.size.id,
                "quantity": 1,
                "gateway": "Prepaid",
                "idempotency_key": "prepaid-idem-1",
            },
            format="json",
        )
        self.assertEqual(res_create.status_code, 200)
        self.assertEqual(res_create.json()["data"]["razorpay_order_id"], "order_RzpTest123")
        self.assertEqual(res_create.json()["data"]["amount"], expected_paise)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(FulfillmentOrder.objects.count(), 0)
        mock_post.assert_not_called()

        # 2. Invalid signature rejects without creating Order or calling Qikink
        rzp_client.utility.verify_payment_signature.side_effect = razorpay.errors.SignatureVerificationError("bad sig")
        res_bad = self.client.post(
            "/api/v1/fulfillment/verify-prepaid-payment/",
            {
                "session_id": str(self.session.id),
                "address_id": self.address.id,
                "size_id": self.size.id,
                "quantity": 1,
                "gateway": "Prepaid",
                "idempotency_key": "prepaid-idem-1",
                "razorpay_order_id": "order_RzpTest123",
                "razorpay_payment_id": "pay_Bad1",
                "razorpay_signature": "bad_sig",
            },
            format="json",
        )
        self.assertEqual(res_bad.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        mock_post.assert_not_called()

        # 3. Valid signature verifies payment and places Order into pending_review (0 automatic Qikink calls!)
        rzp_client.utility.verify_payment_signature.side_effect = None
        res_ok = self.client.post(
            "/api/v1/fulfillment/verify-prepaid-payment/",
            {
                "session_id": str(self.session.id),
                "address_id": self.address.id,
                "size_id": self.size.id,
                "quantity": 1,
                "gateway": "Prepaid",
                "idempotency_key": "prepaid-idem-1",
                "razorpay_order_id": "order_RzpTest123",
                "razorpay_payment_id": "pay_Valid123",
                "razorpay_signature": "valid_sig",
            },
            format="json",
        )
        self.assertEqual(res_ok.status_code, 201)
        data = res_ok.json()["data"]
        self.assertEqual(data["status"], Order.Status.PENDING_REVIEW)
        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.first()
        self.assertEqual(order.status, Order.Status.PENDING_REVIEW)
        pay = Payment.objects.get(order=order)
        self.assertEqual(pay.method, "razorpay")
        self.assertEqual(pay.status, "paid")
        self.assertEqual(pay.razorpay_payment_id, "pay_Valid123")
        mock_post.assert_not_called()

        # 4. Admin clicks 'Send to Qikink' -> dispatches to Qikink and updates Order -> sent_to_qikink
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            "message": "Order created successfully",
            "order_id": 77889900,
            "status_code": "200",
        }
        sent_order, sent_fo = send_order_to_qikink(order.id)
        self.assertEqual(sent_order.status, Order.Status.SENT_TO_QIKINK)
        self.assertEqual(sent_order.qikink_order_id, "77889900")
        self.assertEqual(sent_fo.qikink_order_id, "77889900")
        mock_post.assert_called_once()
