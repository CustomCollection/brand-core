"""
Dashboard KPI callbacks and sidebar badges for Django Unfold Admin Portal.
"""

from decimal import Decimal
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from .models import Order


def pending_review_badge(request):
    """Show count of orders awaiting manual call/design review in sidebar."""
    try:
        count = Order.objects.filter(status=Order.Status.PENDING_REVIEW).count()
        return str(count) if count > 0 else None
    except Exception:
        return None


def dashboard_callback(request, context):
    """Compute live business KPIs & pending review queue for Admin Home."""
    today = timezone.localdate()

    non_cancelled = Order.objects.exclude(status__in=[Order.Status.CANCELLED, Order.Status.RETURNED])
    pending_review_count = Order.objects.filter(status=Order.Status.PENDING_REVIEW).count()
    confirmed_by_call_count = Order.objects.filter(status=Order.Status.CONFIRMED_BY_CALL).count()
    failed_qikink_count = Order.objects.filter(status=Order.Status.QIKINK_FAILED).count()
    sent_today_count = Order.objects.filter(sent_at__date=today).count()

    agg = non_cancelled.aggregate(
        revenue=Sum("total"),
        margin=Sum("net_margin"),
        qikink_cost=Sum("actual_qikink_cost"),
    )
    total_revenue = agg["revenue"] or Decimal("0.00")
    estimated_net_profit = agg["margin"] or Decimal("0.00")
    total_qikink_cost = agg["qikink_cost"] or Decimal("0.00")

    cod_count = non_cancelled.filter(payment__method="cod").count()
    prepaid_count = non_cancelled.filter(payment__method="razorpay").count()
    pay_total = cod_count + prepaid_count
    cod_pct = round((cod_count / pay_total) * 100) if pay_total else 0
    prepaid_pct = (100 - cod_pct) if pay_total else 0

    review_queue = (
        Order.objects.filter(
            status__in=[
                Order.Status.PENDING_REVIEW,
                Order.Status.CONFIRMED_BY_CALL,
                Order.Status.QIKINK_FAILED,
            ]
        )
        .select_related("user", "payment")
        .order_by("-created_at")[:8]
    )

    queue_rows = []
    for o in review_queue:
        pay = getattr(o, "payment", None)
        is_cod = bool(pay and pay.method == "cod")
        queue_rows.append(
            {
                "id": o.id,
                "order_number": o.order_number,
                "customer_name": (
                    (o.shipping_address or {}).get("full_name")
                    or o.user.get_full_name()
                    or o.user.email
                ),
                "phone": o.customer_phone or (o.shipping_address or {}).get("phone", ""),
                "is_cod": is_cod,
                "status": o.status,
                "status_label": o.get_status_display(),
                "total": f"{o.total:.2f}",
                "qikink_cost": f"{o.actual_qikink_cost:.2f}",
                "net_margin": f"{o.net_margin:.2f}",
                "created_at": o.created_at,
                "admin_url": reverse("admin:orders_order_change", args=[o.pk]),
            }
        )

    orders_changelist = reverse("admin:orders_order_changelist")
    context.update(
        {
            "kpi": {
                "pending_review_count": pending_review_count,
                "confirmed_by_call_count": confirmed_by_call_count,
                "failed_qikink_count": failed_qikink_count,
                "sent_today_count": sent_today_count,
                "total_revenue": f"{total_revenue:,.2f}",
                "estimated_net_profit": f"{estimated_net_profit:,.2f}",
                "total_qikink_cost": f"{total_qikink_cost:,.2f}",
                "cod_count": cod_count,
                "prepaid_count": prepaid_count,
                "cod_pct": cod_pct,
                "prepaid_pct": prepaid_pct,
                "pay_total": pay_total,
            },
            "review_queue": queue_rows,
            "links": {
                "pending_review": f"{orders_changelist}?status__exact=pending_review",
                "confirmed_call": f"{orders_changelist}?status__exact=confirmed_by_call",
                "qikink_failed": f"{orders_changelist}?status__exact=qikink_failed",
                "sent_to_qikink": f"{orders_changelist}?status__exact=sent_to_qikink",
                "all_orders": orders_changelist,
                "categories": reverse("admin:catalog_category_changelist"),
                "print_methods": reverse("admin:catalog_printingmethod_changelist"),
                "pricing_config": reverse("admin:pricing_sitepricingconfig_changelist"),
            },
        }
    )
    return context
