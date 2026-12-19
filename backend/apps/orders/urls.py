"""Order URL configuration."""

from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("checkout/", views.CheckoutView.as_view(), name="checkout"),
    path("", views.OrderListView.as_view(), name="order-list"),
    path("<str:order_number>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("<str:order_number>/track/", views.OrderTrackingView.as_view(), name="order-track"),
    path("<str:order_number>/cancel/", views.CancelOrderView.as_view(), name="order-cancel"),
]
