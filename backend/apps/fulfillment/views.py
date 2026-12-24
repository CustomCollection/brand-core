"""
Views for Auth-Gated Unified Custom Design Order Creation & Fulfillment.
"""

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.designer.models import DesignSession

from .serializers import (
    CreateDesignPrepaidPaymentSerializer,
    SubmitDesignOrderSerializer,
    VerifyDesignPrepaidPaymentSerializer,
)
from .services import (
    create_design_prepaid_razorpay_order,
    submit_design_session_to_qikink,
    verify_and_submit_prepaid_design_order,
)


def _get_owned_design_session(session_id, user):
    try:
        session = (
            DesignSession.objects.select_related("category", "selected_color", "selected_size")
            .prefetch_related("placements")
            .get(id=session_id)
        )
    except DesignSession.DoesNotExist:
        return None, Response({"error": "Design session not found."}, status=status.HTTP_404_NOT_FOUND)

    if not session.user_id or session.user_id != user.id:
        return None, Response(
            {"error": "You do not have permission to order this design."},
            status=status.HTTP_403_FORBIDDEN,
        )
    return session, None


class SubmitDesignOrderView(APIView):
    """
    Create a unified platform Order + OrderItem (snapshot) + Qikink order
    from an exported DesignSession owned by the authenticated user.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = SubmitDesignOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        session, err_resp = _get_owned_design_session(data["session_id"], request.user)
        if err_resp:
            return err_resp

        fulfillment_order = submit_design_session_to_qikink(
            design_session=session,
            address_id=data.get("address_id"),
            shipping_address=data.get("shipping_address"),
            size_id=data.get("size_id"),
            quantity=data["quantity"],
            gateway=data["gateway"],
            air_shipping=data.get("air_shipping", False),
            user=request.user,
            idempotency_key=data.get("idempotency_key", ""),
            auto_send_to_qikink=False,
        )

        order = fulfillment_order.order
        return Response(
            {
                "message": "Order placed and queued for manual review.",
                "order_id": order.id if order else None,
                "order_number": order.order_number if order else fulfillment_order.qikink_order_number,
                "qikink_order_id": fulfillment_order.qikink_order_id,
                "qikink_order_number": fulfillment_order.qikink_order_number,
                "sku": fulfillment_order.sku,
                "environment": fulfillment_order.environment,
                "status": order.status if order else "pending_review",
                "total": str(order.total) if order else "0.00",
            },
            status=status.HTTP_201_CREATED,
        )


class CreateDesignPrepaidPaymentView(APIView):
    """
    Validate custom design + address + S3 links and create a Razorpay order for Prepaid checkout.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = CreateDesignPrepaidPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        session, err_resp = _get_owned_design_session(data["session_id"], request.user)
        if err_resp:
            return err_resp

        rzp_payload = create_design_prepaid_razorpay_order(
            design_session=session,
            address_id=data.get("address_id"),
            shipping_address=data.get("shipping_address"),
            size_id=data.get("size_id"),
            quantity=data["quantity"],
            air_shipping=data.get("air_shipping", False),
            user=request.user,
            idempotency_key=data.get("idempotency_key", ""),
        )
        return Response(rzp_payload, status=status.HTTP_200_OK)


class VerifyDesignPrepaidPaymentView(APIView):
    """
    Verify Razorpay online payment signature and atomically submit paid order to Qikink.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = VerifyDesignPrepaidPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        session, err_resp = _get_owned_design_session(data["session_id"], request.user)
        if err_resp:
            return err_resp

        fulfillment_order = verify_and_submit_prepaid_design_order(
            design_session=session,
            razorpay_order_id=data["razorpay_order_id"],
            razorpay_payment_id=data["razorpay_payment_id"],
            razorpay_signature=data["razorpay_signature"],
            address_id=data.get("address_id"),
            shipping_address=data.get("shipping_address"),
            size_id=data.get("size_id"),
            quantity=data["quantity"],
            air_shipping=data.get("air_shipping", False),
            user=request.user,
            idempotency_key=data.get("idempotency_key", ""),
        )

        order = fulfillment_order.order
        return Response(
            {
                "message": "Online payment verified and order queued for review.",
                "order_id": order.id if order else None,
                "order_number": order.order_number if order else fulfillment_order.qikink_order_number,
                "qikink_order_id": fulfillment_order.qikink_order_id,
                "qikink_order_number": fulfillment_order.qikink_order_number,
                "sku": fulfillment_order.sku,
                "environment": fulfillment_order.environment,
                "status": order.status if order else "pending_review",
                "total": str(order.total) if order else "0.00",
            },
            status=status.HTTP_201_CREATED,
        )
