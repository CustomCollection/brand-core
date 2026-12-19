"""
Views and API endpoints for Catalog & Provider Mapping.
"""

import json
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.generics import ListAPIView, RetrieveAPIView

from .models import Category, CategoryPlacementConfig, PrintingMethod
from .serializers import CategoryDetailSerializer, CategoryListSerializer, PrintingMethodSerializer


class CategoryListView(ListAPIView):
    """List all active customizable garment categories."""

    serializer_class = CategoryListSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        return (
            Category.objects.filter(is_active=True)
            .prefetch_related("colors", "sizes", "printing_methods", "placement_configs")
            .order_by("sort_order", "name")
        )


class CategoryDetailView(RetrieveAPIView):
    """Retrieve full category specifications, allowable colors, sizes, and 6 placement mockups."""

    serializer_class = CategoryDetailSerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"

    def get_queryset(self):
        return Category.objects.filter(is_active=True).prefetch_related(
            "colors", "sizes", "printing_methods", "placement_configs"
        )


class PrintingMethodListView(ListAPIView):
    """List active printing methods supported (DTG, DTF, etc.)."""

    serializer_class = PrintingMethodSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        return PrintingMethod.objects.filter(is_active=True).order_by("sort_order", "name")


class CalibratePlacementView(APIView):
    """
    Dev-only endpoint to persist calibrated normalized printArea {x, y, w, h}
    into both PostgreSQL CategoryPlacementConfig and catalog_config.json.
    """

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        if not settings.DEBUG:
            return Response(
                {"error": "Placement calibrator is only available in development mode."},
                status=status.HTTP_403_FORBIDDEN,
            )

        category_slug = request.data.get("category_slug", "").strip()
        placement_code = request.data.get("placement", "").strip()
        print_area = request.data.get("printArea") or {}
        max_inches = request.data.get("maxInches")

        if not category_slug or not placement_code:
            return Response(
                {"error": "category_slug and placement are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            x = float(print_area["x"])
            y = float(print_area["y"])
            w = float(print_area["w"])
            h = float(print_area["h"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"error": "printArea must contain numeric x, y, w, h values."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            category = Category.objects.get(slug=category_slug)
            cfg = CategoryPlacementConfig.objects.get(category=category, placement=placement_code)
        except (Category.DoesNotExist, CategoryPlacementConfig.DoesNotExist):
            return Response(
                {"error": f"Placement '{placement_code}' not found for '{category_slug}'."},
                status=status.HTTP_404_NOT_FOUND,
            )

        cfg.print_area_left_pct = Decimal(str(round(x * 100.0, 2)))
        cfg.print_area_top_pct = Decimal(str(round(y * 100.0, 2)))
        cfg.print_area_width_pct = Decimal(str(round(w * 100.0, 2)))
        cfg.print_area_height_pct = Decimal(str(round(h * 100.0, 2)))
        if isinstance(max_inches, dict) and max_inches.get("w") and max_inches.get("h"):
            cfg.max_width_inches = Decimal(str(round(float(max_inches["w"]), 2)))
            cfg.max_height_inches = Decimal(str(round(float(max_inches["h"]), 2)))
        cfg.save()

        # Sync catalog_config.json files if present
        config_paths = [
            Path(settings.BASE_DIR) / "apps" / "catalog" / "data" / "catalog_config.json",
            Path(settings.BASE_DIR).parent / "catalog_config.json",
        ]
        updated_files = []
        for cfg_path in config_paths:
            if not cfg_path.exists():
                continue
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for cat_entry in data.get("categories", []):
                    if cat_entry.get("slug") == category_slug:
                        pl_entry = cat_entry.get("placements", {}).get(placement_code)
                        if pl_entry is not None:
                            pl_entry["printArea"] = {
                                "x": round(x, 4),
                                "y": round(y, 4),
                                "w": round(w, 4),
                                "h": round(h, 4),
                            }
                            if isinstance(max_inches, dict) and max_inches.get("w") and max_inches.get("h"):
                                pl_entry["maxInches"] = {
                                    "w": float(max_inches["w"]),
                                    "h": float(max_inches["h"]),
                                }
                try:
                    with open(cfg_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
                except PermissionError:
                    tmp_path = cfg_path.with_suffix(".json.tmp")
                    with open(tmp_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
                    tmp_path.replace(cfg_path)
                updated_files.append(str(cfg_path))
            except OSError:
                continue

        return Response(
            {
                "message": f"Saved calibrated placement {category_slug} [{placement_code}].",
                "category_slug": category_slug,
                "placement": placement_code,
                "printArea": {"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)},
                "updated_files": updated_files,
            },
            status=status.HTTP_200_OK,
        )
