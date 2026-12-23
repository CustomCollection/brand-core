"""
AI Model Adapters for CustomCollection Design Engine.

Configured Cloudflare Workers AI Models:
1. Text-to-Text Model: GLM-4.7-Flash (@cf/zai-org/glm-4.7-flash)
2. Text-to-Image Model: FLUX.2 Klein 4B (@cf/black-forest-labs/flux-2-klein-4b)
"""

import io
import json
import logging
import random
import re
from collections import deque
import requests
from decouple import config
from PIL import Image, ImageDraw, ImageChops

logger = logging.getLogger(__name__)


def _sanitize_diffusion_prompt(prompt: str) -> str:
    """Remove negative garment/mockup phrases that cause FLUX to draw t-shirts or mockups."""
    cleaned = str(prompt or "").strip()
    patterns = [
        r",?\s*\bno\s+t-?shirt\s*(?:mockup)?s?\b",
        r",?\s*\bno\s+shirt\s*(?:mockup)?s?\b",
        r",?\s*\bno\s+mannequins?\b",
        r",?\s*\bno\s+white\s+square\s+box(?:es)?\b",
        r",?\s*\bno\s+background\s+frame\b",
        r"\bprofessional\s+t-?shirt\s+graphic\s+design\b",
        r"\bt-?shirt\s+printing\b",
        r"\bapparel\s+graphic\b",
    ]
    for pat in patterns:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s*,\s*,+", ", ", cleaned)
    return cleaned.strip(" ,.")


def _clean_assistant_reply(reply: str) -> str:
    """Strip internal prompt debug blocks or code fences from user-visible chat replies."""
    text = str(reply or "").strip()
    text = re.sub(r"\[Artwork generated with prompt:[^\]]*\]", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"```json\s*|\s*```", "", text, flags=re.IGNORECASE)
    return text.strip()


def process_transparency_fast(image_bytes, allow_background=False):
    """
    Ensures generated artwork has a true transparent background for DTG/DTF printing
    via border flood-fill so inner white highlights remain intact, UNLESS the user
    explicitly requested a background scene.
    """
    if allow_background:
        return image_bytes

    try:
        import numpy as np

        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        arr = np.asarray(img, dtype=np.uint8).copy()
        h, w, _ = arr.shape
        if h == 0 or w == 0:
            return image_bytes

        rgb = arr[..., :3].astype(np.int16)
        cmin = rgb.min(axis=2)
        cmax = rgb.max(axis=2)
        is_near_white = (cmin > 224) & ((cmax - cmin) < 28)

        # Only strip white if borders actually look white/light
        border_white_ratio = (
            is_near_white[0, :].mean()
            + is_near_white[-1, :].mean()
            + is_near_white[:, 0].mean()
            + is_near_white[:, -1].mean()
        ) / 4.0

        if border_white_ratio > 0.35:
            visited = np.zeros((h, w), dtype=bool)
            q = deque()
            for x in range(w):
                if is_near_white[0, x]:
                    visited[0, x] = True
                    q.append((0, x))
                if is_near_white[h - 1, x] and not visited[h - 1, x]:
                    visited[h - 1, x] = True
                    q.append((h - 1, x))
            for y in range(1, h - 1):
                if is_near_white[y, 0] and not visited[y, 0]:
                    visited[y, 0] = True
                    q.append((y, 0))
                if is_near_white[y, w - 1] and not visited[y, w - 1]:
                    visited[y, w - 1] = True
                    q.append((y, w - 1))

            while q:
                cy, cx = q.popleft()
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and is_near_white[ny, nx]:
                        visited[ny, nx] = True
                        q.append((ny, nx))

            arr[visited, 3] = 0
            img = Image.fromarray(arr, mode="RGBA")

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as e:
        logger.warning(f"Transparency processing skipped: {e}")
        return image_bytes


# ==============================================================================
# TEXT-TO-TEXT LLM ADAPTERS
# ==============================================================================

class BaseTextAdapter:
    """Base interface for conversational design prompt planners."""

    def prepare_design_prompt(
        self,
        user_prompt,
        conversation_history,
        reference_image_url=None,
        latest_artwork_url=None,
        latest_artwork_prompt=None,
    ):
        """
        Returns a dict:
        {
            "intent": "chat" | "generate_image",
            "refined_prompt": str,
            "assistant_reply": str,
            "provider": str,
            "model": str
        }
        """
        raise NotImplementedError


class CloudflareTextAdapter(BaseTextAdapter):
    """
    Cloudflare Workers AI Text LLM Adapter for GLM-4.7-Flash (@cf/zai-org/glm-4.7-flash).
    Provides intelligent intent classification, context-aware multi-turn prompt engineering,
    and DTG/DTF t-shirt print optimization.
    """

    def __init__(self):
        self.account_id = config("CLOUDFLARE_ACCOUNT_ID", default="").strip()
        self.api_token = config(
            "CLOUDFLARE_API_TOKEN",
            default=config("CLOUDFLARE_API_KEY", default="")
        ).strip()
        raw_model = config(
            "CLOUDFLARE_TEXT_MODEL",
            default="@cf/zai-org/glm-4.7-flash"
        ).strip()

        # Handle user-friendly aliases like "GLM-4.7-Flash" or full CF ID
        if "glm" in raw_model.lower() and not raw_model.startswith("@cf/"):
            self.model = "@cf/zai-org/glm-4.7-flash"
        else:
            self.model = raw_model or "@cf/zai-org/glm-4.7-flash"

    def is_configured(self):
        return bool(self.account_id and self.api_token)

    def prepare_design_prompt(
        self,
        user_prompt,
        conversation_history,
        reference_image_url=None,
        latest_artwork_url=None,
        latest_artwork_prompt=None,
    ):
        if not self.is_configured():
            if config("DJANGO_DEBUG", default=False, cast=bool) or config("DJANGO_ENV", default="development") == "development":
                logger.info("Cloudflare credentials not configured. Using development mock text adapter.")
                return MockDevTextAdapter().prepare_design_prompt(user_prompt, conversation_history, reference_image_url)
            raise ValueError("CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN is not configured in .env.")

        url = f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run/{self.model}"
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }

        system_instruction = (
            "You are an expert creative director and digital illustration planner for CustomCollection.\n"
            "Your job is to converse helpfully with the customer and output strict JSON with an intent and, "
            "when creating/editing artwork, a standalone image prompt for FLUX.2.\n\n"
            "--- STEP 1: USER INTENT CLASSIFICATION ---\n"
            "1. 'chat': Greetings ('hi', 'hello', 'hey'), general questions ('what type of images can you design?', "
            "'how does printing work?', 'what sizes do you have?', 'thanks'), or conversational questions NOT asking to draw or edit an image.\n"
            "2. 'generate_image': User asks to create an illustration/graphic OR asks to edit/modify/convert "
            "('make it png', 'transparent background', 'make it darker', 'rotate it', 'change color') from the current chat design.\n\n"
            "--- STEP 2: IF INTENT IS 'chat' ---\n"
            "- Set 'intent' to 'chat' and 'refined_prompt' to \"\".\n"
            "- Give a concise, helpful reply (1-2 sentences).\n\n"
            "--- STEP 3: IF INTENT IS 'generate_image' ---\n"
            "- Set 'intent' to 'generate_image'.\n"
            "- NEVER include '[Artwork generated with prompt: ...]' or JSON snippets inside 'assistant_reply'. Keep 'assistant_reply' natural and concise (1-2 sentences).\n"
            "- MULTI-TURN CONTINUITY:\n"
            "  * If there is a Previous Artwork Concept in context, PRESERVE its exact core subject, characters, pose, and composition across turns!\n"
            "  * When the user requests a follow-up change (e.g. 'make it darker', 'make it png type', 'transparent background'), "
            "rewrite the COMPLETE standalone 'refined_prompt' keeping the previous subject intact while applying the change.\n"
            "- DIFFUSION PROMPT RULES (CRITICAL FOR FLUX.2):\n"
            "  * NEVER write negative garment words like 'no t-shirt', 'no mockup', 'no mannequin', 't-shirt design', or 'apparel graphic' in 'refined_prompt'! "
            "Diffusion models draw words even after 'no'. Describe ONLY the 2D artwork itself.\n"
            "  * When NO full scene background is requested (or user asks for PNG / transparent / sticker): "
            "end 'refined_prompt' with 'standalone centered 2D vector illustration sticker, crisp contour edges, isolated on pure solid white backdrop, vibrant colors'.\n"
            "  * When a full scene background IS requested (e.g. 'beach sunset background', 'sea scenery'): "
            "describe the full scene and end with '2D digital illustration artwork, rich vibrant colors, high detail'.\n"
            "- COPYRIGHT SAFETY: Replace trademarked brand/hero names with original visual descriptions.\n"
            "- TAGS: 3 to 6 concise lowercase descriptive tags in 'tags'.\n\n"
            "--- OUTPUT FORMAT (RAW JSON ONLY, NO MARKDOWN FENCES OR EXTRA TEXT) ---\n"
            "{\n"
            '  "intent": "chat" | "generate_image",\n'
            '  "assistant_reply": "<friendly concise reply to user, no prompt debug text>",\n'
            '  "refined_prompt": "<complete standalone visual prompt for FLUX.2, or empty string if chat>",\n'
            '  "tags": ["tag1", "tag2", "tag3"]\n'
            "}"
        )

        messages = [{"role": "system", "content": system_instruction}]

        # Include clean prior conversation turns (strip any legacy bracketed prompt tags)
        for msg in conversation_history[-8:]:
            role = "user" if msg.role == "user" else "assistant"
            msg_text = _clean_assistant_reply(msg.content) if role == "assistant" else (msg.content or "")
            if msg_text:
                messages.append({"role": role, "content": msg_text})

        # Pass previous artwork visual context separately (not inside assistant messages)
        context_notes = []
        if latest_artwork_prompt:
            clean_prev_prompt = _sanitize_diffusion_prompt(latest_artwork_prompt)
            context_notes.append(
                f'CONTEXT - Previous Artwork Prompt (preserve this subject for follow-up edits): "{clean_prev_prompt}"'
            )
        if reference_image_url:
            context_notes.append(f"CONTEXT - User Attached Reference Image URL: {reference_image_url}")

        current_content = f"Latest User Request: {user_prompt}"
        if context_notes:
            current_content = "\n".join(context_notes) + "\n\n" + current_content

        messages.append({"role": "user", "content": current_content})

        payload = {
            "messages": messages,
            "max_tokens": 1500,
            "temperature": 0.4,
        }

        # Generous 60s timeout for GLM-4.7-Flash reasoning
        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        data = resp.json()

        if not data.get("success", True) and "errors" in data and data["errors"]:
            raise RuntimeError(f"Cloudflare Workers AI error: {data['errors']}")

        raw_text = ""
        if "result" in data:
            res_obj = data["result"]
            if isinstance(res_obj, dict):
                if "choices" in res_obj and res_obj["choices"]:
                    raw_text = res_obj["choices"][0].get("message", {}).get("content", "")
                elif "response" in res_obj:
                    raw_text = res_obj["response"]
            elif isinstance(res_obj, str):
                raw_text = res_obj
        elif "choices" in data and data["choices"]:
            raw_text = data["choices"][0].get("message", {}).get("content", "")

        intent = "generate_image"
        assistant_reply = "Here is your custom design artwork!"
        refined_prompt = ""
        tags = []

        if raw_text:
            try:
                clean_text = raw_text.strip()
                json_match = re.search(r"\{.*\}", clean_text, re.DOTALL)
                if json_match:
                    clean_text = json_match.group(0)
                parsed = json.loads(clean_text)
                intent = parsed.get("intent", "generate_image")
                assistant_reply = _clean_assistant_reply(parsed.get("assistant_reply", assistant_reply)) or assistant_reply
                refined_prompt = str(parsed.get("refined_prompt", "") or "").strip()
                if isinstance(parsed.get("tags"), list):
                    tags = [str(t).strip().lower() for t in parsed["tags"] if str(t).strip()]
            except Exception as e:
                logger.warning(f"Failed to parse GLM JSON output: {e}. Raw: {raw_text[:150]}")
                bracket_match = re.search(r"\[Artwork generated with prompt:\s*([^\]]+)\]", raw_text, re.IGNORECASE | re.DOTALL)
                greetings = ["hi", "hii", "hiii", "hello", "hey", "what's up", "whats up", "howdy", "thanks", "thank you"]
                q_prefixes = ("what ", "how ", "why ", "when ", "where ", "can you ", "do you ")
                low_prompt = user_prompt.lower().strip()
                if not bracket_match and (
                    low_prompt in greetings
                    or (len(user_prompt.split()) <= 2 and not latest_artwork_prompt)
                    or (low_prompt.endswith("?") and low_prompt.startswith(q_prefixes) and "make" not in low_prompt and "png" not in low_prompt)
                ):
                    intent = "chat"
                    assistant_reply = _clean_assistant_reply(raw_text) or "Hi there! What kind of custom artwork would you like to create today?"
                    refined_prompt = ""
                    tags = []
                else:
                    intent = "generate_image"
                    assistant_reply = _clean_assistant_reply(raw_text) or "I have updated your design artwork!"
                    if bracket_match:
                        refined_prompt = bracket_match.group(1).strip()
                    elif latest_artwork_prompt:
                        refined_prompt = f"{_sanitize_diffusion_prompt(latest_artwork_prompt)}, {user_prompt}"
                    else:
                        refined_prompt = user_prompt
                    tags = [w.strip().lower() for w in refined_prompt.split() if len(w) > 2 and w.isalpha()][:5]

        if intent == "generate_image":
            if not refined_prompt:
                refined_prompt = (
                    f"{_sanitize_diffusion_prompt(latest_artwork_prompt)}, {user_prompt}"
                    if latest_artwork_prompt
                    else user_prompt
                )
            refined_prompt = _sanitize_diffusion_prompt(refined_prompt)
        else:
            refined_prompt = ""

        return {
            "intent": intent,
            "refined_prompt": refined_prompt,
            "assistant_reply": _clean_assistant_reply(assistant_reply),
            "tags": tags,
            "provider": "cloudflare",
            "model": self.model,
        }


class MockDevTextAdapter(BaseTextAdapter):
    """
    Intelligent development fallback when no third-party LLM keys are supplied.
    Ensures developer/staging flows work seamlessly with polished responses.
    """

    def prepare_design_prompt(
        self,
        user_prompt,
        conversation_history,
        reference_image_url=None,
        latest_artwork_url=None,
        latest_artwork_prompt=None,
    ):
        greetings = ["hi", "hii", "hiii", "hello", "hey", "what's up", "whats up", "howdy"]
        if user_prompt.lower().strip() in greetings or len(user_prompt.split()) <= 2:
            return {
                "intent": "chat",
                "refined_prompt": "",
                "assistant_reply": "Hello! Welcome to CustomCollection AI Design Studio. What design theme or idea would you like to create today?",
                "provider": "dev_mock",
                "model": "rule-based-v1",
            }

        style_hints = ["vector graphics", "cyberpunk neon", "minimalist line art", "vintage retro", "bold typography"]
        chosen_style = random.choice(style_hints)

        refined = f"High-contrast apparel graphic: {user_prompt}, styled as {chosen_style}, sharp contours, isolated on transparent background, 300 DPI print quality."
        reply = (
            f"I have crafted a custom design for your concept: \"{user_prompt}\". "
            f"Optimized with {chosen_style} aesthetic for crisp garment printing."
        )

        words = [w.strip().lower() for w in user_prompt.split() if len(w) > 2 and w.isalpha()]
        tags = words[:5] or ["custom", "graphic", "apparel"]

        return {
            "intent": "generate_image",
            "refined_prompt": refined,
            "assistant_reply": reply,
            "tags": tags,
            "provider": "dev_mock",
            "model": "rule-based-v1",
        }


# ==============================================================================
# TEXT-TO-IMAGE DIFFUSION ADAPTERS
# ==============================================================================

class BaseImageAdapter:
    """Base interface for text-to-image artwork generators."""

    def generate_artwork(self, prompt, reference_image_url=None, allow_background=False):
        """
        Returns a dict:
        {
            "image_bytes": bytes,
            "provider": str,
            "model": str,
            "width": int,
            "height": int
        }
        """
        raise NotImplementedError


class CloudflareImageAdapter(BaseImageAdapter):
    """
    Cloudflare Workers AI Image Generation Adapter for FLUX.2 Klein 4B (@cf/black-forest-labs/flux-2-klein-4b).
    Ultra-fast distilled image generation model using multipart/form-data inputs.
    """

    def __init__(self):
        self.account_id = config("CLOUDFLARE_ACCOUNT_ID", default="").strip()
        self.api_token = config(
            "CLOUDFLARE_API_TOKEN",
            default=config("CLOUDFLARE_API_KEY", default="")
        ).strip()
        raw_model = config(
            "CLOUDFLARE_IMAGE_MODEL",
            default="@cf/black-forest-labs/flux-2-klein-4b"
        ).strip()

        # Handle user-friendly aliases like "FLUX.2 Klein 4B" or full CF ID
        if "flux" in raw_model.lower() and not raw_model.startswith("@cf/"):
            self.model = "@cf/black-forest-labs/flux-2-klein-4b"
        else:
            self.model = raw_model or "@cf/black-forest-labs/flux-2-klein-4b"

    def is_configured(self):
        return bool(self.account_id and self.api_token)

    def generate_artwork(self, prompt, reference_image_url=None, allow_background=False):
        if not self.is_configured():
            if config("DJANGO_DEBUG", default=False, cast=bool) or config("DJANGO_ENV", default="development") == "development":
                logger.info("Cloudflare credentials not configured. Using development mock image adapter.")
                return MockDevImageAdapter().generate_artwork(prompt, reference_image_url, allow_background)
            raise ValueError("CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN is not configured in .env.")

        url = f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run/{self.model}"
        headers = {
            "Authorization": f"Bearer {self.api_token}",
        }

        # Positive-only visual prompt (never mention t-shirt/mockup/mannequin or FLUX draws one)
        clean_prompt = _sanitize_diffusion_prompt(prompt) or prompt
        if allow_background:
            apparel_prompt = (
                f"{clean_prompt}, crisp high-detail 2D digital illustration artwork, "
                f"rich vibrant saturated ink colors, full scene background"
            )
        else:
            apparel_prompt = (
                f"{clean_prompt}, standalone centered 2D vector illustration sticker, "
                f"isolated subject on pure solid white backdrop, sharp clean contour edges, vibrant ink colors"
            )

        data = {
            "prompt": apparel_prompt,
            "width": "1024",
            "height": "1024",
        }

        files = {}
        if reference_image_url:
            try:
                ref_resp = requests.get(reference_image_url, timeout=15)
                if ref_resp.status_code == 200:
                    files["image"] = ("reference.png", ref_resp.content, "image/png")
            except Exception as e:
                logger.warning(f"Could not load reference image for FLUX: {e}")

        try:
            # 90s timeout for FLUX image synthesis
            if files:
                resp = requests.post(url, headers=headers, data=data, files=files, timeout=90)
            else:
                resp = requests.post(url, headers=headers, data=data, timeout=90)

            # Check status and parse Cloudflare error payload if failed
            if resp.status_code != 200:
                err_text = resp.text
                try:
                    err_json = resp.json()
                    err_msgs = [e.get("message", "") for e in err_json.get("errors", [])]
                    if err_msgs:
                        err_text = "; ".join(err_msgs)
                except Exception:
                    pass
                raise RuntimeError(f"Cloudflare FLUX API Error ({resp.status_code}): {err_text}")

            content_type = resp.headers.get("content-type", "")
            if "application/json" in content_type:
                payload = resp.json()
                if not payload.get("success", True) and "errors" in payload and payload["errors"]:
                    raise RuntimeError(f"Cloudflare FLUX error: {payload['errors']}")

                result = payload.get("result", {})
                b64_str = result.get("image") if isinstance(result, dict) else payload.get("image")
                if not b64_str:
                    raise RuntimeError(f"No image returned from Cloudflare FLUX: {payload}")

                import base64
                raw_image_bytes = base64.b64decode(b64_str)
            else:
                raw_image_bytes = resp.content

            # Post-process to guarantee transparent background for DTG/DTF printing, unless background was requested
            final_image_bytes = process_transparency_fast(raw_image_bytes, allow_background=allow_background)

            return {
                "image_bytes": final_image_bytes,
                "provider": "cloudflare",
                "model": self.model,
                "width": 1024,
                "height": 1024,
            }
        except Exception as e:
            logger.error(f"FLUX generation error: {e}")
            raise


class MockDevImageAdapter(BaseImageAdapter):
    """
    Procedural graphic design renderer using Pillow.
    Ensures that when testing or when API keys are not supplied yet,
    the application returns a high-res (1024x1024) PNG graphic with transparent
    background, rich typography, geometric badge, and artistic palettes.
    """

    def generate_artwork(self, prompt, reference_image_url=None, allow_background=False):
        width, height = 1024, 1024
        # Create transparent canvas (RGBA) or filled background if requested
        if allow_background:
            img = Image.new("RGBA", (width, height), (20, 30, 48, 255))
        else:
            img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Palette selection
        palettes = [
            ("#f97316", "#ef4444", "#fbbf24"),  # Sunset Orange / Amber
            ("#06b6d4", "#3b82f6", "#8b5cf6"),  # Neon Cyber / Blue
            ("#10b981", "#14b8a6", "#84cc16"),  # Emerald Green
            ("#ec4899", "#d946ef", "#f43f5e"),  # Vaporwave Pink
        ]
        color1, color2, color3 = random.choice(palettes)

        # Draw artistic circular emblem with layered rings
        cx, cy, radius = 512, 450, 280
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=color1, width=8)
        draw.ellipse([cx - (radius - 30), cy - (radius - 30), cx + (radius - 30), cy + (radius - 30)], outline=color2, width=4)

        # Draw decorative celestial / geometric stars inside
        draw.polygon([(cx, cy - 140), (cx + 35, cy - 35), (cx + 140, cy), (cx + 35, cy + 35), (cx, cy + 140), (cx - 35, cy + 35), (cx - 140, cy), (cx - 35, cy - 35)], fill=color3)

        # Draw dynamic banner ribbons
        draw.rectangle([150, 750, 874, 880], fill=color1)
        draw.rectangle([160, 760, 864, 870], outline="#ffffff", width=3)

        # Clean prompt words for badge
        words = [w.strip().upper() for w in prompt.split() if len(w) > 2]
        title_text = " ".join(words[:4]) if words else "CUSTOM ART"
        subtitle_text = "ORIGINAL AI EDITION • 300 DPI"

        # Text rendering
        draw.text((cx, 800), title_text[:24], fill="#ffffff", anchor="mm", font_size=36)
        draw.text((cx, 840), subtitle_text, fill="#ffffff", anchor="mm", font_size=16)

        # Top arched title
        draw.text((cx, 120), "CUSTOMCOLLECTION", fill=color2, anchor="mm", font_size=28)

        # Save to PNG bytes
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        image_bytes = buf.getvalue()

        return {
            "image_bytes": image_bytes,
            "provider": "dev_mock",
            "model": "procedural-badge-v1",
            "width": width,
            "height": height,
        }


# ==============================================================================
# PIPELINE CONTROLLER (Direct Single-Model Cloudflare Architecture)
# ==============================================================================

def get_text_adapter():
    """Returns the primary text-to-text model adapter (Cloudflare GLM-4.7-Flash)."""
    return CloudflareTextAdapter()


def get_image_adapter():
    """Returns the primary text-to-image model adapter (Cloudflare FLUX.2 Klein 4B)."""
    return CloudflareImageAdapter()


class AIServicePipeline:
    """
    Executes prompt preparation using Cloudflare GLM-4.7-Flash
    and artwork generation using Cloudflare FLUX.2 Klein 4B.
    """

    def __init__(self):
        self.text_adapter = get_text_adapter()
        self.image_adapter = get_image_adapter()

    def execute_text_generation(
        self,
        user_prompt,
        conversation_history,
        reference_image_url=None,
        latest_artwork_url=None,
        latest_artwork_prompt=None,
    ):
        """Prepares design prompt using Cloudflare GLM-4.7-Flash with full context continuity."""
        res = self.text_adapter.prepare_design_prompt(
            user_prompt,
            conversation_history,
            reference_image_url=reference_image_url,
            latest_artwork_url=latest_artwork_url,
            latest_artwork_prompt=latest_artwork_prompt,
        )
        logger.info(f"Text prompt prepared via: {res.get('provider')} ({res.get('model')}) - Intent: {res.get('intent')}")
        return res

    def execute_image_generation(self, prompt, reference_image_url=None, allow_background=False):
        """Generates artwork using Cloudflare FLUX.2 Klein 4B."""
        res = self.image_adapter.generate_artwork(prompt, reference_image_url, allow_background=allow_background)
        logger.info(f"Artwork generated via: {res.get('provider')} ({res.get('model')})")
        return res
