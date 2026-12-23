"""
Regression tests for AI Studio fixes:
  - Assistant reply never leaks internal '[Artwork generated with prompt: ...]' debug strings
  - Diffusion prompts strip negative 'no t-shirt mockup' / 'no mannequin' triggers
  - Border flood-fill transparency keeps inner white artwork details opaque
  - Multi-turn JSON fallback preserves prior artwork context
  - Two-stage NDJSON stream emits 'thinking' only for chat and shifts to 'generating_image' for image turns
"""

import io
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from PIL import Image, ImageDraw
from rest_framework.test import APIClient

from apps.ai_studio.adapters import (
    CloudflareImageAdapter,
    CloudflareTextAdapter,
    _clean_assistant_reply,
    _sanitize_diffusion_prompt,
    process_transparency_fast,
)
from apps.ai_studio.models import AIConversation, AIMessage

User = get_user_model()


class AIPipelineFixTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="aiuser@example.com",
            password="Password123!",
            first_name="Asha",
            last_name="Rao",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.conv = AIConversation.objects.create(user=self.user, title="Beach Art")

    def test_sanitize_prompt_and_clean_reply(self):
        dirty = "I'll generate that now.\n[Artwork generated with prompt: sunset beach scene]"
        self.assertEqual(_clean_assistant_reply(dirty), "I'll generate that now.")

        raw_prompt = "boy and mother on beach, no t-shirt mockup, no mannequin, vibrant colors"
        clean_prompt = _sanitize_diffusion_prompt(raw_prompt)
        self.assertNotIn("t-shirt", clean_prompt.lower())
        self.assertNotIn("mockup", clean_prompt.lower())
        self.assertNotIn("mannequin", clean_prompt.lower())
        self.assertIn("boy and mother on beach", clean_prompt.lower())

    def test_floodfill_transparency_preserves_inner_white(self):
        # 64x64 white backdrop with dark ring containing pure white center highlight
        img = Image.new("RGBA", (64, 64), (255, 255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([12, 12, 51, 51], fill=(20, 40, 120, 255))
        draw.rectangle([24, 24, 39, 39], fill=(255, 255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        out_bytes = process_transparency_fast(buf.getvalue(), allow_background=False)
        out = Image.open(io.BytesIO(out_bytes)).convert("RGBA")
        # Outer white border is transparent
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        # Inner white detail inside closed dark border remains 100% opaque
        self.assertEqual(out.getpixel((30, 30))[3], 255)

    @patch.object(CloudflareTextAdapter, "is_configured", return_value=True)
    @patch("apps.ai_studio.adapters.requests.post")
    def test_glm_messy_output_preserves_previous_context_without_leaking_bracket(self, mock_post, _cfg):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            "success": True,
            "result": {
                "response": (
                    "I'll convert the moody beach scene into an isolated PNG.\n"
                    "[Artwork generated with prompt: moody boy and mother on sandy beach, no t-shirt mockup]"
                )
            },
        }
        adapter = CloudflareTextAdapter()
        res = adapter.prepare_design_prompt(
            user_prompt="fine now can make it as png type?",
            conversation_history=[],
            latest_artwork_prompt="moody illustration of boy and mother on sandy beach",
        )
        self.assertEqual(res["intent"], "generate_image")
        self.assertNotIn("[Artwork generated with prompt", res["assistant_reply"])
        self.assertIn("moody boy and mother", res["refined_prompt"].lower())
        self.assertNotIn("t-shirt", res["refined_prompt"].lower())

    @patch("apps.ai_studio.services.pipeline.execute_text_generation")
    @patch("apps.ai_studio.services.pipeline.execute_image_generation")
    def test_stream_stages_chat_vs_generate_image(self, mock_img_gen, mock_text_gen):
        # 1. Chat turn -> only 'thinking' stage, never 'generating_image', 0 tokens used
        mock_text_gen.return_value = {
            "intent": "chat",
            "assistant_reply": "We offer DTF printing on 5 t-shirt styles in S to XXL.",
            "refined_prompt": "",
            "tags": [],
            "provider": "cloudflare",
            "model": "glm-4.7-flash",
        }
        resp = self.client.post(
            f"/api/v1/ai-studio/chats/{self.conv.id}/send-stream/",
            {"prompt": "what styles and sizes do you support?"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        events = [json.loads(line) for line in b"".join(resp.streaming_content).decode().splitlines() if line.strip()]
        stages = [e["stage"] for e in events if e["type"] == "stage"]
        self.assertEqual(stages, ["thinking"])
        self.assertEqual(events[-1]["type"], "complete")
        self.assertIsNone(events[-1]["artwork"])
        mock_img_gen.assert_not_called()

        # 2. Design generation turn -> emits 'thinking' THEN 'generating_image' -> 'complete'
        png_buf = io.BytesIO()
        Image.new("RGBA", (64, 64), (240, 80, 20, 255)).save(png_buf, format="PNG")
        mock_text_gen.return_value = {
            "intent": "generate_image",
            "assistant_reply": "Here is your beach sunset illustration!",
            "refined_prompt": "boy and mother sitting on sandy beach at sunset",
            "tags": ["beach", "sunset"],
            "provider": "cloudflare",
            "model": "glm-4.7-flash",
        }
        mock_img_gen.return_value = {
            "image_bytes": png_buf.getvalue(),
            "provider": "cloudflare",
            "model": "flux-2-klein-4b",
            "width": 1024,
            "height": 1024,
        }
        with patch("apps.ai_studio.services.upload_generated_artwork", return_value="https://example-s3.amazonaws.com/uploads/ai/art.png"):
            resp2 = self.client.post(
                f"/api/v1/ai-studio/chats/{self.conv.id}/send-stream/",
                {"prompt": "draw boy and mom sitting on beach"},
                format="json",
            )
            events2 = [json.loads(line) for line in b"".join(resp2.streaming_content).decode().splitlines() if line.strip()]
        stages2 = [e["stage"] for e in events2 if e["type"] == "stage"]
        self.assertEqual(stages2, ["thinking", "generating_image"])
        self.assertEqual(events2[-1]["type"], "complete")
        self.assertIsNotNone(events2[-1]["artwork"])
        self.assertEqual(events2[-1]["tokens_remaining"], 4)
