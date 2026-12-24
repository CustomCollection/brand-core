"""
Shared Qikink Pricing Engine (Zero-Loss Floor + Transparent Customer Breakdown).

Used by BOTH:
  1. Stateless live pricing endpoint (POST /api/pricing/calculate/)
  2. Backend order creation & verification (never trusting client totals)
"""

from decimal import Decimal, ROUND_HALF_UP

from apps.catalog.models import Category, PrintingMethod
from apps.common.exceptions import BadRequest

from .models import SitePricingConfig

POCKET_SLEEVE_ZONES = {
    "pocket",
    "lp",
    "rp",
    "left_pocket",
    "right_pocket",
    "left_chest",
    "right_chest",
    "ls",
    "rs",
    "left_sleeve",
    "right_sleeve",
}

ZONE_ALIASES = {
    "fr": "front",
    "front": "front",
    "bk": "back",
    "back": "back",
    "lp": "left_pocket",
    "left_pocket": "left_pocket",
    "left_chest": "left_chest",
    "rp": "right_pocket",
    "right_pocket": "right_pocket",
    "right_chest": "right_chest",
    "pocket": "pocket",
    "ls": "left_sleeve",
    "left_sleeve": "left_sleeve",
    "rs": "right_sleeve",
    "right_sleeve": "right_sleeve",
}

TWO_DP = Decimal("0.01")


def _q2(val) -> Decimal:
    return Decimal(str(val)).quantize(TWO_DP, rounding=ROUND_HALF_UP)


def resolve_print_method(print_method=None) -> PrintingMethod:
    """Resolve explicit PrintingMethod / ID or fall back to active default (DTF)."""
    if isinstance(print_method, PrintingMethod):
        return print_method
    if print_method is not None:
        try:
            return PrintingMethod.objects.get(pk=print_method, is_active=True)
        except PrintingMethod.DoesNotExist:
            raise BadRequest("Selected print method is invalid or inactive.")

    pm = (
        PrintingMethod.objects.filter(is_active=True, is_default=True).first()
        or PrintingMethod.objects.filter(is_active=True, code="dtf").first()
        or PrintingMethod.objects.filter(is_active=True).order_by("sort_order", "id").first()
    )
    if not pm:
        raise BadRequest("No active printing method is configured.")
    return pm


def resolve_category(category) -> Category:
    """Resolve Category instance or ID."""
    if isinstance(category, Category):
        return category
    try:
        return Category.objects.get(pk=category, is_active=True)
    except Category.DoesNotExist:
        raise BadRequest("Selected garment category was not found or is inactive.")


def calculate_qikink_pricing(
    *,
    category,
    placements=None,
    print_method=None,
    is_cod: bool = False,
    air_shipping: bool = False,
    quantity: int = 1,
    pricing_config: SitePricingConfig | None = None,
) -> dict:
    """
    Compute exact Qikink cost floor and customer price breakdown.

    Formula:
      - Pocket/Sleeve zone -> print_method.pocket_sleeve_fee
      - Front/Back zone    -> max(print_method.min_charge, width_in * height_in * rate_per_sq_in)
      - qikink_subtotal    = (category.qikink_base_price + print_total) * quantity
      - gst_amount         = round(qikink_subtotal * (category.gst_percent / 100), 2)
      - shipping_cost      = air_shipping_fee if air_shipping else surface_shipping_fee
      - cod_fee            = cod_extra_fee if is_cod else 0.00
      - actual_qikink_cost = qikink_subtotal + gst_amount + shipping_cost + cod_fee
      - customer_total     = actual_qikink_cost + (category.safety_buffer + category.profit) * quantity
    """
    cat = resolve_category(category)
    pm = resolve_print_method(print_method)
    cfg = pricing_config or SitePricingConfig.get_config()

    qty = int(quantity or 1)
    if qty < 1 or qty > 100:
        raise BadRequest("quantity must be between 1 and 100.")

    rate_per_sq_in = _q2(pm.rate_per_sq_in)
    min_charge = _q2(pm.min_charge)
    pocket_sleeve_fee = _q2(pm.pocket_sleeve_fee)

    placements_breakdown = []
    print_total_per_unit = Decimal("0.00")

    for entry in placements or []:
        raw_zone = str(entry.get("zone") or entry.get("placement") or "front").strip().lower()
        norm_zone = ZONE_ALIASES.get(raw_zone, raw_zone)
        w_in = Decimal(str(entry.get("width_in") or entry.get("width_inches") or 0))
        h_in = Decimal(str(entry.get("height_in") or entry.get("height_inches") or 0))

        if w_in < 0 or h_in < 0:
            raise BadRequest("Placement width_in and height_in must be non-negative.")

        area_sq_in = (w_in * h_in).quantize(TWO_DP, rounding=ROUND_HALF_UP)

        if raw_zone in POCKET_SLEEVE_ZONES or norm_zone in POCKET_SLEEVE_ZONES:
            cost = pocket_sleeve_fee
            pricing_rule = "pocket_sleeve_flat"
        else:
            area_cost = _q2(area_sq_in * rate_per_sq_in)
            cost = max(min_charge, area_cost)
            pricing_rule = "area_rate" if area_cost >= min_charge else "min_charge"

        print_total_per_unit += cost
        placements_breakdown.append(
            {
                "zone": norm_zone,
                "raw_zone": raw_zone,
                "width_in": float(_q2(w_in)),
                "height_in": float(_q2(h_in)),
                "area_sq_in": float(area_sq_in),
                "pricing_rule": pricing_rule,
                "cost": f"{cost:.2f}",
            }
        )

    print_total_per_unit = _q2(print_total_per_unit)
    qikink_base_price = _q2(cat.qikink_base_price)
    safety_buffer = _q2(cat.safety_buffer)
    profit = _q2(cat.profit)
    gst_percent = _q2(cat.gst_percent)

    base_display_price = _q2(qikink_base_price + safety_buffer + profit)
    qikink_subtotal = _q2((qikink_base_price + print_total_per_unit) * qty)
    gst_amount = _q2(qikink_subtotal * (gst_percent / Decimal("100")))
    shipping_cost = _q2(cfg.air_shipping_fee if air_shipping else cfg.surface_shipping_fee)
    cod_fee = _q2(cfg.cod_extra_fee if is_cod else Decimal("0.00"))

    actual_qikink_cost = _q2(qikink_subtotal + gst_amount + shipping_cost + cod_fee)
    total_buffer = _q2(safety_buffer * qty)
    total_profit = _q2(profit * qty)
    customer_total = _q2(actual_qikink_cost + total_buffer + total_profit)
    net_margin = _q2(customer_total - actual_qikink_cost)

    customer_subtotal = _q2((base_display_price + print_total_per_unit) * qty)

    return {
        # Customer-facing summary (safe for public API)
        "public": {
            "category_id": cat.id,
            "category_name": cat.name,
            "print_method_id": pm.id,
            "print_method_code": pm.code,
            "print_method_name": pm.name,
            "quantity": qty,
            "base_display_price": f"{base_display_price:.2f}",
            "print_total": f"{print_total_per_unit:.2f}",
            "placements_breakdown": placements_breakdown,
            "subtotal": f"{customer_subtotal:.2f}",
            "gst_percent": f"{gst_percent:.2f}",
            "gst_amount": f"{gst_amount:.2f}",
            "shipping_cost": f"{shipping_cost:.2f}",
            "cod_fee": f"{cod_fee:.2f}",
            "air_shipping": bool(air_shipping),
            "is_cod": bool(is_cod),
            "total_price": f"{customer_total:.2f}",
        },
        # Full internal financial snapshot (never exposed on public pricing endpoint)
        "internal": {
            "category_id": cat.id,
            "category_name": cat.name,
            "qikink_style_code": cat.qikink_style_code,
            "print_method_id": pm.id,
            "print_method_code": pm.code,
            "print_method_name": pm.name,
            "qikink_print_type_id": pm.qikink_print_type_id,
            "quantity": qty,
            "qikink_base_price": f"{qikink_base_price:.2f}",
            "print_total_per_unit": f"{print_total_per_unit:.2f}",
            "qikink_subtotal": f"{qikink_subtotal:.2f}",
            "gst_percent": f"{gst_percent:.2f}",
            "gst_amount": f"{gst_amount:.2f}",
            "shipping_method": "Air" if air_shipping else "Surface",
            "shipping_cost": f"{shipping_cost:.2f}",
            "cod_fee": f"{cod_fee:.2f}",
            "actual_qikink_cost": f"{actual_qikink_cost:.2f}",
            "safety_buffer": f"{total_buffer:.2f}",
            "profit": f"{total_profit:.2f}",
            "net_margin": f"{net_margin:.2f}",
            "base_display_price": f"{base_display_price:.2f}",
            "customer_subtotal": f"{customer_subtotal:.2f}",
            "customer_total": f"{customer_total:.2f}",
            "is_cod": bool(is_cod),
            "air_shipping": bool(air_shipping),
            "placements_breakdown": placements_breakdown,
        },
        "decimals": {
            "base_display_price": base_display_price,
            "print_total_per_unit": print_total_per_unit,
            "customer_subtotal": customer_subtotal,
            "gst_amount": gst_amount,
            "shipping_cost": shipping_cost,
            "cod_fee": cod_fee,
            "actual_qikink_cost": actual_qikink_cost,
            "net_margin": net_margin,
            "customer_total": customer_total,
        },
    }
