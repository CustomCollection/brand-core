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
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)


# ==============================================================================
# TEXT-TO-TEXT LLM ADAPTERS
# ==============================================================================

class BaseTextAdapter:
    """Base interface for conversational design prompt planners."""

    def prepare_design_prompt(self, user_prompt, conversation_history, reference_image_url=None):
        """
        Returns a dict:
        {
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
    Provides conversational fashion design guidance and prompt engineering.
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

    def prepare_design_prompt(self, user_prompt, conversation_history, reference_image_url=None):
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
            "You are an expert fashion graphic designer and creative director for CustomCollection. "
            "A user will give you an apparel design idea. You must converse naturally, give helpful design advice, "
            "and craft a high-detail, print-ready image generation prompt optimized for t-shirt graphics "
            "(clean borders, vibrant, isolated transparent/solid background, no t-shirt mockup in the art itself). "
            "Respond in JSON format: "
            '{"assistant_reply": "<friendly concise advice for user>", "refined_prompt": "<isolated t-shirt graphic prompt>"}'
        )

        messages = [{"role": "system", "content": system_instruction}]
        for msg in conversation_history[-6:]:
            role = "user" if msg.role == "user" else "assistant"
            messages.append({"role": role, "content": msg.content})

        current_content = f"User Request: {user_prompt}"
        if reference_image_url:
            current_content += f"\n[User provided 1 style reference image: {reference_image_url}]"

        messages.append({"role": "user", "content": current_content})

        payload = {
            "messages": messages,
            "max_tokens": 1024,
            "temperature": 0.7,
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        if not data.get("success", True) and "errors" in data and data["errors"]:
            raise RuntimeError(f"Cloudflare Workers AI error: {data['errors']}")

        raw_text = ""
        if "result" in data and isinstance(data["result"], dict):
            raw_text = data["result"].get("response", "")
        elif "choices" in data and data["choices"]:
            raw_text = data["choices"][0].get("message", {}).get("content", "")

        assistant_reply = "Here is your custom design artwork!"
        refined_prompt = user_prompt

        if raw_text:
            try:
                clean_text = raw_text.strip()
                if "```json" in clean_text:
                    clean_text = clean_text.split("```json")[1].split("```")[0].strip()
                elif "```" in clean_text:
                    clean_text = clean_text.split("```")[1].split("```")[0].strip()
                parsed = json.loads(clean_text)
                assistant_reply = parsed.get("assistant_reply", assistant_reply)
                refined_prompt = parsed.get("refined_prompt", refined_prompt)
            except Exception:
                assistant_reply = raw_text
                refined_prompt = user_prompt

        return {
            "refined_prompt": refined_prompt,
            "assistant_reply": assistant_reply,
            "provider": "cloudflare",
            "model": self.model,
        }


class GeminiTextAdapter(BaseTextAdapter):
    """Google Gemini API adapter for prompt engineering and conversational assistance."""

    def __init__(self):
        self.api_key = config("GEMINI_API_KEY", default="").strip()
        self.model = config("GEMINI_TEXT_MODEL", default="gemini-1.5-flash").strip()

    def is_configured(self):
        return bool(self.api_key)

    def prepare_design_prompt(self, user_prompt, conversation_history, reference_image_url=None):
        if not self.is_configured():
            raise ValueError("GEMINI_API_KEY is not configured.")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"

        system_instruction = (
            "You are an expert fashion graphic designer and creative director for CustomCollection. "
            "A user will give you an apparel design idea. You must converse naturally, give helpful design advice, "
            "and craft a high-detail, print-ready image generation prompt optimized for t-shirt graphics "
            "(clean borders, vibrant, isolated background, no apparel mockups in the design itself). "
            "Respond in JSON format: "
            '{"assistant_reply": "<friendly concise advice for user>", "refined_prompt": "<isolated t-shirt graphic prompt>"}'
        )

        contents = []
        for msg in conversation_history[-6:]:
            role = "user" if msg.role == "user" else "model"
            contents.append({"role": role, "parts": [{"text": msg.content}]})

        current_text = f"User Request: {user_prompt}"
        if reference_image_url:
            current_text += f"\n[User provided 1 reference image to guide style: {reference_image_url}]"

        contents.append({"role": "user", "parts": [{"text": current_text}]})

        payload = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "generationConfig": {
                "temperature": 0.7,
                "responseMimeType": "application/json",
            },
        }

        resp = requests.post(url, json=payload, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        text_out = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text_out)

        return {
            "refined_prompt": parsed.get("refined_prompt", user_prompt),
            "assistant_reply": parsed.get("assistant_reply", "Here is your custom design artwork!"),
            "provider": "gemini",
            "model": self.model,
        }


class OpenAITextAdapter(BaseTextAdapter):
    """OpenAI GPT adapter for prompt engineering."""

    def __init__(self):
        self.api_key = config("OPENAI_API_KEY", default="").strip()
        self.model = config("OPENAI_TEXT_MODEL", default="gpt-4o-mini").strip()

    def is_configured(self):
        return bool(self.api_key)

    def prepare_design_prompt(self, user_prompt, conversation_history, reference_image_url=None):
        if not self.is_configured():
            if config("DJANGO_DEBUG", default=False, cast=bool) or config("DJANGO_ENV", default="development") == "development":
                logger.info("OPENAI_API_KEY not configured. Using development mock text adapter.")
                return MockDevTextAdapter().prepare_design_prompt(user_prompt, conversation_history, reference_image_url)
            raise ValueError("OPENAI_API_KEY is not configured in .env. Please provide your OpenAI API key.")

        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        system_msg = {
            "role": "system",
            "content": (
                "You are an expert fashion graphic designer. "
                "Respond with valid JSON: "
                '{"assistant_reply": "<brief user guidance>", "refined_prompt": "<detailed t-shirt graphic prompt on clean background>"}'
            ),
        }

        messages = [system_msg]
        for msg in conversation_history[-6:]:
            role = "user" if msg.role == "user" else "assistant"
            messages.append({"role": role, "content": msg.content})

        user_content = user_prompt
        if reference_image_url:
            user_content += f"\n[Style reference provided: {reference_image_url}]"

        messages.append({"role": "user", "content": user_content})

        payload = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0.7,
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        text_out = data["choices"][0]["message"]["content"]
        parsed = json.loads(text_out)

        return {
            "refined_prompt": parsed.get("refined_prompt", user_prompt),
            "assistant_reply": parsed.get("assistant_reply", "I created this design based on your concept!"),
            "provider": "openai",
            "model": self.model,
        }


class AnthropicTextAdapter(BaseTextAdapter):
    """Anthropic Claude adapter for prompt engineering."""

    def __init__(self):
        self.api_key = config("ANTHROPIC_API_KEY", default="").strip()
        self.model = config("ANTHROPIC_TEXT_MODEL", default="claude-3-5-sonnet-20241022").strip()

    def is_configured(self):
        return bool(self.api_key)

    def prepare_design_prompt(self, user_prompt, conversation_history, reference_image_url=None):
        if not self.is_configured():
            raise ValueError("ANTHROPIC_API_KEY is not configured.")

        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

        system_prompt = (
            "You are an apparel graphic designer. Respond ONLY with valid JSON: "
            '{"assistant_reply": "<brief guidance>", "refined_prompt": "<t-shirt graphic prompt>"}'
        )

        messages = []
        for msg in conversation_history[-6:]:
            messages.append({"role": msg.role, "content": msg.content})

        messages.append({"role": "user", "content": user_prompt})

        payload = {
            "model": self.model,
            "max_tokens": 1000,
            "system": system_prompt,
            "messages": messages,
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        text_out = data["content"][0]["text"]
        parsed = json.loads(text_out)

        return {
            "refined_prompt": parsed.get("refined_prompt", user_prompt),
            "assistant_reply": parsed.get("assistant_reply", "Artwork designed!"),
            "provider": "anthropic",
            "model": self.model,
        }


class MockDevTextAdapter(BaseTextAdapter):
    """
    Intelligent development fallback when no third-party LLM keys are supplied.
    Ensures developer/staging flows work seamlessly with polished responses.
    """

    def prepare_design_prompt(self, user_prompt, conversation_history, reference_image_url=None):
        style_hints = ["vector graphics", "cyberpunk neon", "minimalist line art", "vintage retro", "bold typography"]
        chosen_style = random.choice(style_hints)

        refined = f"High-contrast apparel graphic: {user_prompt}, styled as {chosen_style}, sharp contours, isolated on transparent background, 300 DPI print quality."
        reply = (
            f"I have crafted a custom design for your concept: \"{user_prompt}\". "
            f"Optimized with {chosen_style} aesthetic for crisp garment printing."
        )

        return {
            "refined_prompt": refined,
            "assistant_reply": reply,
            "provider": "dev_mock",
            "model": "rule-based-v1",
        }


# ==============================================================================
# TEXT-TO-IMAGE DIFFUSION ADAPTERS
# ==============================================================================

class BaseImageAdapter:
    """Base interface for text-to-image artwork generators."""

    def generate_artwork(self, prompt, reference_image_url=None):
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

    def generate_artwork(self, prompt, reference_image_url=None):
        if not self.is_configured():
            if config("DJANGO_DEBUG", default=False, cast=bool) or config("DJANGO_ENV", default="development") == "development":
                logger.info("Cloudflare credentials not configured. Using development mock image adapter.")
                return MockDevImageAdapter().generate_artwork(prompt, reference_image_url)
            raise ValueError("CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN is not configured in .env.")

        url = f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run/{self.model}"
        headers = {
            "Authorization": f"Bearer {self.api_token}",
        }

        # Optimized prompt for clean apparel printing graphics
        apparel_prompt = (
            f"{prompt}, apparel graphic design, clean sharp edges, isolated vector art, "
            f"vibrant colors, 300 DPI print quality, no t-shirt mockup, no mannequin"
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

        if files:
            resp = requests.post(url, headers=headers, data=data, files=files, timeout=60)
        else:
            resp = requests.post(url, headers=headers, data=data, timeout=60)

        resp.raise_for_status()

        # Handle either direct binary image bytes or JSON envelope containing base64 string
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
            image_bytes = base64.b64decode(b64_str)
        else:
            image_bytes = resp.content

        return {
            "image_bytes": image_bytes,
            "provider": "cloudflare",
            "model": self.model,
            "width": 1024,
            "height": 1024,
        }


class OpenAIDallEAdapter(BaseImageAdapter):
    """OpenAI DALL-E 3 image generation adapter."""

    def __init__(self):
        self.api_key = config("OPENAI_API_KEY", default="").strip()
        self.model = config("OPENAI_IMAGE_MODEL", default="dall-e-3").strip()

    def is_configured(self):
        return bool(self.api_key)

    def generate_artwork(self, prompt, reference_image_url=None):
        if not self.is_configured():
            if config("DJANGO_DEBUG", default=False, cast=bool) or config("DJANGO_ENV", default="development") == "development":
                logger.info("OPENAI_API_KEY not configured. Using development mock image adapter.")
                return MockDevImageAdapter().generate_artwork(prompt, reference_image_url)
            raise ValueError("OPENAI_API_KEY is not configured in .env. Please provide your OpenAI API key.")

        url = "https://api.openai.com/v1/images/generations"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.model,
            "prompt": prompt,
            "n": 1,
            "size": "1024x1024",
            "response_format": "b64_json",
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        data = resp.json()

        import base64
        b64_data = data["data"][0]["b64_json"]
        image_bytes = base64.b64decode(b64_data)

        return {
            "image_bytes": image_bytes,
            "provider": "openai",
            "model": self.model,
            "width": 1024,
            "height": 1024,
        }


class StabilityImageAdapter(BaseImageAdapter):
    """Stability AI (SDXL) image generation adapter."""

    def __init__(self):
        self.api_key = config("STABILITY_API_KEY", default="").strip()
        self.model = config("STABILITY_IMAGE_MODEL", default="stable-diffusion-xl-1024-v1-0").strip()

    def is_configured(self):
        return bool(self.api_key)

    def generate_artwork(self, prompt, reference_image_url=None):
        if not self.is_configured():
            raise ValueError("STABILITY_API_KEY is not configured.")

        url = f"https://api.stability.ai/v1/generation/{self.model}/text-to-image"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        payload = {
            "text_prompts": [
                {"text": prompt, "weight": 1.0},
                {"text": "blurry, low quality, photorealistic t-shirt mockup, background", "weight": -0.8},
            ],
            "cfg_scale": 7,
            "height": 1024,
            "width": 1024,
            "samples": 1,
            "steps": 30,
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        data = resp.json()

        import base64
        b64_data = data["artifacts"][0]["base64"]
        image_bytes = base64.b64decode(b64_data)

        return {
            "image_bytes": image_bytes,
            "provider": "stability",
            "model": self.model,
            "width": 1024,
            "height": 1024,
        }


class ReplicateImageAdapter(BaseImageAdapter):
    """Replicate SDXL image generation adapter."""

    def __init__(self):
        self.api_token = config("REPLICATE_API_TOKEN", default="").strip()
        self.model = config("REPLICATE_IMAGE_MODEL", default="stability-ai/sdxl").strip()

    def is_configured(self):
        return bool(self.api_token)

    def generate_artwork(self, prompt, reference_image_url=None):
        if not self.is_configured():
            raise ValueError("REPLICATE_API_TOKEN is not configured.")

        url = "https://api.replicate.com/v1/predictions"
        headers = {
            "Authorization": f"Token {self.api_token}",
            "Content-Type": "application/json",
        }

        payload = {
            "version": "39ed52f2a78e934b3ba6e2a89f5b1c712de7dfea535525255b1aa35c5565e08b",
            "input": {
                "prompt": prompt,
                "width": 1024,
                "height": 1024,
            },
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        # Replicate predictions are async; poll for output
        poll_url = data["urls"]["get"]
        import time
        for _ in range(30):
            time.sleep(2)
            check = requests.get(poll_url, headers=headers, timeout=15).json()
            if check["status"] == "succeeded":
                img_url = check["output"][0]
                img_resp = requests.get(img_url, timeout=30)
                return {
                    "image_bytes": img_resp.content,
                    "provider": "replicate",
                    "model": self.model,
                    "width": 1024,
                    "height": 1024,
                }
            elif check["status"] == "failed":
                raise RuntimeError(f"Replicate generation failed: {check.get('error')}")

        raise TimeoutError("Replicate generation timed out.")


class MockDevImageAdapter(BaseImageAdapter):
    """
    Procedural graphic design renderer using Pillow.
    Ensures that when testing or when API keys are not supplied yet,
    the application returns a high-res (1024x1024) PNG graphic with transparent
    background, rich typography, geometric badge, and artistic palettes.
    """

    def generate_artwork(self, prompt, reference_image_url=None):
        width, height = 1024, 1024
        # Create transparent canvas (RGBA)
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

    def execute_text_generation(self, user_prompt, conversation_history, reference_image_url=None):
        """Prepares design prompt using Cloudflare GLM-4.7-Flash."""
        res = self.text_adapter.prepare_design_prompt(user_prompt, conversation_history, reference_image_url)
        logger.info(f"Text prompt prepared via: {res.get('provider')} ({res.get('model')})")
        return res

    def execute_image_generation(self, prompt, reference_image_url=None):
        """Generates artwork using Cloudflare FLUX.2 Klein 4B."""
        res = self.image_adapter.generate_artwork(prompt, reference_image_url)
        logger.info(f"Artwork generated via: {res.get('provider')} ({res.get('model')})")
        return res
