"""
Views and API endpoints for Fabric.js Design Editor (Auth-Gated & Ownership-Scoped).
"""

import json
from rest_framework import permissions, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import Category
from .models import DesignSession
from .serializers import (
    DesignAssetSerializer,
    DesignSessionSerializer,
    SaveDesignSessionSerializer,
    SavedDesignListSerializer,
)
from .services import (
    export_placement_files,
    get_or_create_session,
    handle_artwork_upload,
    save_session_data,
)


def _get_owned_session(session_id, user, prefetch=False):
    """Fetch a DesignSession by UUID and strictly enforce user ownership."""
    qs = DesignSession.objects.all()
    if prefetch:
        qs = qs.prefetch_related(
            "placements",
            "category__colors",
            "category__sizes",
            "category__printing_methods",
            "category__placement_configs",
        )
    try:
        session = qs.get(id=session_id)
    except DesignSession.DoesNotExist:
        raise NotFound("Design session not found.")

    if not session.user_id or session.user_id != user.id:
        raise PermissionDenied("You do not have permission to access this design.")
    return session


class CreateSessionView(APIView):
    """
    GET: Lists the authenticated user's persistently saved designs (is_saved=True).
    POST: Initializes a new draft design session owned by the authenticated user.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        saved_qs = (
            DesignSession.objects.filter(user=request.user, is_saved=True)
            .select_related("category", "selected_color", "selected_size")
            .prefetch_related("placements", "category__placement_configs")
            .order_by("-updated_at")
        )
        serializer = SavedDesignListSerializer(saved_qs, many=True)
        return Response({"results": serializer.data, "count": saved_qs.count()}, status=status.HTTP_200_OK)

    def post(self, request):
        category_id = request.data.get("category_id")
        category_slug = request.data.get("category_slug")

        try:
            if category_id:
                category = Category.objects.get(id=category_id, is_active=True)
            elif category_slug:
                category = Category.objects.get(slug=category_slug, is_active=True)
            else:
                category = Category.objects.filter(is_active=True).first()
                if not category:
                    return Response(
                        {"error": "No active customizable categories found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )
        except Category.DoesNotExist:
            return Response({"error": "Category not found."}, status=status.HTTP_404_NOT_FOUND)

        session = get_or_create_session(
            user=request.user,
            session_key="",
            category_id=category.id,
        )

        serializer = DesignSessionSerializer(session)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class DesignSessionDetailView(APIView):
    """
    GET: Retrieve full design session for re-hydration.
    PATCH: Update design metadata/state in place and mark saved.
    DELETE: Delete the user's saved design session.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, id):
        session = _get_owned_session(id, request.user, prefetch=True)
        serializer = DesignSessionSerializer(session)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request, id):
        session = _get_owned_session(id, request.user)
        serializer = SaveDesignSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated_session = save_session_data(session, serializer.validated_data, mark_saved=True)
        out_serializer = DesignSessionSerializer(updated_session)
        return Response(
            {"message": "Design saved successfully.", "session": out_serializer.data},
            status=status.HTTP_200_OK,
        )

    def delete(self, request, id):
        session = _get_owned_session(id, request.user)
        session.delete()
        return Response({"message": "Saved design deleted."}, status=status.HTTP_200_OK)


class SaveSessionView(APIView):
    """
    Persists multi-placement canvas states, selections, title, and optional composite
    thumbnail upload, marking is_saved=True so the design appears in 'Your Saved Designs'.
    """

    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def _handle_save(self, request, id):
        session = _get_owned_session(id, request.user)
        raw_data = request.data
        thumbnail_file = request.FILES.get("thumbnail_file")

        # Support multipart requests carrying a JSON 'payload' string + thumbnail_file
        if "payload" in raw_data and isinstance(raw_data.get("payload"), str):
            try:
                parsed_data = json.loads(raw_data["payload"])
            except json.JSONDecodeError:
                return Response({"error": "Invalid JSON in payload."}, status=status.HTTP_400_BAD_REQUEST)
        else:
            parsed_data = raw_data

        serializer = SaveDesignSessionSerializer(data=parsed_data)
        serializer.is_valid(raise_exception=True)

        updated_session = save_session_data(
            session,
            serializer.validated_data,
            mark_saved=True,
            thumbnail_file=thumbnail_file,
        )
        out_serializer = DesignSessionSerializer(updated_session)
        return Response(
            {
                "message": "Design saved successfully.",
                "session": out_serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request, id):
        return self._handle_save(request, id)

    def put(self, request, id):
        return self._handle_save(request, id)

    def patch(self, request, id):
        return self._handle_save(request, id)


class ArtworkUploadView(APIView):
    """
    Uploads a design image file (PNG, JPG, SVG), uploads to AWS S3, and returns permanent HTTPS URL.
    """

    parser_classes = [MultiPartParser, FormParser]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        file_obj = request.FILES.get("file") or request.FILES.get("image")
        if not file_obj:
            return Response({"error": "No file uploaded."}, status=status.HTTP_400_BAD_REQUEST)

        if file_obj.size > 25 * 1024 * 1024:
            return Response({"error": "File size exceeds 25MB limit."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            asset = handle_artwork_upload(file_obj, user=request.user)
            serializer = DesignAssetSerializer(asset)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({"error": f"Failed to process image: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)


class ExportPlacementAssetsView(APIView):
    """
    Receives exported 300 DPI transparent print PNG and composite mockup PNG
    for a specific placement, trims transparent margins, enforces <= 25 MB,
    and uploads both to AWS S3 for Qikink order creation.
    """

    parser_classes = [MultiPartParser, FormParser]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, id):
        session = _get_owned_session(id, request.user)

        placement_code = request.data.get("placement", "").strip()
        design_file = request.FILES.get("design_file")
        mockup_file = request.FILES.get("mockup_file")

        if not placement_code or not design_file or not mockup_file:
            return Response(
                {"error": "placement, design_file, and mockup_file are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_w_in = None
        target_h_in = None
        try:
            if request.data.get("width_inches") not in (None, ""):
                target_w_in = float(request.data["width_inches"])
            if request.data.get("height_inches") not in (None, ""):
                target_h_in = float(request.data["height_inches"])
        except (TypeError, ValueError):
            return Response(
                {"error": "width_inches and height_inches must be numeric."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = export_placement_files(
                session,
                placement_code,
                design_file,
                mockup_file,
                target_width_inches=target_w_in,
                target_height_inches=target_h_in,
            )
            return Response(result, status=status.HTTP_200_OK)
        except Exception as e:
            return Response({"error": f"Export failed: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)
