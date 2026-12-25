"""
Tests for dual-mode JWT authentication (httpOnly cookies + Authorization Bearer fallback)
ensuring cross-origin frontend/backend deployments work even when browsers block 3rd-party cookies.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

User = get_user_model()


class CrossDomainAuthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="crossdomain@example.com",
            password="Password123!",
            first_name="Maya",
            last_name="Nair",
            is_email_verified=True,
        )
        self.client = APIClient()

    def test_login_returns_tokens_and_works_without_cookies_via_bearer_and_refresh_body(self):
        # 1. Login returns httpOnly cookies AND tokens in JSON for Bearer fallback
        login_res = self.client.post(
            "/api/v1/accounts/auth/login/",
            {"email": "crossdomain@example.com", "password": "Password123!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        tokens = login_res.json()["data"]["tokens"]
        self.assertIn("access", tokens)
        self.assertIn("refresh", tokens)
        self.assertIn("access_token", login_res.cookies)

        # 2. Simulate browser dropping 3rd-party cookies (clear cookies, use Bearer header only)
        anon_client = APIClient()
        anon_client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        prof_res = anon_client.get("/api/v1/accounts/profile/")
        self.assertEqual(prof_res.status_code, 200)
        self.assertEqual(prof_res.json()["data"]["user"]["email"], "crossdomain@example.com")

        # 3. Refresh token via JSON body when refresh_token cookie is absent
        refresh_client = APIClient()
        ref_res = refresh_client.post(
            "/api/v1/accounts/auth/token/refresh/",
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(ref_res.status_code, 200)
        new_tokens = ref_res.json()["data"]["tokens"]
        self.assertIn("access", new_tokens)
        self.assertIn("refresh", new_tokens)

        # 4. New Bearer token wins even if an invalid/stale access_token cookie is present
        anon_client.cookies["access_token"] = "stale.invalid.jwt"
        anon_client.credentials(HTTP_AUTHORIZATION=f"Bearer {new_tokens['access']}")
        prof_res2 = anon_client.get("/api/v1/accounts/profile/")
        self.assertEqual(prof_res2.status_code, 200)
