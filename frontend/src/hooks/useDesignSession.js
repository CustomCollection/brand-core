'use client';

import { useState, useEffect, useCallback } from 'react';
import { apiGet, apiPost } from '@/lib/api';
import { DESIGN_ENDPOINTS } from '@/lib/designEndpoints';

function formatSavedClock(isoOrNow) {
  const dt = isoOrNow ? new Date(isoOrNow) : new Date();
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}

/**
 * useDesignSession hook
 * Manages full lifecycle of an auth-gated design editor session:
 * - Session retrieval & full multi-placement canvas re-hydration
 * - Category, colors, sizes, printing method, editable title
 * - Persistent Save (with composite preview thumbnail upload & 'Saved at HH:MM')
 * - Unified Order & Qikink fulfillment submission
 */
export default function useDesignSession(sessionId, enabled = true) {
  const [session, setSession] = useState(null);
  const [title, setTitle] = useState('');
  const [category, setCategory] = useState(null);
  const [selectedColor, setSelectedColor] = useState(null);
  const [selectedSize, setSelectedSize] = useState(null);
  const [selectedPrintingMethod, setSelectedPrintingMethod] = useState(null);
  const [activePlacement, setActivePlacement] = useState('fr');

  const [placementsState, setPlacementsState] = useState({
    fr: { hasArtwork: false, canvasJson: null, widthInches: 0, heightInches: 0, dpi: 300, qualityRating: 'Good', rotationAngle: 0, previewUrl: '' },
    bk: { hasArtwork: false, canvasJson: null, widthInches: 0, heightInches: 0, dpi: 300, qualityRating: 'Good', rotationAngle: 0, previewUrl: '' },
    lp: { hasArtwork: false, canvasJson: null, widthInches: 0, heightInches: 0, dpi: 300, qualityRating: 'Good', rotationAngle: 0, previewUrl: '' },
    rp: { hasArtwork: false, canvasJson: null, widthInches: 0, heightInches: 0, dpi: 300, qualityRating: 'Good', rotationAngle: 0, previewUrl: '' },
    ls: { hasArtwork: false, canvasJson: null, widthInches: 0, heightInches: 0, dpi: 300, qualityRating: 'Good', rotationAngle: 0, previewUrl: '' },
    rs: { hasArtwork: false, canvasJson: null, widthInches: 0, heightInches: 0, dpi: 300, qualityRating: 'Good', rotationAngle: 0, previewUrl: '' },
  });

  const [activeMetrics, setActiveMetrics] = useState({
    widthInches: 0,
    heightInches: 0,
    dpi: 300,
    qualityRating: 'Good',
    rotationAngle: 0,
    hasArtwork: false,
  });

  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [saveStatus, setSaveStatus] = useState(null); // 'saved' | 'saving' | 'error' | null
  const [lastSavedAt, setLastSavedAt] = useState('');
  const [error, setError] = useState(null);

  const loadSession = useCallback(async () => {
    if (!sessionId || !enabled) return;
    setIsLoading(true);
    setError(null);
    try {
      const data = await apiGet(DESIGN_ENDPOINTS.DESIGNER.SESSION_DETAIL(sessionId));
      setSession(data);
      setTitle(data.title || '');
      if (data.is_saved && data.updated_at) {
        setLastSavedAt(formatSavedClock(data.updated_at));
      }

      if (data.category_detail) {
        setCategory(data.category_detail);
      }
      if (data.selected_color_detail) {
        setSelectedColor(data.selected_color_detail);
      } else if (data.category_detail?.default_color) {
        setSelectedColor(data.category_detail.default_color);
      } else if (data.category_detail?.colors?.length > 0) {
        setSelectedColor(data.category_detail.colors[0]);
      }

      if (data.selected_size_detail) {
        setSelectedSize(data.selected_size_detail);
      } else if (data.category_detail?.sizes?.length > 0) {
        setSelectedSize(data.category_detail.sizes[0]);
      }

      if (data.selected_printing_method_detail) {
        setSelectedPrintingMethod(data.selected_printing_method_detail);
      } else if (data.category_detail?.printing_methods?.length > 0) {
        setSelectedPrintingMethod(data.category_detail.printing_methods[0]);
      }

      if (data.placements && Array.isArray(data.placements)) {
        setPlacementsState((prev) => {
          const next = { ...prev };
          data.placements.forEach((p) => {
            if (next[p.placement]) {
              next[p.placement] = {
                ...next[p.placement],
                hasArtwork: p.has_artwork,
                canvasJson: p.canvas_json,
                widthInches: parseFloat(p.width_inches) || 0,
                heightInches: parseFloat(p.height_inches) || 0,
                dpi: p.dpi || 300,
                qualityRating: p.quality_rating || 'Good',
                rotationAngle: p.rotation_angle || 0,
                previewUrl: p.preview_mockup_url || '',
                designImageUrl: p.design_image_url || '',
                designCode: p.design_code || '',
              };
            }
          });
          return next;
        });
      }
    } catch (err) {
      setError(err.message || 'Failed to load design session.');
    } finally {
      setIsLoading(false);
    }
  }, [sessionId, enabled]);

  useEffect(() => {
    if (enabled) {
      loadSession();
    }
  }, [enabled, loadSession]);

  useEffect(() => {
    const current = placementsState[activePlacement];
    if (current) {
      setActiveMetrics({
        widthInches: current.widthInches,
        heightInches: current.heightInches,
        dpi: current.dpi,
        qualityRating: current.qualityRating,
        rotationAngle: current.rotationAngle,
        hasArtwork: current.hasArtwork,
      });
    }
  }, [activePlacement, placementsState]);

  const updatePlacementMetrics = useCallback(
    (placementCode, metrics) => {
      setPlacementsState((prev) => ({
        ...prev,
        [placementCode]: {
          ...prev[placementCode],
          ...metrics,
        },
      }));

      if (placementCode === activePlacement) {
        setActiveMetrics((prev) => ({
          ...prev,
          ...metrics,
        }));
      }
    },
    [activePlacement]
  );

  // Save session persistently with optional composite thumbnail upload
  const saveSession = useCallback(
    async ({ titleOverride, thumbnailBlob } = {}) => {
      if (!sessionId) return;
      setIsSaving(true);
      setSaveStatus('saving');
      setError(null);
      try {
        const placementsPayload = Object.keys(placementsState).map((code) => {
          const item = placementsState[code];
          return {
            placement: code,
            has_artwork: !!item.hasArtwork,
            canvas_json: item.canvasJson || {},
            design_image_url:
              item.designImageUrl && !String(item.designImageUrl).startsWith('blob:')
                ? item.designImageUrl
                : '',
            preview_mockup_url:
              item.previewUrl && !String(item.previewUrl).startsWith('blob:')
                ? item.previewUrl
                : '',
            width_inches: item.widthInches || 0,
            height_inches: item.heightInches || 0,
            dpi: item.dpi || 300,
            rotation_angle: item.rotationAngle || 0,
            quality_rating: item.qualityRating || 'Good',
          };
        });

        const cleanTitle = (
          titleOverride ??
          (title || `${category?.name || 'Custom Tee'}${selectedColor?.name ? ` — ${selectedColor.name}` : ''}`)
        ).trim();

        const payload = {
          title: cleanTitle,
          selected_color: selectedColor?.id || null,
          selected_size: selectedSize?.id || null,
          selected_printing_method: selectedPrintingMethod?.id || null,
          placements: placementsPayload,
        };

        let res;
        if (thumbnailBlob) {
          const formData = new FormData();
          formData.append('payload', JSON.stringify(payload));
          formData.append('thumbnail_file', thumbnailBlob, 'preview_thumb.png');
          res = await apiPost(DESIGN_ENDPOINTS.DESIGNER.SESSION_SAVE(sessionId), formData);
        } else {
          res = await apiPost(DESIGN_ENDPOINTS.DESIGNER.SESSION_SAVE(sessionId), payload);
        }

        if (res?.session) {
          setSession(res.session);
          setTitle(res.session.title || cleanTitle);
        }
        setLastSavedAt(formatSavedClock(res?.session?.updated_at));
        setSaveStatus('saved');
        return res;
      } catch (err) {
        setSaveStatus('error');
        setError(err.message || 'Failed to save design.');
        throw err;
      } finally {
        setIsSaving(false);
      }
    },
    [sessionId, placementsState, title, category, selectedColor, selectedSize, selectedPrintingMethod]
  );

  const uploadArtworkFile = useCallback(async (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return await apiPost(DESIGN_ENDPOINTS.DESIGNER.UPLOAD_ASSET, formData);
  }, []);

  const exportPlacementFiles = useCallback(
    async (placementCode, designBlob, mockupBlob, widthInches, heightInches) => {
      if (!sessionId) throw new Error('No active design session.');
      const formData = new FormData();
      formData.append('placement', placementCode);
      formData.append('design_file', designBlob, `${placementCode}_print_300dpi.png`);
      formData.append('mockup_file', mockupBlob, `${placementCode}_mockup.png`);
      if (widthInches) formData.append('width_inches', String(widthInches));
      if (heightInches) formData.append('height_inches', String(heightInches));
      const res = await apiPost(
        DESIGN_ENDPOINTS.DESIGNER.SESSION_EXPORT_PLACEMENT(sessionId),
        formData
      );
      setPlacementsState((prev) => ({
        ...prev,
        [placementCode]: {
          ...prev[placementCode],
          designImageUrl: res.design_link || prev[placementCode]?.designImageUrl,
          previewUrl: res.mockup_link || prev[placementCode]?.previewUrl,
          widthInches: res.width_inches ?? prev[placementCode]?.widthInches,
          heightInches: res.height_inches ?? prev[placementCode]?.heightInches,
          dpi: res.dpi ?? prev[placementCode]?.dpi,
          designCode: res.design_code || prev[placementCode]?.designCode,
        },
      }));
      return res;
    },
    [sessionId]
  );

  const submitUnifiedOrder = useCallback(
    async (orderDetails) => {
      if (!sessionId) throw new Error('No active design session.');
      return await apiPost(DESIGN_ENDPOINTS.FULFILLMENT.SUBMIT_DESIGN_ORDER, {
        session_id: sessionId,
        ...orderDetails,
      });
    },
    [sessionId]
  );

  const createPrepaidPayment = useCallback(
    async (orderDetails) => {
      if (!sessionId) throw new Error('No active design session.');
      return await apiPost(DESIGN_ENDPOINTS.FULFILLMENT.CREATE_PREPAID_PAYMENT, {
        session_id: sessionId,
        ...orderDetails,
      });
    },
    [sessionId]
  );

  const verifyPrepaidPayment = useCallback(
    async (paymentDetails) => {
      if (!sessionId) throw new Error('No active design session.');
      return await apiPost(DESIGN_ENDPOINTS.FULFILLMENT.VERIFY_PREPAID_PAYMENT, {
        session_id: sessionId,
        ...paymentDetails,
      });
    },
    [sessionId]
  );

  return {
    session,
    title,
    setTitle,
    category,
    selectedColor,
    setSelectedColor,
    selectedSize,
    setSelectedSize,
    selectedPrintingMethod,
    setSelectedPrintingMethod,
    activePlacement,
    setActivePlacement,
    placementsState,
    activeMetrics,
    updatePlacementMetrics,
    isLoading,
    isSaving,
    saveStatus,
    lastSavedAt,
    error,
    saveSession,
    uploadArtworkFile,
    exportPlacementFiles,
    submitUnifiedOrder,
    createPrepaidPayment,
    verifyPrepaidPayment,
    reloadSession: loadSession,
  };
}
