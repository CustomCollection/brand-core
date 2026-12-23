"""
Service orchestration for AI Design Workspace.

Handles:
- Token account management (daily free tokens + purchased balance).
- Multi-turn conversation management.
- Execution of configured text-to-text LLM and text-to-image diffusion models.
- AWS S3 asset upload for reference images and generated artwork.
- Seamless artwork persistence and token deduction.
"""

import io
import logging
import time
from django.utils import timezone

from apps.common.s3_storage import PREFIX_AI, upload_bytes_to_s3, upload_file_to_s3
from .adapters import AIServicePipeline
from .models import AIConversation, AIMessage, GeneratedArtwork, UserTokenAccount

logger = logging.getLogger(__name__)

pipeline = AIServicePipeline()


def get_or_create_token_account(user=None, session_key=""):
    """
    Retrieves or initializes the token ledger for an authenticated user or guest session.
    Automatically replenishes the 5 free daily tokens if a new day has arrived.
    """
    if user and user.is_authenticated:
        account, _ = UserTokenAccount.objects.get_or_create(
            user=user,
            defaults={"daily_free_tokens": 5, "last_reset_date": timezone.localdate()},
        )
    else:
        account, _ = UserTokenAccount.objects.get_or_create(
            session_key=session_key or "guest_default",
            user=None,
            defaults={"daily_free_tokens": 5, "last_reset_date": timezone.localdate()},
        )

    account.check_and_reset_daily()
    return account


def upload_reference_image(file_obj):
    """Uploads a user-supplied AI reference image to AWS S3."""
    return upload_file_to_s3(file_obj, prefix=PREFIX_AI)


def upload_generated_artwork(image_bytes, prompt):
    """Uploads generated AI artwork bytes to AWS S3."""
    return upload_bytes_to_s3(
        data_bytes=image_bytes,
        prefix=PREFIX_AI,
        filename=f"ai_{int(time.time())}.png",
        content_type="image/png",
    )


def _should_allow_background(user_prompt, refined_prompt):
    """
    Determines if the user explicitly requested a full background/scene rather than
    an isolated transparent sticker cutout.
    """
    user_lower = (user_prompt or "").lower()
    refined_lower = (refined_prompt or "").lower()

    # Negative indicators (explicitly requesting transparency or isolation)
    negative_cues = [
        "no background",
        "without background",
        "transparent",
        "transparent background",
        "remove background",
        "zero background",
        "cutout",
    ]
    if any(neg in user_lower for neg in negative_cues):
        return False

    # Positive indicators for scenes/backgrounds
    positive_cues = [
        "sea background",
        "ocean background",
        "beach background",
        "nature background",
        "proper background",
        "full background",
        "with background",
        "landscape background",
        "sunset background",
        "scenery",
        "unlike a sticker",
        "not a sticker",
    ]
    if any(cue in user_lower for cue in positive_cues):
        return True

    # General background check if user explicitly mentioned "background" positively
    if "background" in user_lower and not any(neg in user_lower for neg in negative_cues):
        return True

    return False


def iter_user_generation_events(
    conversation,
    user_prompt,
    reference_file=None,
    reference_url="",
    user=None,
    session_key="",
):
    """
    Generator executing a conversational design generation turn in stages so callers
    can either stream real-time progress (thinking -> generating_image -> complete)
    or consume the final payload synchronously.
    """
    start_time = time.time()
    token_account = get_or_create_token_account(user=user, session_key=session_key)

    ref_image_url = reference_url
    if reference_file:
        ref_image_url = upload_reference_image(reference_file)

    user_msg = AIMessage.objects.create(
        conversation=conversation,
        role=AIMessage.Role.USER,
        content=user_prompt,
        reference_image_url=ref_image_url or "",
    )

    yield {"type": "stage", "stage": "thinking", "user_message": user_msg}

    history = list(conversation.messages.all().order_by("created_at"))
    latest_artwork = conversation.artworks.order_by("-created_at").first()
    latest_artwork_url = latest_artwork.image_url if latest_artwork else None
    latest_artwork_prompt = latest_artwork.prompt_used if latest_artwork else None

    try:
        text_result = pipeline.execute_text_generation(
            user_prompt=user_prompt,
            conversation_history=history,
            reference_image_url=ref_image_url,
            latest_artwork_url=latest_artwork_url,
            latest_artwork_prompt=latest_artwork_prompt,
        )
    except Exception as e:
        logger.error(f"Text LLM generation failed: {e}")
        assistant_msg = AIMessage.objects.create(
            conversation=conversation,
            role=AIMessage.Role.ASSISTANT,
            content="I apologize, but I encountered a brief connection delay with the AI service. Please try submitting your design prompt again!",
            generated_image_url="",
            generation_metadata={"error": str(e), "tokens_deducted": 0},
        )
        conversation.save(update_fields=["updated_at"])
        yield {
            "type": "complete",
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "artwork": None,
            "tokens_remaining": token_account.available_tokens,
        }
        return

    intent = text_result.get("intent", "generate_image")
    assistant_reply = text_result.get("assistant_reply", "How can I help you design today?")
    refined_prompt = text_result.get("refined_prompt", "")

    if intent == "chat" or not refined_prompt:
        assistant_msg = AIMessage.objects.create(
            conversation=conversation,
            role=AIMessage.Role.ASSISTANT,
            content=assistant_reply,
            generated_image_url="",
            generation_metadata={
                "intent": "chat",
                "text_provider": text_result.get("provider", "cloudflare"),
                "text_model": text_result.get("model", "glm-4.7-flash"),
                "tokens_deducted": 0,
            },
        )
        conversation.save(update_fields=["updated_at"])
        yield {
            "type": "complete",
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "artwork": None,
            "tokens_remaining": token_account.available_tokens,
        }
        return

    if token_account.available_tokens < 1:
        error_msg = "You have used all available design tokens. You can buy more tokens anytime or wait for 5 free tokens replenishing at midnight (00:00 IST)."
        assistant_msg = AIMessage.objects.create(
            conversation=conversation,
            role=AIMessage.Role.ASSISTANT,
            content=error_msg,
            generated_image_url="",
            generation_metadata={"error": "tokens_exhausted", "tokens_deducted": 0},
        )
        yield {
            "type": "complete",
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "artwork": None,
            "tokens_remaining": token_account.available_tokens,
        }
        return

    # Notify streaming UI that diffusion image generation has begun
    yield {"type": "stage", "stage": "generating_image"}

    allow_background = _should_allow_background(user_prompt, refined_prompt)

    try:
        image_result = pipeline.execute_image_generation(
            prompt=refined_prompt,
            reference_image_url=ref_image_url or latest_artwork_url,
            allow_background=allow_background,
        )
    except Exception as e:
        err_str = str(e)
        logger.error(f"Image generation failed for prompt '{refined_prompt}': {err_str}")
        if "flagged" in err_str.lower() or "3030" in err_str or "safety" in err_str.lower():
            friendly_reply = (
                "⚠️ Your design request was flagged by Cloudflare's content filter (often triggered by trademarked names like superhero characters or brand logos).\n\n"
                "💡 Tip: Try describing the concept using original visual details (e.g. 'arachnid hero in webbed suit' instead of copyrighted names)."
            )
        else:
            friendly_reply = (
                "We encountered a temporary connection issue while generating this image. Please try again in a few moments."
            )

        assistant_msg = AIMessage.objects.create(
            conversation=conversation,
            role=AIMessage.Role.ASSISTANT,
            content=friendly_reply,
            generated_image_url="",
            generation_metadata={"error": err_str, "tokens_deducted": 0},
        )
        conversation.save(update_fields=["updated_at"])
        yield {
            "type": "complete",
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "artwork": None,
            "tokens_remaining": token_account.available_tokens,
        }
        return

    final_image_url = upload_generated_artwork(
        image_bytes=image_result["image_bytes"],
        prompt=refined_prompt,
    )
    elapsed_time = round(time.time() - start_time, 2)

    assistant_msg = AIMessage.objects.create(
        conversation=conversation,
        role=AIMessage.Role.ASSISTANT,
        content=assistant_reply,
        generated_image_url=final_image_url,
        generation_metadata={
            "prompt_used": refined_prompt,
            "allow_background": allow_background,
            "text_provider": text_result["provider"],
            "text_model": text_result["model"],
            "image_provider": image_result["provider"],
            "image_model": image_result["model"],
            "elapsed_seconds": elapsed_time,
            "tokens_deducted": 1,
        },
    )

    raw_tags = text_result.get("tags", [])
    if isinstance(raw_tags, list):
        clean_tags = [str(t).strip().lower() for t in raw_tags if str(t).strip()]
    else:
        clean_tags = []

    if not clean_tags and refined_prompt:
        clean_tags = [w.strip().lower() for w in refined_prompt.split() if len(w) > 2 and w.isalpha()][:5]

    artwork = GeneratedArtwork.objects.create(
        conversation=conversation,
        message=assistant_msg,
        user=user if user and user.is_authenticated else None,
        session_key=session_key or "",
        image_url=final_image_url,
        prompt_used=refined_prompt,
        tags=clean_tags,
        provider=image_result["provider"],
        model_name=image_result["model"],
        width=image_result["width"],
        height=image_result["height"],
    )

    token_account.deduct_token()

    conversation.total_generations += 1
    if not conversation.title or conversation.title == "New Design Chat":
        words = user_prompt.split()
        conversation.title = " ".join(words[:5]).capitalize()
    conversation.save(update_fields=["total_generations", "title", "updated_at"])

    yield {
        "type": "complete",
        "user_message": user_msg,
        "assistant_message": assistant_msg,
        "artwork": artwork,
        "tokens_remaining": token_account.available_tokens,
    }


def process_user_generation_request(
    conversation,
    user_prompt,
    reference_file=None,
    reference_url="",
    user=None,
    session_key="",
):
    """Synchronous wrapper returning the final completion payload."""
    final_result = None
    for event in iter_user_generation_events(
        conversation=conversation,
        user_prompt=user_prompt,
        reference_file=reference_file,
        reference_url=reference_url,
        user=user,
        session_key=session_key,
    ):
        if event.get("type") == "complete":
            final_result = {
                "user_message": event["user_message"],
                "assistant_message": event["assistant_message"],
                "artwork": event["artwork"],
                "tokens_remaining": event["tokens_remaining"],
            }
    return final_result
