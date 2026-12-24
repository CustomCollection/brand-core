"""
Qikink API client, unified Order creation, and 15-minute TTL order tracking service.

Strictly implements docs/Qikink API - Docs.pdf:
  - POST /api/token (application/x-www-form-urlencoded), cached 55 min
  - POST /api/order/create (JSON, search_from_my_products=0, print_type_id="17")
  - GET  /api/order/list?id=<order_id> (live order sync, 15-min TTL + terminal/sandbox guards)
"""

from concurrent.futures import ThreadPoolExecutor
import logging
import re
import time
import uuid
from datetime import timedelta
from decimal import Decimal

import razorpay
import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Address
from apps.catalog.models import ProviderProductMapping
from apps.common.exceptions import BadRequest
from apps.orders.models import Order, OrderItem, Shipment
from apps.orders.services import send_order_confirmation_email
from apps.payments.models import Payment
from apps.payments.services import get_razorpay_client
from apps.pricing.services import calculate_qikink_pricing
from apps.products.models import Size

from .models import FulfillmentOrder, ProviderAuthToken

logger = logging.getLogger(__name__)

QIKINK_TOKEN_CACHE_MINUTES = 55
TRACKING_CACHE_TTL_MINUTES = 15
DTF_PRINT_TYPE_ID = "17"
DTF_MAX_WIDTH_INCHES = 14.0
DTF_MAX_HEIGHT_INCHES = 18.0

TERMINAL_FULFILLMENT_STATUSES = {"delivered", "cancelled", "returned"}

# Case-insensitive mapping from documented Qikink order statuses (PDF p. 26)
# -> (normalized_fulfillment_status, platform_order_status_or_None)
QIKINK_STATUS_MAP = {
    "live": ("confirmed", Order.Status.CONFIRMED),
    "archived": ("confirmed", Order.Status.CONFIRMED),
    "to be printed": ("printing", Order.Status.PRINTING),
    "s-printed": ("printing", Order.Status.PRINTING),
    "partially printed": ("printing", Order.Status.PRINTING),
    "partitally picklisted": ("printing", Order.Status.PRINTING),
    "printed": ("printing", Order.Status.PRINTING),
    "stitched/qc": ("packed", Order.Status.PACKED),
    "dispatch ready": ("packed", Order.Status.PACKED),
    "manifested": ("shipped", Order.Status.SHIPPED),
    "picked up": ("shipped", Order.Status.SHIPPED),
    "in-transit": ("shipped", Order.Status.SHIPPED),
    "in transit": ("shipped", Order.Status.SHIPPED),
    "consignee unavailable": ("shipped", Order.Status.SHIPPED),
    "delivery rescheduled": ("shipped", Order.Status.SHIPPED),
    "oda": ("shipped", Order.Status.SHIPPED),
    "misrouted": ("shipped", Order.Status.SHIPPED),
    "open delivery refused": ("shipped", Order.Status.SHIPPED),
    "otp not shared": ("shipped", Order.Status.SHIPPED),
    "otp verification cancelled": ("shipped", Order.Status.SHIPPED),
    "refused to accept": ("shipped", Order.Status.SHIPPED),
    "residence / office closed": ("shipped", Order.Status.SHIPPED),
    "maximum attempts reached": ("shipped", Order.Status.SHIPPED),
    "not attempted": ("shipped", Order.Status.SHIPPED),
    "out for delivery": ("out_for_delivery", Order.Status.OUT_FOR_DELIVERY),
    "delivered": ("delivered", Order.Status.DELIVERED),
    "self collect": ("delivered", Order.Status.DELIVERED),
    "cancelled": ("cancelled", Order.Status.CANCELLED),
    "returned": ("returned", Order.Status.RETURNED),
    "partially returned": ("returned", Order.Status.RETURNED),
    "reverse pickup initiated": ("returned", Order.Status.RETURNED),
    "rto initiated": ("returned", Order.Status.RETURNED),
    "lost": ("returned", Order.Status.RETURNED),
    "exception": ("exception", None),
    "live-oos": ("exception", None),
    "out of stock": ("exception", None),
    "incorrect/incomplete address": ("exception", None),
    "on hold": ("exception", None),
    "no-data": ("exception", None),
}


def format_qikink_order_number(raw_value=None):
    """
    Build a strictly compliant Qikink order_number:
      - Max 15 characters
      - Only letters, digits, and underscore (a-z, A-Z, 0-9, _)
    """
    if raw_value:
        cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(raw_value))
        cleaned = re.sub(r"_+", "_", cleaned).strip("_")
        if 1 <= len(cleaned) <= 15:
            return cleaned
    return f"CC_{uuid.uuid4().hex[:11].upper()}"


def format_qikink_design_code(raw_code=None):
    """Ensure design_code is non-empty, <= 20 chars, alphanumeric + underscore."""
    if raw_code:
        cleaned = re.sub(r"[^A-Za-z0-9_]", "", str(raw_code))[:20]
        if cleaned:
            return cleaned
    return f"DSG_{uuid.uuid4().hex[:14].upper()}"


def sanitize_indian_phone(raw_phone):
    """
    Normalize a phone number to a clean 10-digit Indian mobile number,
    stripping +91, country code prefixes, spaces, and hyphens.
    """
    digits = re.sub(r"\D", "", str(raw_phone or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    elif len(digits) > 10:
        digits = digits[-10:]

    if len(digits) != 10:
        raise BadRequest("Phone number must be a valid 10-digit mobile number.")
    return digits


def normalize_shipping_address(addr):
    """
    Normalize shipping_address strictly to Qikink's allowed keys & lengths
    (address1 <= 90 chars with overflow moved to address2) and 10-digit phone.
    """
    first_name = str(addr.get("first_name", "")).strip() or "Customer"
    last_name = str(addr.get("last_name", "")).strip()
    raw_addr1 = str(addr.get("address1", "")).strip()
    raw_addr2 = str(addr.get("address2", "")).strip()

    if len(raw_addr1) > 90:
        addr1 = raw_addr1[:90].rstrip()
        overflow = raw_addr1[90:].strip()
        addr2 = f"{overflow} {raw_addr2}".strip() if raw_addr2 else overflow
    else:
        addr1 = raw_addr1
        addr2 = raw_addr2

    phone = sanitize_indian_phone(addr.get("phone", "")) if str(addr.get("phone", "")).strip() else ""
    raw_zip = re.sub(r"\D", "", str(addr.get("zip", "")).strip())
    if len(raw_zip) != 6:
        raise BadRequest("PIN code must be a valid 6-digit Indian postal code.")

    payload = {
        "first_name": first_name,
        "last_name": last_name,
        "address1": addr1,
        "phone": phone,
        "email": str(addr.get("email", "")).strip(),
        "city": str(addr.get("city", "")).strip(),
        "zip": raw_zip,
        "province": str(addr.get("province", "")).strip(),
        "country_code": str(addr.get("country_code", "IN")).strip() or "IN",
    }
    if addr2:
        payload["address2"] = addr2[:90]

    required_fields = ["first_name", "address1", "phone", "email", "city", "zip", "province"]
    missing = [f for f in required_fields if not payload.get(f)]
    if missing:
        raise BadRequest(f"Missing required shipping_address fields: {', '.join(missing)}")

    return payload


def qikink_address_from_model(address, user):
    """
    Convert an apps.accounts.Address instance + User into both a sanitized Qikink
    shipping_address payload and an Order.shipping_address JSON snapshot.
    """
    parts = (address.full_name or "").strip().split(None, 1)
    first_name = parts[0] if parts else (user.first_name or "Customer")
    last_name = parts[1] if len(parts) > 1 else (user.last_name or "")

    qikink_addr = normalize_shipping_address(
        {
            "first_name": first_name,
            "last_name": last_name,
            "address1": address.address_line_1,
            "address2": address.address_line_2,
            "phone": address.phone,
            "email": user.email,
            "city": address.city,
            "zip": address.pincode,
            "province": address.state,
            "country_code": "IN",
        }
    )
    platform_snapshot = {
        "full_name": address.full_name,
        "phone": qikink_addr["phone"],
        "address_line_1": address.address_line_1,
        "address_line_2": address.address_line_2,
        "city": address.city,
        "state": address.state,
        "pincode": address.pincode,
    }
    return qikink_addr, platform_snapshot


def map_qikink_status(raw_status):
    """
    Map Qikink status string case-insensitively to (fulfillment_status, order_status_or_None).
    """
    cleaned = re.sub(r"\s+", " ", str(raw_status or "").strip().lower())
    if not cleaned:
        return ("confirmed", None)
    if cleaned in QIKINK_STATUS_MAP:
        return QIKINK_STATUS_MAP[cleaned]
    if "deliver" in cleaned:
        if "out for" in cleaned:
            return ("out_for_delivery", Order.Status.OUT_FOR_DELIVERY)
        return ("delivered", Order.Status.DELIVERED)
    if "cancel" in cleaned:
        return ("cancelled", Order.Status.CANCELLED)
    if "return" in cleaned or "rto" in cleaned:
        return ("returned", Order.Status.RETURNED)
    if "transit" in cleaned or "picked" in cleaned or "manifest" in cleaned:
        return ("shipped", Order.Status.SHIPPED)
    if "print" in cleaned:
        return ("printing", Order.Status.PRINTING)
    if "stitch" in cleaned or "qc" in cleaned or "dispatch" in cleaned:
        return ("packed", Order.Status.PACKED)
    return ("confirmed", None)


def _post_with_tls_retry(url, **kwargs):
    """Call requests.post with brief retries strictly on TLS/connect handshake drops."""
    for attempt in range(3):
        try:
            return requests.post(url, **kwargs)
        except (requests.exceptions.SSLError, requests.exceptions.ConnectTimeout) as exc:
            if attempt >= 2:
                raise
            logger.warning("Qikink POST connect/TLS retry %s after %s", attempt + 1, exc)
            time.sleep(0.5 * (attempt + 1))


def _get_with_tls_retry(url, **kwargs):
    """Call requests.get with brief retries strictly on TLS/connect handshake drops."""
    for attempt in range(3):
        try:
            return requests.get(url, **kwargs)
        except (requests.exceptions.SSLError, requests.exceptions.ConnectTimeout) as exc:
            if attempt >= 2:
                raise
            logger.warning("Qikink GET connect/TLS retry %s after %s", attempt + 1, exc)
            time.sleep(0.5 * (attempt + 1))


class QikinkAdapter:
    """Adapter encapsulating Qikink Sandbox/Live authentication, order creation, and order lookup."""

    def __init__(self):
        self.client_id = settings.QIKINK_CLIENT_ID
        self.base_url = settings.QIKINK_BASE_URL.rstrip("/")
        self.environment = "sandbox" if "sandbox" in self.base_url.lower() else "live"
        if self.environment == "sandbox":
            self.client_secret = (
                getattr(settings, "QIKINK_SANDBOX_SECRET", "")
                or getattr(settings, "QIKINK_CLIENT_SECRET", "")
            )
        else:
            self.client_secret = getattr(settings, "QIKINK_CLIENT_SECRET", "")

    @property
    def is_sandbox(self):
        return self.environment == "sandbox"

    def _validate_credentials(self):
        if not self.client_id or not self.client_secret:
            expected_key = (
                "QIKINK_SANDBOX_SECRET (or QIKINK_CLIENT_SECRET)"
                if self.is_sandbox
                else "QIKINK_CLIENT_SECRET"
            )
            raise BadRequest(
                f"Qikink {self.environment} credentials are not configured in .env "
                f"(QIKINK_CLIENT_ID and {expected_key})."
            )

    def get_access_token(self, force_refresh=False):
        """
        Retrieve cached Qikink Accesstoken (valid 55 min) or request a new one via
        POST /api/token with application/x-www-form-urlencoded body.
        """
        self._validate_credentials()

        if not force_refresh:
            cached = (
                ProviderAuthToken.objects.filter(
                    provider="qikink",
                    environment=self.environment,
                    expires_at__gt=timezone.now(),
                )
                .order_by("-created_at")
                .first()
            )
            if cached:
                return cached.access_token

        url = f"{self.base_url}/api/token"
        resp = _post_with_tls_retry(
            url,
            data={
                "ClientId": self.client_id,
                "client_secret": self.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=20,
        )

        try:
            body = resp.json()
        except Exception:
            body = {"raw": resp.text}

        if resp.status_code != 200 or not body.get("Accesstoken"):
            logger.error("Qikink token fetch failed (%s): %s", resp.status_code, body)
            raise BadRequest(f"Qikink authentication failed: {body}")

        token = body["Accesstoken"]
        expires_at = timezone.now() + timedelta(minutes=QIKINK_TOKEN_CACHE_MINUTES)
        ProviderAuthToken.objects.create(
            provider="qikink",
            environment=self.environment,
            access_token=token,
            expires_at=expires_at,
        )
        return token

    def create_order(
        self,
        payload,
        order=None,
        design_session=None,
        idempotency_key="",
        fulfillment_order=None,
    ):
        """
        Submit an order payload to POST /api/order/create and persist FulfillmentOrder.
        Records FAILED status cleanly if Qikink rejects or errors out.
        """
        token = self.get_access_token()
        url = f"{self.base_url}/api/order/create"
        headers = {
            "ClientId": str(self.client_id),
            "Accesstoken": str(token),
            "Content-Type": "application/json",
        }

        if fulfillment_order is None or fulfillment_order.status == FulfillmentOrder.Status.FAILED:
            fulfillment_order = FulfillmentOrder.objects.create(
                order=order,
                design_session=design_session,
                provider="qikink",
                environment=self.environment,
                qikink_order_number=payload["order_number"],
                sku=payload["line_items"][0]["sku"] if payload.get("line_items") else "",
                status=FulfillmentOrder.Status.PENDING,
                fulfillment_status="pending",
                idempotency_key=idempotency_key or "",
                request_payload=payload,
            )
        else:
            fulfillment_order.environment = self.environment
            fulfillment_order.request_payload = payload
            fulfillment_order.error_message = ""
            fulfillment_order.save(update_fields=["environment", "request_payload", "error_message", "updated_at"])

        try:
            resp = _post_with_tls_retry(url, json=payload, headers=headers, timeout=30)
            if resp.status_code == 401:
                token = self.get_access_token(force_refresh=True)
                headers["Accesstoken"] = str(token)
                resp = _post_with_tls_retry(url, json=payload, headers=headers, timeout=30)
        except requests.RequestException as exc:
            fulfillment_order.status = FulfillmentOrder.Status.FAILED
            fulfillment_order.error_message = str(exc)
            fulfillment_order.save(update_fields=["status", "error_message", "updated_at"])
            raise BadRequest(f"Qikink order request failed: {exc}")

        try:
            resp_json = resp.json()
        except Exception:
            resp_json = {"raw": resp.text, "status_code": str(resp.status_code)}

        fulfillment_order.response_payload = resp_json

        if resp.status_code == 200 and str(resp_json.get("status_code", "200")) == "200" and resp_json.get("order_id"):
            fulfillment_order.qikink_order_id = str(resp_json["order_id"])
            fulfillment_order.status = FulfillmentOrder.Status.CREATED
            fulfillment_order.fulfillment_status = "confirmed"
            fulfillment_order.raw_qikink_status = "Live"
            fulfillment_order.error_message = ""
            fulfillment_order.save(
                update_fields=[
                    "qikink_order_id",
                    "response_payload",
                    "status",
                    "fulfillment_status",
                    "raw_qikink_status",
                    "error_message",
                    "updated_at",
                ]
            )
            return fulfillment_order

        err_msg = resp_json.get("error") or resp_json.get("message") or str(resp_json)
        fulfillment_order.status = FulfillmentOrder.Status.FAILED
        fulfillment_order.error_message = str(err_msg)
        fulfillment_order.save(update_fields=["response_payload", "status", "error_message", "updated_at"])
        raise BadRequest(f"Qikink order creation failed: {err_msg}")

    def fetch_order_by_id(self, qikink_order_id):
        """
        Query Qikink GET /api/order/list?id=<order_id> (with legacy /api/order fallback).
        Returns the matched order dict or None. Raises on transport/auth/HTTP errors.
        """
        token = self.get_access_token()
        headers = {
            "ClientId": str(self.client_id),
            "Accesstoken": str(token),
        }

        url = f"{self.base_url}/api/order/list"
        resp = _get_with_tls_retry(url, params={"id": str(qikink_order_id)}, headers=headers, timeout=20)
        if resp.status_code == 401:
            token = self.get_access_token(force_refresh=True)
            headers["Accesstoken"] = str(token)
            resp = _get_with_tls_retry(url, params={"id": str(qikink_order_id)}, headers=headers, timeout=20)

        # Fallback to legacy GET /api/order if /api/order/list is unavailable
        if resp.status_code == 404:
            url = f"{self.base_url}/api/order"
            resp = _get_with_tls_retry(url, params={"id": str(qikink_order_id)}, headers=headers, timeout=20)

        if resp.status_code != 200:
            raise BadRequest(f"Qikink tracking HTTP {resp.status_code}: {resp.text[:200]}")

        body = resp.json()
        if isinstance(body, dict) and body.get("success") is False:
            raise BadRequest(body.get("message") or "Qikink tracking returned success=false")

        if isinstance(body, dict) and isinstance(body.get("data"), list):
            rows = body["data"]
        elif isinstance(body, list):
            rows = body
        elif isinstance(body, dict) and body.get("order_id"):
            rows = [body]
        else:
            rows = []

        target = str(qikink_order_id)
        for row in rows:
            if isinstance(row, dict) and str(row.get("order_id", "")) == target:
                return row
        return rows[0] if rows and isinstance(rows[0], dict) else None


def _check_single_public_url(url):
    clean_url = (url or "").strip()
    if not clean_url.startswith("https://") or len(clean_url) > 512:
        raise BadRequest(f"Invalid asset URL for Qikink: {clean_url}")
    try:
        resp = requests.head(clean_url, allow_redirects=True, timeout=10)
        if resp.status_code in (403, 405):
            resp = requests.get(
                clean_url,
                headers={"Range": "bytes=0-0"},
                stream=True,
                allow_redirects=True,
                timeout=10,
            )
        if resp.status_code not in (200, 206):
            raise BadRequest(
                f"Uploaded print/mockup asset URL is not publicly readable (HTTP {resp.status_code}): {clean_url}"
            )
    except requests.RequestException as exc:
        raise BadRequest(f"Failed to verify S3 asset accessibility ({clean_url}): {exc}") from exc


def verify_public_urls_accessible(urls):
    """
    Concurrently confirm every design_link and mockup_link is <= 512 chars HTTPS and
    resolves publicly with HTTP 200 before calling Qikink POST /api/order/create.
    """
    unique_urls = [u for u in dict.fromkeys(urls or []) if u is not None]
    if not unique_urls:
        return
    if len(unique_urls) == 1:
        _check_single_public_url(unique_urls[0])
        return
    with ThreadPoolExecutor(max_workers=min(6, len(unique_urls))) as pool:
        list(pool.map(_check_single_public_url, unique_urls))


def validate_qikink_order_payload(payload):
    """Strict pre-flight validation of Qikink POST /api/order/create JSON schema."""
    order_no = str(payload.get("order_number") or "")
    if not order_no or len(order_no) > 15 or not re.match(r"^[A-Za-z0-9_]+$", order_no):
        raise BadRequest(f"Invalid Qikink order_number: {order_no!r}")

    for field in ("total_order_value", "qikink_shipping", "gateway"):
        if not isinstance(payload.get(field), str) or not payload[field]:
            raise BadRequest(f"Qikink field '{field}' must be a non-empty string.")

    line_items = payload.get("line_items") or []
    if not line_items:
        raise BadRequest("Qikink line_items cannot be empty.")

    for li in line_items:
        if li.get("search_from_my_products") != 0:
            raise BadRequest("search_from_my_products must be 0.")
        if str(li.get("print_type_id")) != DTF_PRINT_TYPE_ID:
            raise BadRequest("print_type_id must be '17' (DTF).")
        if not isinstance(li.get("quantity"), str) or not isinstance(li.get("price"), str):
            raise BadRequest("Line item quantity and price must be strings.")
        for d in li.get("designs") or []:
            dcode = str(d.get("design_code") or "")
            if not dcode or len(dcode) > 20:
                raise BadRequest(f"Invalid Qikink design_code: {dcode!r}")
            for num_k in ("width_inches", "height_inches"):
                if not isinstance(d.get(num_k), str):
                    raise BadRequest(f"Design '{num_k}' must be a string.")
            w_val = float(d["width_inches"])
            h_val = float(d["height_inches"])
            if w_val <= 0 or h_val <= 0:
                raise BadRequest("Design dimensions must be positive.")
            if w_val > DTF_MAX_WIDTH_INCHES or h_val > DTF_MAX_HEIGHT_INCHES:
                raise BadRequest(
                    f"Design dimensions ({w_val}\"x{h_val}\") exceed Qikink max {DTF_MAX_WIDTH_INCHES}\"x{DTF_MAX_HEIGHT_INCHES}\"."
                )


def resolve_qikink_sku(category, color, size):
    """Resolve Qikink blank SKU from ProviderProductMapping or category prefix fallback."""
    mapping = ProviderProductMapping.objects.filter(
        category=category,
        color=color,
        size=size,
        provider="qikink",
    ).first()
    if mapping:
        return mapping.provider_sku

    overrides = (category.color_overrides or {}).get(color.name, {}) if color else {}
    c_code = overrides.get("qikink_color_code", "Bk")
    s_name = size.name if size else "M"
    prefix = category.sku_prefix or "MRnHs"
    return f"{prefix}-{c_code}-{s_name}"


def prepare_design_order_context(
    design_session,
    *,
    shipping_address=None,
    address_id=None,
    size_id=None,
    quantity=1,
    gateway="Prepaid",
    air_shipping=False,
    user=None,
    verify_urls=True,
):
    """
    Validate placements, shipping address, SKU mapping, S3 asset accessibility,
    Qikink payload schema, and server-side zero-loss pricing before creating any order.
    """
    if gateway not in ("COD", "Prepaid"):
        raise BadRequest("gateway must be 'COD' or 'Prepaid' (case-sensitive).")

    qty = int(quantity)
    if qty < 1 or qty > 100:
        raise BadRequest("quantity must be between 1 and 100.")

    effective_user = user if (user and user.is_authenticated) else design_session.user

    if size_id is not None:
        try:
            chosen_size = Size.objects.get(pk=size_id)
            design_session.selected_size = chosen_size
            design_session.save(update_fields=["selected_size", "updated_at"])
        except Size.DoesNotExist:
            raise BadRequest("Selected size not found.")

    active_placements = list(design_session.placements.filter(has_artwork=True))
    if not active_placements:
        raise BadRequest("No placements with artwork found on this design session.")

    designs_payload = []
    snapshot_placements = []
    for p in active_placements:
        design_link = (p.design_image_url or "").strip()
        mockup_link = (p.preview_mockup_url or "").strip()
        if not design_link.startswith("https://") or not mockup_link.startswith("https://"):
            raise BadRequest(
                f"Placement '{p.placement}' must have exported HTTPS design_link and mockup_link URLs."
            )
        if len(design_link) > 512 or len(mockup_link) > 512:
            raise BadRequest(f"URL for placement '{p.placement}' exceeds 512 characters.")

        w_in = float(p.width_inches or 0)
        h_in = float(p.height_inches or 0)
        if w_in <= 0 or h_in <= 0:
            raise BadRequest(f"Placement '{p.placement}' must have positive width_inches and height_inches.")
        if w_in > DTF_MAX_WIDTH_INCHES or h_in > DTF_MAX_HEIGHT_INCHES:
            scale = min(DTF_MAX_WIDTH_INCHES / w_in, DTF_MAX_HEIGHT_INCHES / h_in)
            logger.warning(
                "Scaling placement '%s' from %.2fx%.2f in to fit Qikink %.1fx%.1f in cap",
                p.placement,
                w_in,
                h_in,
                DTF_MAX_WIDTH_INCHES,
                DTF_MAX_HEIGHT_INCHES,
            )
            w_in = round(w_in * scale, 2)
            h_in = round(h_in * scale, 2)

        q_design_code = format_qikink_design_code(p.design_code)
        designs_payload.append(
            {
                "design_code": q_design_code,
                "width_inches": f"{w_in:.2f}",
                "height_inches": f"{h_in:.2f}",
                "placement_sku": p.placement,
                "design_link": design_link,
                "mockup_link": mockup_link,
            }
        )
        snapshot_placements.append(
            {
                "placement": p.placement,
                "placement_label": p.get_placement_display(),
                "design_code": q_design_code,
                "width_inches": round(w_in, 2),
                "height_inches": round(h_in, 2),
                "dpi": p.dpi,
                "design_link": design_link,
                "mockup_link": mockup_link,
            }
        )

    if address_id is not None:
        if not effective_user:
            raise BadRequest("Authentication required to use a saved address.")
        try:
            addr_obj = Address.objects.get(pk=address_id, user=effective_user)
        except Address.DoesNotExist:
            raise BadRequest("Selected shipping address was not found.")
        clean_addr, platform_snapshot = qikink_address_from_model(addr_obj, effective_user)
    elif shipping_address:
        clean_addr = normalize_shipping_address(shipping_address)
        full_name = f"{clean_addr['first_name']} {clean_addr.get('last_name', '')}".strip()
        platform_snapshot = {
            "full_name": full_name,
            "phone": clean_addr["phone"],
            "address_line_1": clean_addr["address1"],
            "address_line_2": clean_addr.get("address2", ""),
            "city": clean_addr["city"],
            "state": clean_addr["province"],
            "pincode": clean_addr["zip"],
        }
    else:
        raise BadRequest("Either address_id or shipping_address is required.")

    category = design_session.category
    color = design_session.selected_color or category.default_color or category.colors.first()
    size = design_session.selected_size or category.sizes.first()
    sku = resolve_qikink_sku(category, color, size)

    # Authoritative server-side Qikink pricing calculation (never trust client totals)
    pricing_placements = [
        {
            "zone": p["placement"],
            "width_in": p["width_inches"],
            "height_in": p["height_inches"],
        }
        for p in snapshot_placements
    ]
    pricing_res = calculate_qikink_pricing(
        category=category,
        placements=pricing_placements,
        print_method=design_session.selected_printing_method,
        is_cod=(gateway == "COD"),
        air_shipping=bool(air_shipping),
        quantity=qty,
    )
    dec = pricing_res["decimals"]
    internal_pricing = pricing_res["internal"]
    print_type_id = str(internal_pricing.get("qikink_print_type_id") or DTF_PRINT_TYPE_ID)

    unit_price = dec["base_display_price"] + dec["print_total_per_unit"]
    subtotal = dec["customer_subtotal"]
    shipping_cost = dec["shipping_cost"]
    total_value = dec["customer_total"]
    actual_qikink_cost = dec["actual_qikink_cost"]
    net_margin = dec["net_margin"]

    if verify_urls and getattr(settings, "QIKINK_VERIFY_ASSET_URLS", True):
        verify_public_urls_accessible(
            [url for d in designs_payload for url in (d["design_link"], d["mockup_link"])]
        )

    payload = {
        "order_number": format_qikink_order_number(),
        "qikink_shipping": "1",
        "gateway": gateway,
        "total_order_value": f"{total_value:.2f}",
        "line_items": [
            {
                "search_from_my_products": 0,
                "print_type_id": print_type_id,
                "quantity": str(qty),
                "price": f"{unit_price:.2f}",
                "sku": sku[:50],
                "designs": designs_payload,
            }
        ],
        "shipping_address": clean_addr,
    }
    validate_qikink_order_payload(payload)

    return {
        "effective_user": effective_user,
        "qty": qty,
        "gateway": gateway,
        "air_shipping": bool(air_shipping),
        "category": category,
        "color": color,
        "size": size,
        "sku": sku,
        "unit_price": unit_price,
        "subtotal": subtotal,
        "shipping_cost": shipping_cost,
        "total_value": total_value,
        "actual_qikink_cost": actual_qikink_cost,
        "net_margin": net_margin,
        "pricing_internal": internal_pricing,
        "customer_phone": clean_addr["phone"],
        "platform_snapshot": platform_snapshot,
        "snapshot_placements": snapshot_placements,
        "payload": payload,
    }


def _persist_internal_design_order(
    *,
    design_session,
    ctx,
    status_value,
    notes,
    fulfillment_order=None,
    payment_record_kwargs=None,
):
    """Create platform Order + OrderItem (with immutable design snapshot) + Payment record."""
    effective_user = ctx["effective_user"]
    if not effective_user:
        return None

    qikink_oid = fulfillment_order.qikink_order_id if (fulfillment_order and fulfillment_order.qikink_order_id) else None
    qikink_resp = fulfillment_order.response_payload if (fulfillment_order and fulfillment_order.response_payload) else None
    sent_at = timezone.now() if status_value == Order.Status.SENT_TO_QIKINK else None

    internal_order = Order.objects.create(
        user=effective_user,
        customer_phone=ctx.get("customer_phone", ""),
        shipping_address=ctx["platform_snapshot"],
        subtotal=ctx["subtotal"],
        shipping_cost=ctx["shipping_cost"],
        total=ctx["total_value"],
        price_breakdown_json=ctx.get("pricing_internal", {}),
        actual_qikink_cost=ctx.get("actual_qikink_cost", Decimal("0.00")),
        net_margin=ctx.get("net_margin", Decimal("0.00")),
        status=status_value,
        notes=notes,
        qikink_order_id=qikink_oid,
        qikink_response_json=qikink_resp,
        sent_at=sent_at,
    )
    snapshot_placements = ctx["snapshot_placements"]
    primary_thumb = (
        design_session.preview_thumbnail_url
        or (snapshot_placements[0]["mockup_link"] if snapshot_placements else "")
    )
    OrderItem.objects.create(
        order=internal_order,
        product_name=design_session.title or ctx["category"].name,
        product_slug=ctx["category"].slug,
        product_image_url=primary_thumb[:500],
        price=ctx["unit_price"],
        size=ctx["size"].name if ctx["size"] else "M",
        color=ctx["color"].name if ctx["color"] else "White",
        quantity=ctx["qty"],
        design_snapshot={
            "session_id": str(design_session.id),
            "title": design_session.title,
            "category_name": ctx["category"].name,
            "category_slug": ctx["category"].slug,
            "sku": ctx["sku"],
            "color_name": ctx["color"].name if ctx["color"] else "White",
            "color_hex": ctx["color"].hex_code if ctx["color"] else "#FFFFFF",
            "size_name": ctx["size"].name if ctx["size"] else "M",
            "gateway": ctx["gateway"],
            "air_shipping": ctx.get("air_shipping", False),
            "pricing_breakdown": ctx.get("pricing_internal", {}),
            "placements": snapshot_placements,
        },
    )

    if payment_record_kwargs:
        Payment.objects.create(
            order=internal_order,
            method="razorpay",
            amount=ctx["total_value"],
            status="paid",
            paid_at=timezone.now(),
            **payment_record_kwargs,
        )
    elif ctx["gateway"] == "COD":
        Payment.objects.create(
            order=internal_order,
            method="cod",
            amount=ctx["total_value"],
            status="pending",
        )

    if fulfillment_order:
        fulfillment_order.order = internal_order
        fulfillment_order.save(update_fields=["order", "updated_at"])

    if not design_session.preview_thumbnail_url and snapshot_placements:
        design_session.preview_thumbnail_url = snapshot_placements[0]["mockup_link"]
    design_session.is_saved = True
    design_session.status = design_session.Status.ORDERED
    design_session.save(update_fields=["is_saved", "status", "preview_thumbnail_url", "updated_at"])
    return internal_order


def submit_design_session_to_qikink(
    design_session,
    shipping_address=None,
    address_id=None,
    size_id=None,
    quantity=1,
    gateway="Prepaid",
    air_shipping=False,
    user=None,
    idempotency_key="",
    payment_record_kwargs=None,
    auto_send_to_qikink=False,
):
    """
    Unified custom design order placement:
      - Computes zero-loss Qikink pricing & margin snapshot server-side
      - Default (auto_send_to_qikink=False): creates Order in `pending_review`
        plus a queued FulfillmentOrder WITHOUT calling Qikink yet, allowing
        admin call verification and one-click 'Send to Qikink' review.
      - CLI/Test override (auto_send_to_qikink=True): submits straight to Qikink.
    """
    if idempotency_key:
        existing = (
            FulfillmentOrder.objects.filter(
                idempotency_key=idempotency_key,
                order__isnull=False,
            )
            .exclude(status=FulfillmentOrder.Status.FAILED)
            .select_related("order")
            .first()
        )
        if existing:
            return existing

    ctx = prepare_design_order_context(
        design_session=design_session,
        shipping_address=shipping_address,
        address_id=address_id,
        size_id=size_id,
        quantity=quantity,
        gateway=gateway,
        air_shipping=air_shipping,
        user=user,
    )

    if auto_send_to_qikink:
        adapter = QikinkAdapter()
        fulfillment_order = adapter.create_order(
            payload=ctx["payload"],
            order=None,
            design_session=design_session,
            idempotency_key=idempotency_key,
        )
        with transaction.atomic():
            internal_order = _persist_internal_design_order(
                design_session=design_session,
                ctx=ctx,
                status_value=Order.Status.SENT_TO_QIKINK,
                notes=f"Custom Design '{design_session.title}' (Qikink #{fulfillment_order.qikink_order_id})",
                fulfillment_order=fulfillment_order,
                payment_record_kwargs=payment_record_kwargs,
            )
    else:
        adapter_env = "sandbox" if "sandbox" in settings.QIKINK_BASE_URL.lower() else "live"
        with transaction.atomic():
            fulfillment_order = FulfillmentOrder.objects.create(
                order=None,
                design_session=design_session,
                provider="qikink",
                environment=adapter_env,
                qikink_order_number=ctx["payload"]["order_number"],
                sku=ctx["sku"],
                status=FulfillmentOrder.Status.PENDING,
                fulfillment_status="pending_review",
                idempotency_key=idempotency_key or "",
                request_payload=ctx["payload"],
            )
            internal_order = _persist_internal_design_order(
                design_session=design_session,
                ctx=ctx,
                status_value=Order.Status.PENDING_REVIEW,
                notes=f"Custom Design '{design_session.title}' awaiting manual review",
                fulfillment_order=fulfillment_order,
                payment_record_kwargs=payment_record_kwargs,
            )

    if internal_order:
        try:
            send_order_confirmation_email(internal_order)
        except Exception as exc:
            logger.warning("Order %s confirmation email failed: %s", internal_order.order_number, exc)

    return fulfillment_order


def create_design_prepaid_razorpay_order(
    design_session,
    *,
    address_id=None,
    shipping_address=None,
    size_id=None,
    quantity=1,
    air_shipping=False,
    user=None,
    idempotency_key="",
):
    """
    Pre-flight validate custom design checkout details (SKU, S3 assets, address),
    then create a Razorpay order BEFORE creating any platform/Qikink order.
    If the user closes Razorpay before paying, no ghost order is created.
    """
    ctx = prepare_design_order_context(
        design_session=design_session,
        shipping_address=shipping_address,
        address_id=address_id,
        size_id=size_id,
        quantity=quantity,
        gateway="Prepaid",
        air_shipping=air_shipping,
        user=user,
    )
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise BadRequest("Online payment gateway (Razorpay) is not configured.")

    amount_paise = int(ctx["total_value"] * 100)
    receipt = f"cc_{str(design_session.id)[:8]}_{int(time.time())}"[:40]
    client = get_razorpay_client()
    try:
        rzp_order = client.order.create(
            {
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt,
                "notes": {
                    "session_id": str(design_session.id),
                    "user_id": str(ctx["effective_user"].id) if ctx["effective_user"] else "",
                    "sku": ctx["sku"],
                    "quantity": str(ctx["qty"]),
                    "idempotency_key": idempotency_key or "",
                },
            }
        )
    except Exception as exc:
        logger.error("Razorpay order creation failed for session %s: %s", design_session.id, exc)
        raise BadRequest(f"Failed to initiate online payment: {exc}")

    return {
        "razorpay_order_id": rzp_order["id"],
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "amount": amount_paise,
        "currency": "INR",
        "subtotal": f"{ctx['subtotal']:.2f}",
        "shipping_cost": f"{ctx['shipping_cost']:.2f}",
        "total": f"{ctx['total_value']:.2f}",
    }


def verify_and_submit_prepaid_design_order(
    design_session,
    *,
    razorpay_order_id,
    razorpay_payment_id,
    razorpay_signature,
    address_id=None,
    shipping_address=None,
    size_id=None,
    quantity=1,
    air_shipping=False,
    user=None,
    idempotency_key="",
):
    """
    Verify Razorpay signature and amount, then persist the paid Order into `pending_review`
    WITHOUT automatically calling Qikink (manual admin review triggers Qikink later).
    """
    existing_payment = (
        Payment.objects.filter(razorpay_payment_id=razorpay_payment_id, status="paid")
        .select_related("order")
        .first()
    )
    if existing_payment and existing_payment.order:
        existing_fo = existing_payment.order.fulfillment_orders.order_by("-created_at").first()
        if existing_fo:
            return existing_fo

    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise BadRequest("Online payment gateway (Razorpay) is not configured.")

    client = get_razorpay_client()
    try:
        client.utility.verify_payment_signature(
            {
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature,
            }
        )
    except razorpay.errors.SignatureVerificationError as exc:
        logger.warning("Invalid Razorpay signature for order %s: %s", razorpay_order_id, exc)
        raise BadRequest("Online payment verification failed. Invalid signature.")

    ctx = prepare_design_order_context(
        design_session=design_session,
        shipping_address=shipping_address,
        address_id=address_id,
        size_id=size_id,
        quantity=quantity,
        gateway="Prepaid",
        air_shipping=air_shipping,
        user=user,
    )

    try:
        rzp_order = client.order.fetch(razorpay_order_id)
        expected_paise = int(ctx["total_value"] * 100)
        if int(rzp_order.get("amount", 0)) != expected_paise:
            raise BadRequest("Paid amount does not match order total.")
        rzp_notes = rzp_order.get("notes") or {}
        if rzp_notes.get("session_id") and str(rzp_notes["session_id"]) != str(design_session.id):
            raise BadRequest("Razorpay order does not match this design session.")
    except BadRequest:
        raise
    except Exception as exc:
        logger.warning("Could not fetch Razorpay order %s metadata: %s", razorpay_order_id, exc)

    pay_kwargs = {
        "razorpay_order_id": razorpay_order_id,
        "razorpay_payment_id": razorpay_payment_id,
        "razorpay_signature": razorpay_signature,
    }

    return submit_design_session_to_qikink(
        design_session=design_session,
        shipping_address=shipping_address,
        address_id=address_id,
        size_id=size_id,
        quantity=quantity,
        gateway="Prepaid",
        air_shipping=air_shipping,
        user=user,
        idempotency_key=idempotency_key,
        payment_record_kwargs=pay_kwargs,
        auto_send_to_qikink=False,
    )


def mark_order_call_confirmed(order_id):
    """Mark an order as verified by phone call prior to Qikink submission."""
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        if order.status == Order.Status.CANCELLED:
            raise BadRequest("Cannot confirm a cancelled order.")
        if order.status == Order.Status.SENT_TO_QIKINK:
            raise BadRequest("Order has already been sent to Qikink.")
        order.call_confirmed = True
        if not order.call_confirmed_at:
            order.call_confirmed_at = timezone.now()
        if order.status in (Order.Status.PENDING_REVIEW, Order.Status.PENDING):
            order.status = Order.Status.CONFIRMED_BY_CALL
        order.save(update_fields=["call_confirmed", "call_confirmed_at", "status", "updated_at"])
        return order


def _build_qikink_payload_from_order(order):
    """
    Build or refresh a compliant Qikink POST /api/order/create payload from an Order
    and its saved OrderItem design snapshots / existing FulfillmentOrder.
    """
    existing_fo = order.fulfillment_orders.order_by("-created_at").first()
    if existing_fo and existing_fo.request_payload:
        payload = dict(existing_fo.request_payload)
        if existing_fo.status == FulfillmentOrder.Status.FAILED:
            payload["order_number"] = format_qikink_order_number()
        return payload, existing_fo

    items = list(order.items.all())
    custom_item = next((i for i in items if i.design_snapshot), items[0] if items else None)
    if not custom_item or not custom_item.design_snapshot:
        raise BadRequest(f"Order {order.order_number} has no custom design snapshot to send to Qikink.")

    snap = custom_item.design_snapshot
    addr = order.shipping_address or {}
    parts = str(addr.get("full_name", "")).strip().split(None, 1)
    clean_addr = normalize_shipping_address(
        {
            "first_name": parts[0] if parts else (order.user.first_name or "Customer"),
            "last_name": parts[1] if len(parts) > 1 else (order.user.last_name or ""),
            "address1": addr.get("address_line_1", ""),
            "address2": addr.get("address_line_2", ""),
            "phone": order.customer_phone or addr.get("phone", ""),
            "email": order.user.email,
            "city": addr.get("city", ""),
            "zip": addr.get("pincode", ""),
            "province": addr.get("state", ""),
            "country_code": "IN",
        }
    )

    designs = []
    for p in snap.get("placements") or []:
        designs.append(
            {
                "design_code": format_qikink_design_code(p.get("design_code")),
                "width_inches": f"{float(p['width_inches']):.2f}",
                "height_inches": f"{float(p['height_inches']):.2f}",
                "placement_sku": p["placement"],
                "design_link": p["design_link"],
                "mockup_link": p["mockup_link"],
            }
        )

    payment = getattr(order, "payment", None)
    gateway = "COD" if (payment and payment.method == "cod") else snap.get("gateway", "Prepaid")
    print_type_id = str(
        (snap.get("pricing_breakdown") or {}).get("qikink_print_type_id") or DTF_PRINT_TYPE_ID
    )

    payload = {
        "order_number": format_qikink_order_number(),
        "qikink_shipping": "1",
        "gateway": "COD" if gateway == "COD" else "Prepaid",
        "total_order_value": f"{Decimal(str(order.total)):.2f}",
        "line_items": [
            {
                "search_from_my_products": 0,
                "print_type_id": print_type_id,
                "quantity": str(custom_item.quantity),
                "price": f"{Decimal(str(custom_item.price)):.2f}",
                "sku": str(snap.get("sku") or "MRnHs-Bk-M")[:50],
                "designs": designs,
            }
        ],
        "shipping_address": clean_addr,
    }
    validate_qikink_order_payload(payload)
    return payload, existing_fo


def send_order_to_qikink(order_id):
    """
    Manual Admin Dispatch to Qikink with strict duplicate-submission lock:
      1. Acquires row lock via select_for_update(), checks status != 'sent_to_qikink' / 'approved_sending' / 'cancelled'.
      2. Sets status = 'approved_sending' immediately to prevent concurrent clicks.
      3. Calls QikinkAdapter.create_order() outside DB transaction lock.
      4. On success: transitions Order -> 'sent_to_qikink', stores qikink_order_id, qikink_response_json, sent_at.
      5. On failure: transitions Order -> 'qikink_failed', stores qikink_error cleanly so Admin can retry.
    """
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        if order.status == Order.Status.CANCELLED:
            raise BadRequest("Cancelled orders cannot be sent to Qikink.")
        if order.status == Order.Status.SENT_TO_QIKINK or order.qikink_order_id:
            raise BadRequest(
                f"Order {order.order_number} was already sent to Qikink (ID #{order.qikink_order_id})."
            )
        if order.status == Order.Status.APPROVED_SENDING:
            raise BadRequest(f"Order {order.order_number} is already being dispatched to Qikink.")

        already_created = order.fulfillment_orders.filter(
            status=FulfillmentOrder.Status.CREATED
        ).exclude(qikink_order_id="").first()
        if already_created:
            raise BadRequest(
                f"Order {order.order_number} already has Qikink fulfillment #{already_created.qikink_order_id}."
            )

        payload, existing_fo = _build_qikink_payload_from_order(order)
        order.status = Order.Status.APPROVED_SENDING
        order.qikink_error = ""
        order.save(update_fields=["status", "qikink_error", "updated_at"])

    adapter = QikinkAdapter()
    try:
        fulfillment_order = adapter.create_order(
            payload=payload,
            order=order,
            design_session=existing_fo.design_session if existing_fo else None,
            fulfillment_order=existing_fo,
        )
    except Exception as exc:
        with transaction.atomic():
            locked = Order.objects.select_for_update().get(pk=order_id)
            locked.status = Order.Status.QIKINK_FAILED
            locked.qikink_error = str(exc)
            locked.save(update_fields=["status", "qikink_error", "updated_at"])
        raise BadRequest(str(exc))

    with transaction.atomic():
        locked = Order.objects.select_for_update().get(pk=order_id)
        locked.status = Order.Status.SENT_TO_QIKINK
        locked.qikink_order_id = fulfillment_order.qikink_order_id
        locked.qikink_response_json = fulfillment_order.response_payload
        locked.qikink_error = ""
        locked.sent_at = timezone.now()
        if not locked.call_confirmed:
            locked.call_confirmed = True
            locked.call_confirmed_at = locked.call_confirmed_at or locked.sent_at
        locked.save(
            update_fields=[
                "status",
                "qikink_order_id",
                "qikink_response_json",
                "qikink_error",
                "sent_at",
                "call_confirmed",
                "call_confirmed_at",
                "updated_at",
            ]
        )
    return locked, fulfillment_order


def serialize_tracking_info(fo, *, from_cache=True, tracking_mode="live", sync_reason="", sync_error=""):
    """Build consistent customer-safe tracking JSON payload from a FulfillmentOrder record."""
    if not fo:
        return None
    return {
        "fulfillment_reference": fo.qikink_order_id or fo.qikink_order_number,
        "sku": fo.sku,
        "environment": fo.environment,
        "fulfillment_status": fo.fulfillment_status,
        "awb_number": fo.awb_number,
        "courier_name": fo.courier_name,
        "tracking_url": fo.tracking_url,
        "last_synced_at": fo.last_synced_at.isoformat() if fo.last_synced_at else None,
        "from_cache": from_cache,
        "tracking_mode": tracking_mode,
        "sync_reason": sync_reason,
        "sync_error": sync_error,
    }


def sync_order_tracking(order, force_refresh=False):
    """
    15-Minute TTL Smart Order Tracking Sync for an Order:
      1. Terminal states (delivered, cancelled, returned): 0 Qikink API calls.
      2. Within 15-minute TTL from last_synced_at: 0 Qikink API calls (returns cached DB state).
      3. Sandbox environment (sandbox.qikink.com): skips GET /api/order cleanly (tracking_mode="sandbox").
      4. Live environment & stale/unsynced: calls GET /api/order/list?id=<qikink_order_id>,
         updates FulfillmentOrder, Order.status, Shipment, and last_synced_at.
      5. Graceful error fallback: preserves valid cached state without crashing.
    """
    fo = order.fulfillment_orders.order_by("-created_at").first()
    if not fo or not fo.qikink_order_id:
        return None

    adapter = QikinkAdapter()
    mode = "sandbox" if (adapter.is_sandbox or fo.environment == "sandbox") else "live"

    # 1. Terminal check (0 API calls)
    if (
        fo.fulfillment_status in TERMINAL_FULFILLMENT_STATUSES
        or order.status in {Order.Status.DELIVERED, Order.Status.CANCELLED, Order.Status.RETURNED}
    ):
        return serialize_tracking_info(fo, from_cache=True, tracking_mode=mode, sync_reason="terminal")

    # 2. 15-Minute TTL check (0 API calls unless force_refresh explicitly set in live)
    now = timezone.now()
    if (
        not force_refresh
        and fo.last_synced_at is not None
        and (now - fo.last_synced_at) < timedelta(minutes=TRACKING_CACHE_TTL_MINUTES)
    ):
        return serialize_tracking_info(fo, from_cache=True, tracking_mode=mode, sync_reason="ttl_cache")

    # 3. Sandbox notice check (GET /api/order is unavailable on sandbox.qikink.com per PDF p. 21)
    if mode == "sandbox":
        return serialize_tracking_info(
            fo,
            from_cache=True,
            tracking_mode="sandbox",
            sync_reason="sandbox_unavailable",
        )

    # 4. Live sync against api.qikink.com
    try:
        row = adapter.fetch_order_by_id(fo.qikink_order_id)
    except Exception as exc:
        logger.warning("Qikink tracking sync failed for %s: %s", order.order_number, exc)
        return serialize_tracking_info(
            fo,
            from_cache=True,
            tracking_mode="live",
            sync_reason="sync_error",
            sync_error=f"Tracking sync temporarily unavailable ({exc})",
        )

    if not row:
        return serialize_tracking_info(
            fo,
            from_cache=True,
            tracking_mode="live",
            sync_reason="not_found_upstream",
        )

    raw_status = str(row.get("status") or "").strip()
    norm_status, mapped_order_status = map_qikink_status(raw_status)

    shipping_obj = row.get("shipping") if isinstance(row.get("shipping"), dict) else {}
    awb = str(
        shipping_obj.get("awb")
        or shipping_obj.get("awb_number")
        or shipping_obj.get("tracking_number")
        or row.get("awb")
        or row.get("awb_number")
        or fo.awb_number
        or ""
    ).strip()
    courier = str(
        shipping_obj.get("courier_provider_name")
        or shipping_obj.get("courier_name")
        or shipping_obj.get("courier")
        or row.get("shipping_type")
        or fo.courier_name
        or ""
    ).strip()
    tracking_url = str(
        shipping_obj.get("tracking_link")
        or shipping_obj.get("tracking_url")
        or row.get("tracking_link")
        or row.get("tracking_url")
        or fo.tracking_url
        or ""
    ).strip()

    with transaction.atomic():
        fo.raw_qikink_status = raw_status or fo.raw_qikink_status
        fo.fulfillment_status = norm_status
        fo.awb_number = awb[:100]
        fo.courier_name = courier[:100]
        fo.tracking_url = tracking_url[:500]
        fo.last_synced_at = timezone.now()
        fo.last_tracking_payload = row
        fo.save(
            update_fields=[
                "raw_qikink_status",
                "fulfillment_status",
                "awb_number",
                "courier_name",
                "tracking_url",
                "last_synced_at",
                "last_tracking_payload",
                "updated_at",
            ]
        )

        if mapped_order_status and order.status != mapped_order_status:
            if not (
                order.status == Order.Status.SENT_TO_QIKINK
                and mapped_order_status == Order.Status.CONFIRMED
            ):
                order.status = mapped_order_status
                order.save(update_fields=["status", "updated_at"])

        if awb or courier:
            shipment_defaults = {
                "courier": (courier or "Express Courier")[:100],
                "tracking_number": (awb or "Pending")[:100],
            }
            if mapped_order_status in {Order.Status.SHIPPED, Order.Status.OUT_FOR_DELIVERY, Order.Status.DELIVERED}:
                shipment_defaults["shipped_at"] = timezone.now()
            if mapped_order_status == Order.Status.DELIVERED:
                shipment_defaults["delivered_at"] = timezone.now()
            Shipment.objects.update_or_create(order=order, defaults=shipment_defaults)

    return serialize_tracking_info(
        fo,
        from_cache=False,
        tracking_mode="live",
        sync_reason="synced",
    )
