"""
URL routing for Order Fulfillment (Phase 1: Qikink Sandbox order creation).
"""

from django.urls import path

from .views import (
    CreateDesignPrepaidPaymentView,
    SubmitDesignOrderView,
    VerifyDesignPrepaidPaymentView,
)

app_name = "fulfillment"

urlpatterns = [
    path("submit-design-order/", SubmitDesignOrderView.as_view(), name="submit-design-order"),
    path("create-prepaid-payment/", CreateDesignPrepaidPaymentView.as_view(), name="create-prepaid-payment"),
    path("verify-prepaid-payment/", VerifyDesignPrepaidPaymentView.as_view(), name="verify-prepaid-payment"),
]
