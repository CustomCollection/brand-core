"""
Order Django Admin — Business Operations & Manual Qikink Review Portal.

Features:
  - Color-coded review status badges & payment mode badges (PREPAID / COD +₹40)
  - Clickable tel: links for quick verification calls
  - Side-by-side placement design mockup thumbnails + direct 300 DPI PNG download links
  - Financial Sanity Box (Customer Paid vs Actual Qikink Cost vs Net Margin + GST/Shipping/COD)
  - One-click 'Mark Call Confirmed' & guarded 'Send to Qikink' button + bulk action
"""

from decimal import Decimal
import json

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseNotAllowed, HttpResponseRedirect
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from unfold.admin import ModelAdmin, StackedInline, TabularInline

from apps.common.exceptions import BadRequest

from .models import Order, OrderItem, Shipment, ShippingConfig
from .services import send_delivery_email, send_shipping_update_email


class OrderItemInline(TabularInline):
    """Read-only inline for order items."""

    model = OrderItem
    extra = 0
    readonly_fields = (
        "product_name",
        "product_slug",
        "image_preview",
        "price",
        "size",
        "color",
        "quantity",
        "line_total_display",
    )
    fields = (
        "image_preview",
        "product_name",
        "size",
        "color",
        "price",
        "quantity",
        "line_total_display",
    )

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def image_preview(self, obj):
        if obj.product_image_url:
            return format_html(
                '<img src="{}" style="max-height: 54px; border-radius: 6px; border: 1px solid #e5e7eb;" />',
                obj.product_image_url,
            )
        return "—"

    image_preview.short_description = "Preview"

    def line_total_display(self, obj):
        return f"₹{obj.line_total:.2f}"

    line_total_display.short_description = "Total"


class ShipmentInline(StackedInline):
    """Inline for adding/editing shipment details on the order."""

    model = Shipment
    extra = 0
    max_num = 1
    fields = ("courier", "tracking_number", "shipped_at", "delivered_at")


@admin.register(Order)
class OrderAdmin(ModelAdmin):
    """Operational Order Review & Qikink Dispatch dashboard."""

    list_display = (
        "order_number",
        "customer_contact_col",
        "payment_mode_badge",
        "customer_paid_col",
        "qikink_cost_col",
        "net_margin_col",
        "status_badge",
        "created_at",
    )
    list_filter = ("status", "call_confirmed", "created_at", "sent_at")
    search_fields = (
        "order_number",
        "customer_phone",
        "qikink_order_id",
        "user__email",
        "user__first_name",
        "user__last_name",
    )
    ordering = ("-created_at",)
    readonly_fields = (
        "order_number",
        "user",
        "subtotal",
        "shipping_cost",
        "total",
        "actual_qikink_cost",
        "net_margin",
        "call_confirmed_at",
        "qikink_order_id",
        "sent_at",
        "created_at",
        "review_actions_box",
        "design_previews_box",
        "financial_sanity_box",
        "customer_verification_box",
        "qikink_response_pretty",
        "qikink_error",
    )
    inlines = [OrderItemInline, ShipmentInline]
    list_per_page = 25

    fieldsets = (
        (
            "Review Actions & Status",
            {
                "fields": (
                    "review_actions_box",
                    ("order_number", "created_at"),
                    "status",
                ),
            },
        ),
        (
            "Design Previews & 300 DPI Print Files",
            {
                "fields": ("design_previews_box",),
            },
        ),
        (
            "Financial Sanity Box (Zero-Loss Verification)",
            {
                "fields": ("financial_sanity_box",),
            },
        ),
        (
            "Customer Call Verification & Shipping",
            {
                "fields": (
                    "customer_verification_box",
                    ("customer_phone", "call_confirmed", "call_confirmed_at"),
                    "admin_notes",
                    "shipping_address",
                ),
            },
        ),
        (
            "Qikink Fulfillment Dispatch & API Logs",
            {
                "fields": (
                    ("qikink_order_id", "sent_at"),
                    "qikink_error",
                    "qikink_response_pretty",
                    "notes",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("user", "payment")
            .prefetch_related("items", "fulfillment_orders")
        )

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "<int:order_id>/send-to-qikink/",
                self.admin_site.admin_view(self.send_to_qikink_view),
                name="orders_order_send_qikink",
            ),
            path(
                "<int:order_id>/confirm-call/",
                self.admin_site.admin_view(self.confirm_call_view),
                name="orders_order_confirm_call",
            ),
        ]
        return custom + urls

    def _redirect_to_order(self, order_id):
        return HttpResponseRedirect(reverse("admin:orders_order_change", args=[order_id]))

    def confirm_call_view(self, request, order_id):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        order_obj = self.get_object(request, str(order_id))
        if not self.has_change_permission(request, order_obj):
            raise PermissionDenied

        from apps.fulfillment.services import mark_order_call_confirmed

        try:
            order = mark_order_call_confirmed(order_id)
            self.message_user(
                request,
                f"Order {order.order_number} marked as Confirmed by Call.",
                level=messages.SUCCESS,
            )
        except BadRequest as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
        return self._redirect_to_order(order_id)

    def send_to_qikink_view(self, request, order_id):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        order_obj = self.get_object(request, str(order_id))
        if not self.has_change_permission(request, order_obj):
            raise PermissionDenied

        from apps.fulfillment.services import send_order_to_qikink

        try:
            order, fo = send_order_to_qikink(order_id)
            self.message_user(
                request,
                f"Order {order.order_number} sent to Qikink successfully! Qikink Order ID: #{fo.qikink_order_id}",
                level=messages.SUCCESS,
            )
        except BadRequest as exc:
            self.message_user(
                request,
                f"Qikink dispatch failed: {exc}",
                level=messages.ERROR,
            )
        return self._redirect_to_order(order_id)

    def response_change(self, request, obj):
        if "_confirm_call" in request.POST:
            return self.confirm_call_view(request, obj.pk)
        if "_send_to_qikink" in request.POST:
            return self.send_to_qikink_view(request, obj.pk)
        return super().response_change(request, obj)

    # ── List Display Columns ──
    def customer_contact_col(self, obj):
        name = (
            (obj.shipping_address or {}).get("full_name")
            or obj.user.get_full_name()
            or obj.user.email
        )
        phone = obj.customer_phone or (obj.shipping_address or {}).get("phone", "")
        if phone:
            return format_html(
                '<div style="line-height:1.35;">'
                '<div style="font-weight:600;">{}</div>'
                '<a href="tel:{}" style="color:#b8954f;font-size:12px;font-weight:600;text-decoration:none;">&#9742; {}</a>'
                "</div>",
                name,
                phone,
                phone,
            )
        return name

    customer_contact_col.short_description = "Customer & Phone"

    def payment_mode_badge(self, obj):
        pay = getattr(obj, "payment", None)
        is_cod = bool(pay and pay.method == "cod")
        if is_cod:
            cod_fee = Decimal(str((obj.price_breakdown_json or {}).get("cod_fee") or "40.12"))
            return format_html(
                '<span style="background:#fef3c7;color:#92400e;border:1px solid #f59e0b;'
                'padding:2px 8px;border-radius:9999px;font-size:11px;font-weight:700;">COD +₹{}</span>',
                f"{cod_fee:.0f}",
            )
        return format_html(
            '<span style="background:#d1fae5;color:#065f46;border:1px solid #10b981;'
            'padding:2px 8px;border-radius:9999px;font-size:11px;font-weight:700;">PREPAID</span>'
        )

    payment_mode_badge.short_description = "Payment Mode"

    def customer_paid_col(self, obj):
        return format_html("<strong>₹{}</strong>", f"{obj.total:.2f}")

    customer_paid_col.short_description = "Customer Paid"

    def qikink_cost_col(self, obj):
        return f"₹{obj.actual_qikink_cost:.2f}"

    qikink_cost_col.short_description = "Qikink Cost"

    def net_margin_col(self, obj):
        color = "#059669" if obj.net_margin > 0 else "#dc2626"
        return format_html(
            '<span style="color:{};font-weight:700;">₹{}</span>',
            color,
            f"{obj.net_margin:.2f}",
        )

    net_margin_col.short_description = "Net Margin"

    def status_badge(self, obj):
        colors = {
            "pending_review": ("#fef3c7", "#92400e"),
            "confirmed_by_call": ("#dbeafe", "#1e40af"),
            "approved_sending": ("#e0e7ff", "#3730a3"),
            "sent_to_qikink": ("#d1fae5", "#065f46"),
            "qikink_failed": ("#fee2e2", "#991b1b"),
            "pending": ("#fef3c7", "#92400e"),
            "confirmed": ("#dbeafe", "#1e40af"),
            "printing": ("#ede9fe", "#5b21b6"),
            "packed": ("#e0e7ff", "#3730a3"),
            "shipped": ("#cffafe", "#155e75"),
            "out_for_delivery": ("#cffafe", "#155e75"),
            "delivered": ("#d1fae5", "#065f46"),
            "cancelled": ("#f3f4f6", "#4b5563"),
            "returned": ("#ffedd5", "#9a3412"),
        }
        bg, fg = colors.get(obj.status, ("#f3f4f6", "#374151"))
        return format_html(
            '<span style="background:{};color:{};padding:3px 10px;border-radius:9999px;'
            'font-size:11px;font-weight:700;text-transform:uppercase;white-space:nowrap;">{}</span>',
            bg,
            fg,
            obj.get_status_display(),
        )

    status_badge.short_description = "Status"

    # ── Custom Detail Review Panels ──
    def review_actions_box(self, obj):
        if not obj or not obj.pk:
            return "Save order first to review."

        buttons = []
        if not obj.call_confirmed and obj.status not in (
            Order.Status.SENT_TO_QIKINK,
            Order.Status.CANCELLED,
        ):
            buttons.append(
                '<button type="submit" name="_confirm_call" value="1" '
                'style="background:#2563eb;color:#fff;padding:8px 14px;border-radius:8px;'
                'font-size:12px;font-weight:700;border:none;cursor:pointer;">'
                "&#10003; Mark Call Confirmed</button>"
            )

        if obj.status in (
            Order.Status.PENDING_REVIEW,
            Order.Status.CONFIRMED_BY_CALL,
            Order.Status.QIKINK_FAILED,
            Order.Status.PENDING,
            Order.Status.CONFIRMED,
        ) and not obj.qikink_order_id:
            label = "Retry Send to Qikink" if obj.status == Order.Status.QIKINK_FAILED else "Send to Qikink Now"
            buttons.append(
                f'<button type="submit" name="_send_to_qikink" value="1" '
                f'onclick="return confirm(\'Dispatch order {obj.order_number} to Qikink API now?\');" '
                'style="background:#059669;color:#fff;padding:8px 16px;border-radius:8px;'
                'font-size:12px;font-weight:700;border:none;cursor:pointer;">'
                f"&#9992; {label}</button>"
            )
        elif obj.status == Order.Status.SENT_TO_QIKINK or obj.qikink_order_id:
            buttons.append(
                format_html(
                    '<span style="background:#d1fae5;color:#065f46;padding:8px 14px;border-radius:8px;'
                    'font-size:12px;font-weight:700;display:inline-block;">'
                    "Dispatched to Qikink (#{})</span>",
                    obj.qikink_order_id or "Synced",
                )
            )
        elif obj.status == Order.Status.APPROVED_SENDING:
            buttons.append(
                '<span style="background:#e0e7ff;color:#3730a3;padding:8px 14px;border-radius:8px;'
                'font-size:12px;font-weight:700;">Submission in progress (locked)...</span>'
            )

        err_banner = ""
        if obj.qikink_error:
            err_banner = format_html(
                '<div style="margin-top:10px;padding:10px 12px;border-radius:8px;'
                'background:#fee2e2;color:#991b1b;font-size:12px;border:1px solid #fecaca;">'
                "<strong>Last Qikink Error:</strong> {}</div>",
                obj.qikink_error,
            )

        return format_html(
            '<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;">{}</div>{}',
            mark_safe(" ".join(buttons)),
            mark_safe(err_banner),
        )

    review_actions_box.short_description = "One-Click Review Actions"

    def design_previews_box(self, obj):
        if not obj or not obj.pk:
            return "—"

        cards = []
        for item in obj.items.all():
            snap = item.design_snapshot or {}
            placements = snap.get("placements") or []
            if not placements and item.product_image_url:
                cards.append(
                    format_html(
                        '<div style="border:1px solid #e5e7eb;border-radius:10px;padding:12px;'
                        'width:240px;background:#fff;">'
                        '<img src="{}" style="width:100%;height:180px;object-fit:contain;border-radius:6px;background:#f9fafb;" />'
                        '<div style="margin-top:8px;font-weight:700;font-size:12px;">{} ({} / {})</div>'
                        '<div style="font-size:11px;color:#6b7280;">Qty: {}</div>'
                        "</div>",
                        item.product_image_url,
                        item.product_name,
                        item.size,
                        item.color,
                        item.quantity,
                    )
                )
                continue

            for p in placements:
                cards.append(
                    format_html(
                        '<div style="border:1px solid #e5e7eb;border-radius:10px;padding:12px;'
                        'width:260px;background:#fff;">'
                        '<div style="font-size:11px;font-weight:700;text-transform:uppercase;'
                        'color:#b8954f;margin-bottom:6px;">{} ({}) • {} / {} × {}</div>'
                        '<a href="{}" target="_blank" rel="noopener">'
                        '<img src="{}" style="width:100%;height:190px;object-fit:contain;'
                        'border-radius:6px;background:#faf8f5;border:1px solid #f3f4f6;" /></a>'
                        '<div style="margin-top:8px;font-size:12px;font-weight:600;color:#111827;">'
                        'Print Size: {}" × {}" @ {} DPI</div>'
                        '<div style="font-size:11px;color:#6b7280;margin-bottom:8px;">'
                        "SKU: {} | Code: {}</div>"
                        '<div style="display:flex;gap:8px;">'
                        '<a href="{}" target="_blank" rel="noopener" '
                        'style="flex:1;text-align:center;background:#111827;color:#fff;padding:6px 8px;'
                        'border-radius:6px;font-size:11px;font-weight:600;text-decoration:none;">'
                        "Open 300 DPI PNG</a>"
                        '<a href="{}" target="_blank" rel="noopener" '
                        'style="text-align:center;border:1px solid #d1d5db;color:#374151;padding:6px 8px;'
                        'border-radius:6px;font-size:11px;font-weight:600;text-decoration:none;">'
                        "Mockup</a></div></div>",
                        p.get("placement_label") or p.get("placement", "").upper(),
                        p.get("placement", ""),
                        item.size,
                        item.color,
                        item.quantity,
                        p.get("mockup_link", "#"),
                        p.get("mockup_link", ""),
                        p.get("width_inches", 0),
                        p.get("height_inches", 0),
                        p.get("dpi", 300),
                        snap.get("sku", "N/A"),
                        p.get("design_code", ""),
                        p.get("design_link", "#"),
                        p.get("mockup_link", "#"),
                    )
                )

        if not cards:
            return "No placement previews attached."
        return format_html(
            '<div style="display:flex;flex-wrap:wrap;gap:14px;">{}</div>',
            format_html_join("", "{}", ((c,) for c in cards)),
        )

    design_previews_box.short_description = "Design Mockups & Raw Print PNGs"

    def financial_sanity_box(self, obj):
        if not obj or not obj.pk:
            return "—"

        b = obj.price_breakdown_json or {}
        placements = b.get("placements_breakdown") or []
        placement_rows = "".join(
            f"<tr><td style='padding:4px 8px;'>{p.get('zone')} ({p.get('width_in')}\" × {p.get('height_in')}\")</td>"
            f"<td style='padding:4px 8px;text-align:right;'>₹{p.get('cost')}</td></tr>"
            for p in placements
        )

        margin_color = "#059669" if obj.net_margin > 0 else "#dc2626"
        return format_html(
            '<div style="border:1px solid #e5e7eb;border-radius:10px;padding:14px;background:#faf8f5;max-width:640px;">'
            '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:12px;">'
            '<div style="background:#fff;padding:10px;border-radius:8px;border:1px solid #e5e7eb;">'
            '<div style="font-size:10px;text-transform:uppercase;color:#6b7280;font-weight:700;">Customer Paid</div>'
            '<div style="font-size:18px;font-weight:800;color:#111827;">₹{}</div></div>'
            '<div style="background:#fff;padding:10px;border-radius:8px;border:1px solid #e5e7eb;">'
            '<div style="font-size:10px;text-transform:uppercase;color:#6b7280;font-weight:700;">Actual Qikink Cost</div>'
            '<div style="font-size:18px;font-weight:800;color:#b45309;">₹{}</div></div>'
            '<div style="background:#fff;padding:10px;border-radius:8px;border:1px solid #e5e7eb;">'
            '<div style="font-size:10px;text-transform:uppercase;color:#059669;font-weight:700;">Net Margin</div>'
            '<div style="font-size:18px;font-weight:800;color:{};">₹{}</div></div>'
            "</div>"
            '<table style="width:100%;font-size:12px;border-collapse:collapse;">'
            "<tr><td style='padding:4px 8px;'>Qikink Blank Base ({})</td><td style='padding:4px 8px;text-align:right;'>₹{} × {}</td></tr>"
            "{}"
            "<tr><td style='padding:4px 8px;'>GST ({}%)</td><td style='padding:4px 8px;text-align:right;'>₹{}</td></tr>"
            "<tr><td style='padding:4px 8px;'>Shipping ({})</td><td style='padding:4px 8px;text-align:right;'>₹{}</td></tr>"
            "<tr><td style='padding:4px 8px;'>COD Extra Fee</td><td style='padding:4px 8px;text-align:right;'>₹{}</td></tr>"
            "<tr><td style='padding:4px 8px;'>Safety Buffer Retained</td><td style='padding:4px 8px;text-align:right;color:#059669;'>₹{}</td></tr>"
            "<tr><td style='padding:4px 8px;'>Brand Profit Retained</td><td style='padding:4px 8px;text-align:right;color:#059669;font-weight:700;'>₹{}</td></tr>"
            "</table></div>",
            f"{obj.total:.2f}",
            f"{obj.actual_qikink_cost:.2f}",
            margin_color,
            f"{obj.net_margin:.2f}",
            b.get("qikink_style_code") or b.get("print_method_name") or "Blank",
            b.get("qikink_base_price", "0.00"),
            b.get("quantity", 1),
            mark_safe(placement_rows),
            b.get("gst_percent", "5.00"),
            b.get("gst_amount", "0.00"),
            b.get("shipping_method", "Standard"),
            b.get("shipping_cost", f"{obj.shipping_cost:.2f}"),
            b.get("cod_fee", "0.00"),
            b.get("safety_buffer", "0.00"),
            b.get("profit", "0.00"),
        )

    financial_sanity_box.short_description = "Cost Floor & Margin Breakdown"

    def customer_verification_box(self, obj):
        if not obj or not obj.pk:
            return "—"
        addr = obj.shipping_address or {}
        phone = obj.customer_phone or addr.get("phone", "")
        full_name = addr.get("full_name") or obj.user.get_full_name() or obj.user.email
        address_str = ", ".join(
            part
            for part in (
                addr.get("address_line_1"),
                addr.get("address_line_2"),
                addr.get("city"),
                addr.get("state"),
                addr.get("pincode"),
            )
            if part
        )
        return format_html(
            '<div style="font-size:12px;line-height:1.6;">'
            "<div><strong>Name:</strong> {} ({})</div>"
            '<div><strong>Phone:</strong> <a href="tel:{}" style="color:#2563eb;font-weight:700;text-decoration:underline;">{}</a></div>'
            "<div><strong>Address:</strong> {}</div>"
            "</div>",
            full_name,
            obj.user.email,
            phone,
            phone or "Not provided",
            address_str or "—",
        )

    customer_verification_box.short_description = "Customer Contact & Delivery"

    def qikink_response_pretty(self, obj):
        if not obj.qikink_response_json:
            return "—"
        return format_html(
            '<pre style="font-size:11px;background:#f9fafb;padding:10px;border-radius:6px;overflow-x:auto;">{}</pre>',
            json.dumps(obj.qikink_response_json, indent=2),
        )

    qikink_response_pretty.short_description = "Qikink API Response JSON"

    def save_model(self, request, obj, form, change):
        if change:
            old_obj = Order.objects.get(pk=obj.pk)
            if old_obj.status != obj.status:
                if obj.status == "shipped":
                    send_shipping_update_email(obj)
                elif obj.status == "delivered":
                    send_delivery_email(obj)
        super().save_model(request, obj, form, change)

    # Bulk actions
    actions = ["mark_call_confirmed", "send_selected_to_qikink", "mark_printing", "mark_packed"]

    @admin.action(description="Mark selected orders as Call Confirmed")
    def mark_call_confirmed(self, request, queryset):
        if not self.has_change_permission(request):
            raise PermissionDenied
        from apps.fulfillment.services import mark_order_call_confirmed

        count = 0
        for order in queryset:
            try:
                mark_order_call_confirmed(order.pk)
                count += 1
            except BadRequest:
                continue
        self.message_user(request, f"{count} order(s) marked as Confirmed by Call.", level=messages.SUCCESS)

    @admin.action(description="Send selected orders to Qikink")
    def send_selected_to_qikink(self, request, queryset):
        if not self.has_change_permission(request):
            raise PermissionDenied
        from apps.fulfillment.services import send_order_to_qikink

        sent_count = 0
        errors = []
        for order in queryset:
            try:
                send_order_to_qikink(order.pk)
                sent_count += 1
            except BadRequest as exc:
                errors.append(f"{order.order_number}: {exc}")

        if sent_count:
            self.message_user(request, f"{sent_count} order(s) sent to Qikink successfully.", level=messages.SUCCESS)
        if errors:
            self.message_user(request, "Some orders failed: " + " | ".join(errors[:5]), level=messages.ERROR)

    @admin.action(description="Mark as Printing")
    def mark_printing(self, request, queryset):
        updated = queryset.filter(status__in=["confirmed", "sent_to_qikink"]).update(status="printing")
        self.message_user(request, f"{updated} order(s) moved to printing.")

    @admin.action(description="Mark as Packed")
    def mark_packed(self, request, queryset):
        updated = queryset.filter(status="printing").update(status="packed")
        self.message_user(request, f"{updated} order(s) packed.")


@admin.register(ShippingConfig)
class ShippingConfigAdmin(ModelAdmin):
    """Storefront ready-made cart shipping configuration — singleton model."""

    list_display = ("flat_shipping_charge", "free_shipping_threshold")

    def has_add_permission(self, request):
        return not ShippingConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
