"""
Phase 2 tests for strict Auth Gate & Persistent Saved Designs.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.catalog.models import Category, CategoryPlacementConfig
from apps.designer.models import DesignSession
from apps.products.models import Color, Size

User = get_user_model()


class Phase2DesignerTests(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(
            email="alice@example.com",
            password="Password123!",
            first_name="Alice",
            last_name="A",
        )
        self.user_b = User.objects.create_user(
            email="bob@example.com",
            password="Password123!",
            first_name="Bob",
            last_name="B",
        )
        self.color_bk = Color.objects.create(name="Black", hex_code="#151515")
        self.size_m = Size.objects.create(name="M", sort_order=2)
        self.category = Category.objects.create(
            name="Classic Crew Tee",
            slug="classic-crew-tee",
            sku_prefix="MRnHs",
            base_price=599,
            default_color=self.color_bk,
        )
        self.category.colors.add(self.color_bk)
        self.category.sizes.add(self.size_m)
        CategoryPlacementConfig.objects.create(category=self.category, placement="fr", is_enabled=True)
        CategoryPlacementConfig.objects.create(category=self.category, placement="bk", is_enabled=True)

        self.client_anon = APIClient()
        self.client_a = APIClient()
        self.client_a.force_authenticate(user=self.user_a)
        self.client_b = APIClient()
        self.client_b.force_authenticate(user=self.user_b)

    def test_unauthenticated_requests_rejected_401(self):
        res_list = self.client_anon.get("/api/v1/designer/sessions/")
        res_create = self.client_anon.post("/api/v1/designer/sessions/", {"category_slug": "classic-crew-tee"})
        res_upload = self.client_anon.post("/api/v1/designer/assets/upload/")
        res_order = self.client_anon.post("/api/v1/fulfillment/submit-design-order/", {})

        self.assertEqual(res_list.status_code, 401)
        self.assertEqual(res_create.status_code, 401)
        self.assertEqual(res_upload.status_code, 401)
        self.assertEqual(res_order.status_code, 401)

    def test_ownership_enforcement_returns_403_for_other_user(self):
        create_res = self.client_a.post(
            "/api/v1/designer/sessions/",
            {"category_slug": "classic-crew-tee"},
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        session_id = create_res.json()["data"]["id"]

        self.assertEqual(self.client_b.get(f"/api/v1/designer/sessions/{session_id}/").status_code, 403)
        self.assertEqual(
            self.client_b.post(f"/api/v1/designer/sessions/{session_id}/save/", {}, format="json").status_code,
            403,
        )
        self.assertEqual(self.client_b.delete(f"/api/v1/designer/sessions/{session_id}/").status_code, 403)

    def test_draft_not_listed_until_saved_and_rehydrates_completely(self):
        # Creating a draft sets is_saved=False so Saved Designs list remains clean
        create_res = self.client_a.post(
            "/api/v1/designer/sessions/",
            {"category_slug": "classic-crew-tee"},
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        session_id = create_res.json()["data"]["id"]

        saved_list_before = self.client_a.get("/api/v1/designer/sessions/")
        self.assertEqual(saved_list_before.status_code, 200)
        self.assertEqual(saved_list_before.json()["data"]["count"], 0)

        # Save multi-placement state with editable title and thumbnail
        save_payload = {
            "title": "My Streetwear Drop",
            "preview_thumbnail_url": "https://res.cloudinary.com/demo/image/upload/thumb.png",
            "selected_color": self.color_bk.id,
            "selected_size": self.size_m.id,
            "placements": [
                {
                    "placement": "fr",
                    "has_artwork": True,
                    "canvas_json": {
                        "objects": [
                            {
                                "type": "image",
                                "src": "https://res.cloudinary.com/demo/image/upload/art_fr.png",
                                "left": 180,
                                "top": 140,
                                "scaleX": 0.5,
                                "scaleY": 0.5,
                                "angle": 15,
                                "flipX": False,
                                "flipY": False,
                            }
                        ]
                    },
                    "width_inches": "8.50",
                    "height_inches": "10.20",
                    "dpi": 300,
                    "rotation_angle": 15.0,
                    "quality_rating": "Excellent",
                },
                {
                    "placement": "bk",
                    "has_artwork": True,
                    "canvas_json": {
                        "objects": [
                            {
                                "type": "image",
                                "src": "https://res.cloudinary.com/demo/image/upload/art_bk.png",
                                "left": 190,
                                "top": 150,
                                "scaleX": 0.4,
                                "scaleY": 0.4,
                            }
                        ]
                    },
                    "width_inches": "6.00",
                    "height_inches": "6.00",
                    "dpi": 280,
                    "quality_rating": "Good",
                },
            ],
        }

        save_res = self.client_a.post(
            f"/api/v1/designer/sessions/{session_id}/save/",
            save_payload,
            format="json",
        )
        self.assertEqual(save_res.status_code, 200)

        # Now listed in Your Saved Designs
        saved_list_after = self.client_a.get("/api/v1/designer/sessions/")
        self.assertEqual(saved_list_after.json()["data"]["count"], 1)
        self.assertEqual(saved_list_after.json()["data"]["results"][0]["title"], "My Streetwear Drop")
        self.assertEqual(
            saved_list_after.json()["data"]["results"][0]["preview_thumbnail_url"],
            "https://res.cloudinary.com/demo/image/upload/thumb.png",
        )

        # Re-hydrate detail endpoint restores full state
        detail_res = self.client_a.get(f"/api/v1/designer/sessions/{session_id}/")
        self.assertEqual(detail_res.status_code, 200)
        detail = detail_res.json()["data"]
        self.assertTrue(detail["is_saved"])
        placements_by_code = {p["placement"]: p for p in detail["placements"]}
        self.assertEqual(placements_by_code["fr"]["dpi"], 300)
        self.assertEqual(float(placements_by_code["fr"]["width_inches"]), 8.5)
        self.assertEqual(
            placements_by_code["bk"]["canvas_json"]["objects"][0]["src"],
            "https://res.cloudinary.com/demo/image/upload/art_bk.png",
        )

        # Delete saved design
        del_res = self.client_a.delete(f"/api/v1/designer/sessions/{session_id}/")
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(DesignSession.objects.filter(id=session_id).exists())

    def test_ephemeral_blob_urls_rejected_on_save(self):
        create_res = self.client_a.post(
            "/api/v1/designer/sessions/",
            {"category_slug": "classic-crew-tee"},
            format="json",
        )
        session_id = create_res.json()["data"]["id"]

        bad_payload = {
            "placements": [
                {
                    "placement": "fr",
                    "has_artwork": True,
                    "canvas_json": {
                        "objects": [{"type": "image", "src": "blob:http://localhost:3000/1234-5678"}]
                    },
                }
            ]
        }
        res = self.client_a.post(
            f"/api/v1/designer/sessions/{session_id}/save/",
            bad_payload,
            format="json",
        )
        self.assertEqual(res.status_code, 400)
