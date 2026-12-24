"""
Views and API endpoints for AI Design Workspace.
"""

import json
import logging
import time
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.serializers.json import DjangoJSONEncoder
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, MultiPartParser, JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.generics import RetrieveDestroyAPIView, ListAPIView
import razorpay

from apps.payments.services import get_razorpay_client

from .models import AIConversation, AIMessage, GeneratedArtwork, TokenPackage
from .serializers import (
    AIConversationDetailSerializer,
    AIConversationListSerializer,
    AIMessageSerializer,
    GeneratedArtworkSerializer,
    SendMessageSerializer,
    TokenPackageSerializer,
    UserTokenAccountSerializer,
)
from .services import (
    get_or_create_token_account,
    iter_user_generation_events,
    process_user_generation_request,
)

logger = logging.getLogger(__name__)


def _get_user_or_session(request):
    """Helper to extract user and session key."""
    user = request.user if request.user.is_authenticated else None
    if not request.session.session_key:
        request.session.create()
    session_key = request.session.session_key or ""
    return user, session_key


def _has_conversation_access(conversation, user, session_key):
    if conversation.user_id:
        return bool(user and user.id == conversation.user_id)
    return not conversation.session_key or conversation.session_key == session_key


class ConversationListCreateView(APIView):
    """
    List user's AI conversations or create a new design chat thread.
    """

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        user, session_key = _get_user_or_session(request)
        if user:
            qs = AIConversation.objects.filter(user=user)
        else:
            qs = AIConversation.objects.filter(session_key=session_key)

        qs = qs.prefetch_related("messages", "artworks").order_by("-updated_at")
        serializer = AIConversationListSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        user, session_key = _get_user_or_session(request)
        title = request.data.get("title", "New Design Chat")
        conversation = AIConversation.objects.create(
            user=user,
            session_key=session_key,
            title=title,
        )
        serializer = AIConversationDetailSerializer(conversation)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ConversationDetailView(RetrieveDestroyAPIView):
    """
    Retrieve conversation thread with full message history and generated artworks, or delete it.
    """

    permission_classes = [permissions.AllowAny]
    serializer_class = AIConversationDetailSerializer
    lookup_field = "id"

    def get_queryset(self):
        user, session_key = _get_user_or_session(self.request)
        if user:
            return AIConversation.objects.filter(user=user).prefetch_related("messages", "artworks")
        return AIConversation.objects.filter(
            user__isnull=True, session_key=session_key
        ).prefetch_related("messages", "artworks")


class SendMessageView(APIView):
    """
    Sends a message in the conversational design thread.
    Triggers Text LLM + Image diffusion model pipeline, saves generated artwork,
    and handles token deduction. Always returns HTTP 200 with friendly feedback.
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]
    permission_classes = [permissions.AllowAny]

    def post(self, request, id):
        user, session_key = _get_user_or_session(request)

        try:
            conversation = AIConversation.objects.get(id=id)
            if not _has_conversation_access(conversation, user, session_key):
                return Response(
                    {"error": "Unauthorized access to design conversation."},
                    status=status.HTTP_403_FORBIDDEN,
                )
        except AIConversation.DoesNotExist:
            return Response(
                {"error": "Design conversation not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = SendMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        prompt = serializer.validated_data["prompt"]
        raw_ref_file = request.FILES.get("reference_file") or request.FILES.get("file")
        ref_file = (
            SimpleUploadedFile(
                raw_ref_file.name,
                raw_ref_file.read(),
                content_type=getattr(raw_ref_file, "content_type", "image/png"),
            )
            if raw_ref_file
            else None
        )
        ref_url = serializer.validated_data.get("reference_url", "")

        try:
            result = process_user_generation_request(
                conversation=conversation,
                user_prompt=prompt,
                reference_file=ref_file,
                reference_url=ref_url,
                user=user,
                session_key=session_key,
            )
            return Response(
                {
                    "user_message": AIMessageSerializer(result["user_message"]).data,
                    "assistant_message": AIMessageSerializer(result["assistant_message"]).data,
                    "artwork": GeneratedArtworkSerializer(result["artwork"]).data if result.get("artwork") else None,
                    "tokens_remaining": result["tokens_remaining"],
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error(f"SendMessageView unhandled exception: {e}", exc_info=True)
            # Create a friendly assistant message so user sees helpful advice in chat rather than a 500 error
            assistant_msg = AIMessage.objects.create(
                conversation=conversation,
                role=AIMessage.Role.ASSISTANT,
                content="We encountered a temporary connection issue processing your design request. Please try again!",
                generated_image_url="",
                generation_metadata={"error": str(e), "tokens_deducted": 0},
            )
            account = get_or_create_token_account(user=user, session_key=session_key)
            return Response(
                {
                    "user_message": {
                        "id": f"err-{int(time.time())}",
                        "role": "user",
                        "content": prompt,
                        "reference_image_url": ref_url,
                        "created_at": timezone.now().isoformat(),
                    },
                    "assistant_message": AIMessageSerializer(assistant_msg).data,
                    "artwork": None,
                    "tokens_remaining": account.available_tokens,
                },
                status=status.HTTP_200_OK,
            )


class SendMessageStreamView(APIView):
    """
    NDJSON streaming version of SendMessageView so the frontend can show a subtle
    'thinking' loader for LLM planning and switch to 'generating_image' only when
    the text-to-image diffusion model is invoked.
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]
    permission_classes = [permissions.AllowAny]

    def post(self, request, id):
        user, session_key = _get_user_or_session(request)

        try:
            conversation = AIConversation.objects.get(id=id)
            if not _has_conversation_access(conversation, user, session_key):
                return Response(
                    {"error": "Unauthorized access to design conversation."},
                    status=status.HTTP_403_FORBIDDEN,
                )
        except AIConversation.DoesNotExist:
            return Response(
                {"error": "Design conversation not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = SendMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        prompt = serializer.validated_data["prompt"]
        raw_ref_file = request.FILES.get("reference_file") or request.FILES.get("file")
        ref_file = (
            SimpleUploadedFile(
                raw_ref_file.name,
                raw_ref_file.read(),
                content_type=getattr(raw_ref_file, "content_type", "image/png"),
            )
            if raw_ref_file
            else None
        )
        ref_url = serializer.validated_data.get("reference_url", "")

        def event_stream():
            try:
                for ev in iter_user_generation_events(
                    conversation=conversation,
                    user_prompt=prompt,
                    reference_file=ref_file,
                    reference_url=ref_url,
                    user=user,
                    session_key=session_key,
                ):
                    if ev["type"] == "stage":
                        out = {"type": "stage", "stage": ev["stage"]}
                        if ev.get("user_message"):
                            out["user_message"] = AIMessageSerializer(ev["user_message"]).data
                        yield json.dumps(out, cls=DjangoJSONEncoder) + "\n"
                    elif ev["type"] == "complete":
                        out = {
                            "type": "complete",
                            "user_message": AIMessageSerializer(ev["user_message"]).data,
                            "assistant_message": AIMessageSerializer(ev["assistant_message"]).data,
                            "artwork": (
                                GeneratedArtworkSerializer(ev["artwork"]).data if ev.get("artwork") else None
                            ),
                            "tokens_remaining": ev["tokens_remaining"],
                        }
                        yield json.dumps(out, cls=DjangoJSONEncoder) + "\n"
            except Exception as e:
                logger.error(f"SendMessageStreamView error: {e}", exc_info=True)
                assistant_msg = AIMessage.objects.create(
                    conversation=conversation,
                    role=AIMessage.Role.ASSISTANT,
                    content="We encountered a temporary connection issue processing your design request. Please try again!",
                    generated_image_url="",
                    generation_metadata={"error": str(e), "tokens_deducted": 0},
                )
                account = get_or_create_token_account(user=user, session_key=session_key)
                yield json.dumps({
                    "type": "complete",
                    "user_message": {
                        "id": f"err-{int(time.time())}",
                        "role": "user",
                        "content": prompt,
                        "reference_image_url": ref_url,
                        "created_at": timezone.now().isoformat(),
                    },
                    "assistant_message": AIMessageSerializer(assistant_msg).data,
                    "artwork": None,
                    "tokens_remaining": account.available_tokens,
                }, cls=DjangoJSONEncoder) + "\n"

        response = StreamingHttpResponse(event_stream(), content_type="application/x-ndjson")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


class ArtworkDeleteView(APIView):
    """Delete a specific generated artwork."""

    permission_classes = [permissions.AllowAny]

    def delete(self, request, id):
        user, session_key = _get_user_or_session(request)
        try:
            artwork = GeneratedArtwork.objects.get(id=id)
            if artwork.user_id:
                if not user or artwork.user_id != user.id:
                    return Response(
                        {"error": "Unauthorized access to artwork."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
            elif artwork.conversation_id and not _has_conversation_access(
                artwork.conversation, user, session_key
            ):
                return Response(
                    {"error": "Unauthorized access to artwork."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            artwork.delete()
            return Response({"message": "Artwork deleted successfully."}, status=status.HTTP_200_OK)
        except GeneratedArtwork.DoesNotExist:
            return Response({"error": "Artwork not found."}, status=status.HTTP_404_NOT_FOUND)


class TokenBalanceView(APIView):
    """Retrieve current token balance and daily free quota reset status."""

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        user, session_key = _get_user_or_session(request)
        account = get_or_create_token_account(user=user, session_key=session_key)
        serializer = UserTokenAccountSerializer(account)
        return Response(serializer.data, status=status.HTTP_200_OK)


class TokenPackagesView(ListAPIView):
    """List available token recharge packages."""

    permission_classes = [permissions.AllowAny]
    serializer_class = TokenPackageSerializer

    def get_queryset(self):
        return TokenPackage.objects.filter(is_active=True).order_by("sort_order", "price")


class TokenCreateOrderView(APIView):
    """
    Creates a Razorpay order for purchasing a TokenPackage.
    """

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        package_id = request.data.get("package_id")
        if not package_id:
            return Response(
                {"error": "package_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        package = get_object_or_404(TokenPackage, id=package_id, is_active=True)
        user, session_key = _get_user_or_session(request)

        amount_paise = int(package.price * 100)
        client = get_razorpay_client()

        receipt = f"token_pkg_{package.id}_{int(time.time())}"
        user_identifier = user.email if user else f"guest_{session_key[:8]}"

        try:
            razorpay_order = client.order.create({
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt,
                "notes": {
                    "package_id": str(package.id),
                    "package_name": package.name,
                    "tokens": str(package.tokens),
                    "user_identifier": user_identifier,
                },
            })

            return Response({
                "razorpay_order_id": razorpay_order["id"],
                "razorpay_key_id": settings.RAZORPAY_KEY_ID,
                "amount": amount_paise,
                "currency": "INR",
                "package": TokenPackageSerializer(package).data,
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Failed to create Razorpay token order: {e}")
            return Response(
                {"error": f"Failed to initiate payment: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class TokenVerifyPaymentView(APIView):
    """
    Verifies Razorpay payment signature and credits purchased tokens to UserTokenAccount.
    """

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        package_id = request.data.get("package_id")
        razorpay_order_id = request.data.get("razorpay_order_id")
        razorpay_payment_id = request.data.get("razorpay_payment_id")
        razorpay_signature = request.data.get("razorpay_signature")

        if not all([package_id, razorpay_order_id, razorpay_payment_id, razorpay_signature]):
            return Response(
                {"error": "Missing required payment verification parameters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        package = get_object_or_404(TokenPackage, id=package_id, is_active=True)
        client = get_razorpay_client()

        try:
            client.utility.verify_payment_signature({
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature,
            })
        except razorpay.errors.SignatureVerificationError:
            logger.warning(f"Razorpay signature verification failed for order {razorpay_order_id}")
            return Response(
                {"error": "Payment verification failed. Invalid signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Payment verified successfully! Credit purchased tokens to the user's account
        user, session_key = _get_user_or_session(request)
        account = get_or_create_token_account(user=user, session_key=session_key)

        account.purchased_tokens += package.tokens
        account.save(update_fields=["purchased_tokens", "updated_at"])

        logger.info(
            f"Successfully credited {package.tokens} tokens to "
            f"{user.email if user else f'guest({session_key[:8]})'}. "
            f"Total available: {account.available_tokens}"
        )

        return Response({
            "success": True,
            "message": f"Successfully added {package.tokens} design tokens to your account!",
            "tokens_added": package.tokens,
            "account": UserTokenAccountSerializer(account).data,
        }, status=status.HTTP_200_OK)
