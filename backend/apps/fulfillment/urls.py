"""
URL routing for Order Fulfillment (Phase 1: Qikink Sandbox order creation).
"""

from django.urls import path

from .views import SubmitDesignOrderView

app_name = "fulfillment"

urlpatterns = [
    path("submit-design-order/", SubmitDesignOrderView.as_view(), name="submit-design-order"),
]
