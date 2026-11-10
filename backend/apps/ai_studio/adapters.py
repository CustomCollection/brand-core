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
import requests
from decouple import config
from PIL import Image, ImageDraw, ImageChops

logger = logging.getLogger(__name__)


def process_transparency_fast(image_bytes, allow_background=False):
    """
    Ensures generated artwork has a true transparent background for DTG/DTF printing,
    UNLESS the user explicitly requested a background scene (e.g. landscape, sea background).

    If allow_background is True:
        Returns raw image bytes without stripping background.
    If allow_background is False:
        Detects if borders/corners are light/white (>220) and creates an RGBA alpha mask
        using fast C-level Pillow operations (takes ~0.1s for 1024x1024).
    """
    if allow_background:
        return image_bytes

    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        w, h = img.size

        # Sample border corner pixels
        corners = [
            img.getpixel((0, 0)),
            img.getpixel((w - 1, 0)),
            img.getpixel((0, h - 1)),
            img.getpixel((w - 1, h - 1)),
        ]
        avg_r = sum(c[0] for c in corners) / 4
        avg_g = sum(c[1] for c in corners) / 4
        avg_b = sum(c[2] for c in corners) / 4

        # If background corners are predominantly light/white (> 220 in RGB channels)
        if avg_r > 220 and avg_g > 220 and avg_b > 220:
            r, g, b, a = img.split()
            # Mark near-white pixels (threshold: > 235)
            mask_r = r.point(lambda p: 255 if p > 235 else 0)
            mask_g = g.point(lambda p: 255 if p > 235 else 0)
            mask_b = b.point(lambda p: 255 if p > 235 else 0)
            white_mask = ImageChops.darker(ImageChops.darker(mask_r, mask_g), mask_b)
            # Invert: white background becomes alpha 0, design content remains alpha 255
            alpha = ImageChops.invert(white_mask)
            img.putalpha(alpha)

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
            "You are an expert creative director and apparel graphic designer for CustomCollection.\n"
            "Your job is to understand the customer's design needs, converse naturally, and engineer an accurate, "
            "print-ready prompt for our text-to-image diffusion model (FLUX.2).\n\n"
            "--- STEP 1: USER INTENT CLASSIFICATION ---\n"
            "Determine the user's intent:\n"
            "1. 'chat': The user is greeting (e.g. 'hi', 'hello', 'hey', 'what's up', 'how are you'), chit-chatting, asking a general question, "
            "or sending a message that is NOT a request to create or modify an artwork.\n"
            "2. 'generate_image': The user is describing an artwork concept, requesting a design, or asking to modify, refine, "
            "rotate, shift, recolor, or continue from previous design instructions in this chat.\n\n"
            "--- STEP 2: IF INTENT IS 'chat' ---\n"
            "- Set 'intent' to 'chat'.\n"
            "- Set 'refined_prompt' to empty string \"\".\n"
            "- Provide a warm, concise assistant reply (1-2 sentences) asking the user what kind of design, theme, character, "
            "or style they would like to create for their custom t-shirt.\n\n"
            "--- STEP 3: IF INTENT IS 'generate_image' ---\n"
            "- Set 'intent' to 'generate_image'.\n"
            "- MULTI-TURN CONTINUITY & CONTEXT PRESERVATION:\n"
            "  * If previous designs or prompts exist in this chat (e.g. previous artwork was a tiger face), YOU MUST MAINTAIN "
            "the core subject and visual style across turns!\n"
            "  * If the user asks for an adjustment (e.g. 'shift that tiger bit left side so I can see right side of the tiger also', "
            "'only want face', 'change color to emerald green'), DO NOT switch to a different subject or generate a full body! "
            "Keep the subject as a close-up TIGER FACE ONLY, adjusting only the perspective/angle/attributes requested.\n"
            "  * Give the highest weight to the user's latest instruction.\n"
            "- BACKGROUND CONTROL:\n"
            "  * By default, designs are isolated transparent stickers for t-shirt printing.\n"
            "  * BUT IF THE USER EXPLICITLY REQUESTS A BACKGROUND (e.g. 'proper sea background', 'with sunset background', 'beach landscape', 'scenery', 'not a sticker'), "
            "DO NOT specify 'transparent background' or 'isolated cutout'! Instead, describe the full scene and environment requested.\n"
            "- T-SHIRT PRINTING OPTIMIZATION (DTG & DTF):\n"
            "  * When no background is requested: specify 'isolated subject, pure transparent background, sharp vector contour cutout, zero background, "
            "no white square box, no background frame, no t-shirt mockup, no mannequin, vibrant colors, 300 DPI print quality'.\n"
            "  * When background IS requested: specify 'vibrant colors, 300 DPI print quality, high detail apparel graphic, no t-shirt mockup, no mannequin'.\n"
            "- SAFETY & COPYRIGHT TRANSLATION:\n"
            "  * If the user mentions trademarked characters (e.g. 'Spider-Man', 'Mickey', 'Nike'), DO NOT output the trademarked name, "
            "as it will be blocked by safety filters. Translate into an artistic original description "
            "(e.g. 'dynamic comic-book arachnid hero in red and blue webbed suit').\n"
            "- SEARCH & RECOMMENDATION TAGS:\n"
            "  * Generate 3 to 6 concise, lowercase search tags summarizing the subject, theme, style, and visual elements.\n"
            "  * Example: for 'a tiger face with deep colors', tags should be [\"tiger\", \"tiger face\", \"feline\", \"wildlife\", \"vector\"].\n"
            "  * Return them in a 'tags' list of strings in the JSON.\n\n"
            "--- OUTPUT FORMAT ---\n"
            "Respond ONLY with valid JSON in this exact structure:\n"
            "{\n"
            '  "intent": "chat" | "generate_image",\n'
            '  "assistant_reply": "<friendly concise message to user>",\n'
            '  "refined_prompt": "<standalone prompt for FLUX.2 Klein 4B, or empty string if intent is chat>",\n'
            '  "tags": ["tag1", "tag2", "tag3"]\n'
            "}"
        )

        messages = [{"role": "system", "content": system_instruction}]

        # Include prior conversation history for context continuity
        for msg in conversation_history[-8:]:
            role = "user" if msg.role == "user" else "assistant"
            msg_text = msg.content
            if msg.role == "assistant" and msg.generation_metadata and "prompt_used" in msg.generation_metadata:
                msg_text += f"\n[Artwork generated with prompt: {msg.generation_metadata['prompt_used']}]"
            messages.append({"role": role, "content": msg_text})

        # Context details about latest artwork & reference image
        context_notes = []
        if latest_artwork_prompt:
            context_notes.append(f"Most Recent Artwork in Chat: Generated using prompt: \"{latest_artwork_prompt}\"")
        if latest_artwork_url:
            context_notes.append(f"Most Recent Artwork URL: {latest_artwork_url}")
        if reference_image_url:
            context_notes.append(f"User Attached Reference Image: {reference_image_url}")

        current_content = f"Latest User Request: {user_prompt}"
        if context_notes:
            current_content = "\n".join(context_notes) + "\n\n" + current_content

        messages.append({"role": "user", "content": current_content})

        payload = {
            "messages": messages,
            "max_tokens": 1500,
            "temperature": 0.7,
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
        refined_prompt = user_prompt
        tags = []

        if raw_text:
            try:
                clean_text = raw_text.strip()
                if "```json" in clean_text:
                    clean_text = clean_text.split("```json")[1].split("```")[0].strip()
                elif "```" in clean_text:
                    clean_text = clean_text.split("```")[1].split("```")[0].strip()
                parsed = json.loads(clean_text)
                intent = parsed.get("intent", "generate_image")
                assistant_reply = parsed.get("assistant_reply", assistant_reply)
                refined_prompt = parsed.get("refined_prompt", "")
                if isinstance(parsed.get("tags"), list):
                    tags = [str(t).strip().lower() for t in parsed["tags"] if str(t).strip()]
                if intent == "generate_image" and not refined_prompt:
                    refined_prompt = user_prompt
            except Exception as e:
                logger.warning(f"Failed to parse GLM JSON output: {e}. Raw: {raw_text[:100]}")
                # Fallback heuristic for greetings
                greetings = ["hi", "hii", "hiii", "hello", "hey", "what's up", "whats up", "howdy"]
                if user_prompt.lower().strip() in greetings or len(user_prompt.split()) <= 2:
                    intent = "chat"
                    assistant_reply = "Hi there! What kind of custom apparel design would you like to create today?"
                    refined_prompt = ""
                    tags = []
                else:
                    intent = "generate_image"
                    assistant_reply = raw_text
                    refined_prompt = user_prompt
                    tags = [w.strip().lower() for w in user_prompt.split() if len(w) > 2 and w.isalpha()][:5]

        return {
            "intent": intent,
            "refined_prompt": refined_prompt,
            "assistant_reply": assistant_reply,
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

        # Optimized prompt depending on whether user requested an environmental background
        if allow_background:
            apparel_prompt = (
                f"{prompt}, high quality detailed apparel graphic with complete scene background, "
                f"vibrant saturated colors, 300 DPI, no t-shirt mockup, no mannequin"
            )
        else:
            apparel_prompt = (
                f"{prompt}, professional t-shirt graphic design, isolated on pure transparent background, "
                f"sharp clean vector cutout contour, vibrant saturated ink colors, "
                f"suitable for DTG (Direct-to-Garment) and DTF (Direct-to-Film) printing, 300 DPI, "
                f"zero background elements, no white square backdrop, no background box, no t-shirt mockup, no mannequin"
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
