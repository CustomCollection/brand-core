"""
URL routing for AI Design Workspace.
"""

from django.urls import path

from .views import (
    ArtworkDeleteView,
    ConversationDetailView,
    ConversationListCreateView,
    SendMessageStreamView,
    SendMessageView,
    TokenBalanceView,
    TokenCreateOrderView,
    TokenPackagesView,
    TokenVerifyPaymentView,
)

app_name = "ai_studio"

urlpatterns = [
    path("chats/", ConversationListCreateView.as_view(), name="chat-list-create"),
    path("chats/<uuid:id>/", ConversationDetailView.as_view(), name="chat-detail"),
    path("chats/<uuid:id>/send/", SendMessageView.as_view(), name="chat-send-message"),
    path("chats/<uuid:id>/send-stream/", SendMessageStreamView.as_view(), name="chat-send-message-stream"),
    path("artworks/<uuid:id>/", ArtworkDeleteView.as_view(), name="artwork-delete"),
    path("tokens/balance/", TokenBalanceView.as_view(), name="token-balance"),
    path("tokens/packages/", TokenPackagesView.as_view(), name="token-packages"),
    path("tokens/create-order/", TokenCreateOrderView.as_view(), name="token-create-order"),
    path("tokens/verify-payment/", TokenVerifyPaymentView.as_view(), name="token-verify-payment"),
]
