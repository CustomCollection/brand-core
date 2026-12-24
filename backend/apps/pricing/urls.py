from django.urls import path

from .views import PricingCalculateView

app_name = "pricing"

urlpatterns = [
    path("calculate/", PricingCalculateView.as_view(), name="calculate"),
]
