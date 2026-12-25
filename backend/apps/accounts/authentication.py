"""
Custom JWT authentication that reads tokens from httpOnly cookies
instead of the Authorization header.

This is the core of our cookie-based JWT auth strategy. The access token
is read from a cookie set by the login/refresh endpoints, making it
immune to XSS attacks (JavaScript cannot access httpOnly cookies).
"""

from django.conf import settings
from rest_framework_simplejwt.authentication import JWTAuthentication


class CookieJWTAuthentication(JWTAuthentication):
    """
    JWT authentication backend that reads the access token from an
    httpOnly cookie instead of the Authorization header.

    Falls back to header-based auth if no cookie is found, allowing
    both cookie-based (browser) and header-based (API client) access.
    """

    def authenticate(self, request):
        """
        Attempt to authenticate using the access token cookie or Authorization
        Bearer header (supporting cross-origin deployments where third-party
        cookies may be blocked by browsers like Safari or Chrome Incognito).

        Returns:
            A (user, validated_token) tuple if authentication succeeds.
            None if neither cookie nor header token is present.
        """
        cookie_name = settings.SIMPLE_JWT.get("AUTH_COOKIE", "access_token")
        raw_token = request.COOKIES.get(cookie_name)
        has_auth_header = bool(self.get_header(request))

        # Prefer explicit Authorization Bearer header when provided so a freshly
        # refreshed token is never shadowed by a stale/blocked cookie.
        if has_auth_header:
            header_auth = super().authenticate(request)
            if header_auth is not None:
                return header_auth

        if raw_token is None:
            return None

        validated_token = self.get_validated_token(raw_token)
        return self.get_user(validated_token), validated_token
