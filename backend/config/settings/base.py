"""
Django base settings for CustomCollection project.

Common settings shared across all environments.
"""

from datetime import timedelta
from pathlib import Path

from decouple import config

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# SECURITY
SECRET_KEY = config("DJANGO_SECRET_KEY")

# Application definition
DJANGO_APPS = [
    "unfold",
    "unfold.contrib.filters",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
]

LOCAL_APPS = [
    "apps.common",
    "apps.accounts",
    "apps.products",
    "apps.collections",
    "apps.tags",
    "apps.cart",
    "apps.orders",
    "apps.payments",
    "apps.reviews",
    "apps.wishlist",
    "apps.cms",
    # CustomCollection Design Engine
    "apps.catalog",
    "apps.pricing",
    "apps.designer",
    "apps.ai_studio",
    "apps.fulfillment",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# Custom user model
AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.common.middleware.RequestLoggingMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.cms.context_processors.site_config_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database
_raw_db_url = config("DATABASE_URL", default="").strip()
if _raw_db_url:
    import dj_database_url

    # Strip surrounding quotes if present
    if (_raw_db_url.startswith('"') and _raw_db_url.endswith('"')) or (
        _raw_db_url.startswith("'") and _raw_db_url.endswith("'")
    ):
        _raw_db_url = _raw_db_url[1:-1].strip()

    # Strip leading 'psql ' if user copied psql CLI command by mistake
    if _raw_db_url.startswith("psql "):
        _raw_db_url = _raw_db_url[5:].strip().strip("'\"")

    db_config = dj_database_url.parse(
        _raw_db_url,
        conn_max_age=600,
        conn_health_checks=True,
        ssl_require=True,
    )
    if not db_config.get("ENGINE"):
        db_config["ENGINE"] = "django.db.backends.postgresql"

    DATABASES = {"default": db_config}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": config("DB_NAME", default="brand_core"),
            "USER": config("DB_USER", default="postgres"),
            "PASSWORD": config("DB_PASSWORD", default="postgres"),
            "HOST": config("DB_HOST", default="localhost"),
            "PORT": config("DB_PORT", default="5432"),
        }
    }

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"

# Media files
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Default primary key field type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Allow Django Admin inlines with large SKU matrices (e.g., 170+ ProviderProductMapping rows)
DATA_UPLOAD_MAX_NUMBER_FIELDS = config("DATA_UPLOAD_MAX_NUMBER_FIELDS", default=10000, cast=int)

# Django REST Framework
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "apps.accounts.authentication.CookieJWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticatedOrReadOnly",),
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.StandardPagination",
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_RENDERER_CLASSES": ("apps.common.renderers.ApiRenderer",),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.common.exceptions.custom_exception_handler",
}

# Simple JWT — httpOnly cookie-based auth
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "AUTH_COOKIE": "access_token",
    "AUTH_COOKIE_REFRESH": "refresh_token",
    "AUTH_COOKIE_HTTP_ONLY": True,
    "AUTH_COOKIE_SECURE": config("JWT_COOKIE_SECURE", default=False, cast=bool),
    "AUTH_COOKIE_SAMESITE": "Lax",
    "AUTH_COOKIE_PATH": "/",
    "AUTH_COOKIE_DOMAIN": config("JWT_COOKIE_DOMAIN", default=None),
}

# AWS S3 Storage (Media & Print Assets)
AWS_ACCESS_KEY_ID = config("AWS_ACCESS_KEY_ID", default="")
AWS_SECRET_ACCESS_KEY = config("AWS_SECRET_ACCESS_KEY", default="")
AWS_STORAGE_BUCKET_NAME = config("AWS_STORAGE_BUCKET_NAME", default="")
AWS_S3_REGION_NAME = config("AWS_S3_REGION_NAME", default="ap-south-1")

# Email (base — overridden per environment)
EMAIL_HOST = config("EMAIL_HOST", default="smtp.gmail.com")
EMAIL_PORT = config("EMAIL_PORT", default=587, cast=int)
EMAIL_HOST_USER = config("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default=True, cast=bool)
EMAIL_USE_SSL = config("EMAIL_USE_SSL", default=False, cast=bool)
EMAIL_TIMEOUT = config("EMAIL_TIMEOUT", default=10, cast=int)
BREVO_API_KEY = config("BREVO_API_KEY", default="")
RESEND_API_KEY = config("RESEND_API_KEY", default="")

_mail_user = config("EMAIL_HOST_USER", default="")
DEFAULT_FROM_EMAIL = config(
    "DEFAULT_FROM_EMAIL",
    default=f"CustomCollection <{_mail_user}>" if _mail_user else "CustomCollection <noreply@customcollection.com>",
)
ACCOUNT_EMAIL_VERIFICATION_REQUIRED = config("ACCOUNT_EMAIL_VERIFICATION_REQUIRED", default=True, cast=bool)

# CORS (base — overridden per environment)
CORS_ALLOW_CREDENTIALS = True

# drf-spectacular
SPECTACULAR_SETTINGS = {
    "TITLE": "CustomCollection API",
    "DESCRIPTION": "API for the CustomCollection print-on-demand e-commerce platform.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v1/",
    "COMPONENT_SPLIT_REQUEST": True,
}

# Logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
        "simple": {
            "format": "{levelname} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": config("DJANGO_LOG_LEVEL", default="INFO"),
            "propagate": False,
        },
        "apps": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
    },
}

# Frontend URL (used in email templates for verification/reset links)
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:3000")
BACKEND_URL = config("BACKEND_URL", default="http://localhost:8000")
LOGIN_REDIRECT_URL = "/admin/"

# Razorpay
RAZORPAY_KEY_ID = config("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = config("RAZORPAY_KEY_SECRET", default="")

# Qikink Fulfillment (Switch cleanly via QIKINK_SANDBOX_MODE=True/False in .env)
_qikink_sandbox_env = config("QIKINK_SANDBOX_MODE", default="").strip()
_qikink_base_url_env = config("QIKINK_BASE_URL", default="").strip().rstrip("/")
if _qikink_sandbox_env != "":
    QIKINK_SANDBOX_MODE = _qikink_sandbox_env.lower() in ("1", "true", "yes", "on")
    QIKINK_BASE_URL = (
        "https://sandbox.qikink.com" if QIKINK_SANDBOX_MODE else "https://api.qikink.com"
    )
elif _qikink_base_url_env:
    QIKINK_BASE_URL = _qikink_base_url_env
    QIKINK_SANDBOX_MODE = "sandbox" in QIKINK_BASE_URL.lower()
else:
    QIKINK_SANDBOX_MODE = True
    QIKINK_BASE_URL = "https://sandbox.qikink.com"

QIKINK_CLIENT_ID = config("QIKINK_CLIENT_ID", default="")
QIKINK_CLIENT_SECRET = config("QIKINK_CLIENT_SECRET", default="")
QIKINK_SANDBOX_SECRET = config("QIKINK_SANDBOX_SECRET", default="")

# Bound concurrent 300 DPI print exports per worker (raise to 2-3 on >=2GB containers)
MAX_CONCURRENT_PRINT_EXPORTS = config("MAX_CONCURRENT_PRINT_EXPORTS", default=1, cast=int)

# Django Unfold Admin Portal Configuration
from django.urls import reverse_lazy

UNFOLD = {
    "SITE_TITLE": "CustomCollection Admin",
    "SITE_HEADER": "CustomCollection",
    "SITE_SUBHEADER": "POD Operations & Qikink Review",
    "SITE_SYMBOL": "apparel",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "DASHBOARD_CALLBACK": "apps.orders.dashboard.dashboard_callback",
    "THEME": None,  # Allow Light / Dark switcher cleanly
    "COLORS": {
        "primary": {
            "50": "250 247 240",
            "100": "244 236 218",
            "200": "232 214 176",
            "300": "218 190 135",
            "400": "201 169 110",
            "500": "184 149 79",
            "600": "154 120 55",
            "700": "124 94 42",
            "800": "98 74 35",
            "900": "78 59 29",
            "950": "45 33 14",
        },
    },
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": True,
        "navigation": [
            {
                "title": "Operations",
                "separator": True,
                "items": [
                    {
                        "title": "Dashboard",
                        "icon": "dashboard",
                        "link": reverse_lazy("admin:index"),
                    },
                    {
                        "title": "Orders (Review Queue)",
                        "icon": "shopping_bag",
                        "link": reverse_lazy("admin:orders_order_changelist"),
                        "badge": "apps.orders.dashboard.pending_review_badge",
                    },
                    {
                        "title": "Qikink Fulfillment",
                        "icon": "local_shipping",
                        "link": reverse_lazy("admin:fulfillment_fulfillmentorder_changelist"),
                    },
                    {
                        "title": "Refunds",
                        "icon": "currency_rupee",
                        "link": reverse_lazy("admin:payments_refund_changelist"),
                    },
                    {
                        "title": "Payments",
                        "icon": "payments",
                        "link": reverse_lazy("admin:payments_payment_changelist"),
                    },
                ],
            },
            {
                "title": "Qikink Pricing & Catalog",
                "separator": True,
                "items": [
                    {
                        "title": "Categories & Margins",
                        "icon": "checkroom",
                        "link": reverse_lazy("admin:catalog_category_changelist"),
                    },
                    {
                        "title": "Print Methods",
                        "icon": "print",
                        "link": reverse_lazy("admin:catalog_printingmethod_changelist"),
                    },
                    {
                        "title": "Shipping & COD Fees",
                        "icon": "tune",
                        "link": reverse_lazy("admin:pricing_sitepricingconfig_changelist"),
                    },
                    {
                        "title": "Placement Zones",
                        "icon": "crop_free",
                        "link": reverse_lazy("admin:catalog_categoryplacementconfig_changelist"),
                    },
                    {
                        "title": "Qikink SKU Mappings",
                        "icon": "qr_code_2",
                        "link": reverse_lazy("admin:catalog_providerproductmapping_changelist"),
                    },
                ],
            },
            {
                "title": "Design & AI Studio",
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": "Saved Designs",
                        "icon": "brush",
                        "link": reverse_lazy("admin:designer_designsession_changelist"),
                    },
                    {
                        "title": "AI Conversations",
                        "icon": "auto_awesome",
                        "link": reverse_lazy("admin:ai_studio_aiconversation_changelist"),
                    },
                    {
                        "title": "AI Token Accounts",
                        "icon": "toll",
                        "link": reverse_lazy("admin:ai_studio_usertokenaccount_changelist"),
                    },
                    {
                        "title": "Token Packages",
                        "icon": "package_2",
                        "link": reverse_lazy("admin:ai_studio_tokenpackage_changelist"),
                    },
                ],
            },
        ],
    },
}
