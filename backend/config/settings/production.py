"""
Production-specific Django settings for CustomCollection.
"""

from decouple import Csv, config

from .base import *  # noqa: F401,F403

# Debug
DEBUG = False

ALLOWED_HOSTS = config(
    "ALLOWED_HOSTS",
    default="localhost,127.0.0.1,.awsapprunner.com",
    cast=Csv(),
)

# CORS — strictly driven by CORS_ALLOWED_ORIGINS environment variable
CORS_ALLOW_ALL_ORIGINS = config("CORS_ALLOW_ALL_ORIGINS", default=False, cast=bool)
CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in config(
        "CORS_ALLOWED_ORIGINS",
        default=config("FRONTEND_URL", default="http://localhost:3000"),
        cast=Csv(),
    )
    if origin.strip()
]

# CSRF — strictly driven by CSRF_TRUSTED_ORIGINS environment variable
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in config(
        "CSRF_TRUSTED_ORIGINS",
        default=config("FRONTEND_URL", default="http://localhost:3000"),
        cast=Csv(),
    )
    if origin.strip()
]

# Email — use Brevo HTTP API (recommended on Render free tier to bypass port blocking), Resend, or SMTP
if config("BREVO_API_KEY", default=""):
    EMAIL_BACKEND = "apps.common.email_backend.BrevoEmailBackend"
elif config("RESEND_API_KEY", default=""):
    EMAIL_BACKEND = "apps.common.email_backend.ResendEmailBackend"
elif config("EMAIL_HOST_USER", default=""):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
else:
    EMAIL_BACKEND = config(
        "EMAIL_BACKEND",
        default="django.core.mail.backends.console.EmailBackend",
    )

# Security settings
SECURE_SSL_REDIRECT = config("SECURE_SSL_REDIRECT", default=True, cast=bool)
SECURE_HSTS_SECONDS = 31536000  # 1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Cross-site cookie configuration (Required when frontend on Vercel and backend on Render)
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_SAMESITE = config("SESSION_COOKIE_SAMESITE", default="None")
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_SAMESITE = config("CSRF_COOKIE_SAMESITE", default="None")

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# JWT cookies — secure in production (SameSite=None for cross-domain cookie delivery)
SIMPLE_JWT = {
    **SIMPLE_JWT,
    "AUTH_COOKIE_SECURE": True,
    "AUTH_COOKIE_SAMESITE": config("JWT_COOKIE_SAMESITE", default="None"),
}
