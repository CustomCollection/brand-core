"""
Unit tests for Qikink Sandbox payload formatting & constraints.
"""

from django.test import SimpleTestCase

from apps.common.exceptions import BadRequest
from apps.fulfillment.services import (
    format_qikink_design_code,
    format_qikink_order_number,
    normalize_shipping_address,
    validate_qikink_order_payload,
)


class QikinkFormattingTests(SimpleTestCase):
    def test_order_number_constraints(self):
        # Raw UUID or hyphenated string must be sanitized and <= 15 chars, [A-Za-z0-9_]
        cleaned = format_qikink_order_number("ORD-20261209-ABCD")
        self.assertLessEqual(len(cleaned), 15)
        self.assertRegex(cleaned, r"^[A-Za-z0-9_]+$")

        generated = format_qikink_order_number("550e8400-e29b-41d4-a716-446655440000")
        self.assertLessEqual(len(generated), 15)
        self.assertRegex(generated, r"^[A-Za-z0-9_]+$")

    def test_design_code_constraints(self):
        code = format_qikink_design_code("dsg-very-long-code-exceeding-twenty-chars")
        self.assertLessEqual(len(code), 20)
        self.assertRegex(code, r"^[A-Za-z0-9_]+$")

    def test_address1_overflow_splits_to_address2(self):
        long_addr = "A" * 85 + "12345" + " Overflow Street Sector 5"
        res = normalize_shipping_address(
            {
                "first_name": "Jane",
                "address1": long_addr,
                "phone": "9876543210",
                "email": "jane@example.com",
                "city": "Bengaluru",
                "zip": "560038",
                "province": "Karnataka",
            }
        )
        self.assertLessEqual(len(res["address1"]), 90)
        self.assertIn("Overflow Street", res["address2"])

    def test_shipping_address_always_includes_last_name(self):
        res = normalize_shipping_address(
            {
                "first_name": "Jane",
                "address1": "123 MG Road",
                "phone": "9876543210",
                "email": "jane@example.com",
                "city": "Bengaluru",
                "zip": "560038",
                "province": "Karnataka",
            }
        )
        self.assertIn("last_name", res)
        self.assertEqual(res["last_name"], "")

    def test_validate_payload_rejects_dimensions_exceeding_14x18(self):
        payload = {
            "order_number": "CC_TEST1234",
            "total_order_value": "799.00",
            "qikink_shipping": "1",
            "gateway": "Prepaid",
            "line_items": [
                {
                    "search_from_my_products": 0,
                    "quantity": "1",
                    "price": "799.00",
                    "sku": "UOsMRnHs-Bk-M",
                    "print_type_id": "17",
                    "designs": [
                        {
                            "design_code": "DSG_1234",
                            "width_inches": "15.50",
                            "height_inches": "19.00",
                            "placement_sku": "fr",
                            "design_link": "https://example.com/d.png",
                            "mockup_link": "https://example.com/m.png",
                        }
                    ],
                }
            ],
        }
        with self.assertRaises(BadRequest):
            validate_qikink_order_payload(payload)

        payload["line_items"][0]["designs"][0]["width_inches"] = "14.00"
        payload["line_items"][0]["designs"][0]["height_inches"] = "18.00"
        validate_qikink_order_payload(payload)

    def test_invalid_pincode_rejected(self):
        from apps.common.exceptions import BadRequest
        with self.assertRaises(BadRequest):
            normalize_shipping_address(
                {
                    "first_name": "Jane",
                    "address1": "123 MG Road",
                    "phone": "9876543210",
                    "email": "jane@example.com",
                    "city": "Bengaluru",
                    "zip": "123",
                    "province": "Karnataka",
                }
            )
