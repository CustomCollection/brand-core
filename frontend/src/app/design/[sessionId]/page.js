'use client';

import { use, useRef, useState, useEffect } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  ArrowLeft,
  Save,
  Loader2,
  AlertCircle,
  X,
  PackageCheck,
  MapPin,
  Plus,
  Check,
  CreditCard,
} from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { apiGet, apiPost } from '@/lib/api';
import { ENDPOINTS } from '@/lib/endpoints';
import { DESIGN_ENDPOINTS } from '@/lib/designEndpoints';
import { trimTransparentBounds } from '@/lib/imageTrim';
import { formatExactPrice } from '@/lib/utils';
import useDesignSession from '@/hooks/useDesignSession';
import PlacementSidebar from '@/components/design/editor/PlacementSidebar';
import FabricCanvas from '@/components/design/editor/FabricCanvas';
import DesignMetricsPanel from '@/components/design/editor/DesignMetricsPanel';
import AIDesignDrawer from '@/components/ai/AIDesignDrawer';

function makeIdempotencyKey() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `ord_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export default function DesignEditorSessionPage({ params }) {
  const resolvedParams = use(params);
  const sessionId = resolvedParams?.sessionId;
  const router = useRouter();
  const { user, isLoading: authLoading } = useAuth();
  const canvasRef = useRef(null);
  const [isAIDrawerOpen, setIsAIDrawerOpen] = useState(false);

  // Unified Checkout & Export Loader state
  const [isPreparingArtwork, setIsPreparingArtwork] = useState(false);
  const [isExportingOrder, setIsExportingOrder] = useState(false);
  const [exportProgress, setExportProgress] = useState({
    stepIndex: 0,
    percent: 0,
    title: '',
    detail: '',
  });
  const [isOrderModalOpen, setIsOrderModalOpen] = useState(false);
  const [exportedPlacements, setExportedPlacements] = useState([]);
  const [isSubmittingOrder, setIsSubmittingOrder] = useState(false);
  const [orderError, setOrderError] = useState('');
  const [idempotencyKey, setIdempotencyKey] = useState('');

  const [addresses, setAddresses] = useState([]);
  const [loadingAddresses, setLoadingAddresses] = useState(false);
  const [selectedAddressId, setSelectedAddressId] = useState(null);
  const [showNewAddressForm, setShowNewAddressForm] = useState(false);
  const [isSavingAddress, setIsSavingAddress] = useState(false);
  const [newAddress, setNewAddress] = useState({
    full_name: '',
    phone: '',
    address_line_1: '',
    address_line_2: '',
    city: '',
    state: '',
    pincode: '',
    is_default: true,
  });

  const [quantity, setQuantity] = useState(1);
  const [gateway, setGateway] = useState('Prepaid');
  const [airShipping, setAirShipping] = useState(false);

  // Live dynamic pricing state (Design Studio + Checkout Modal)
  const [studioPricing, setStudioPricing] = useState(null);
  const [isStudioPricingLoading, setIsStudioPricingLoading] = useState(false);
  const [checkoutPricing, setCheckoutPricing] = useState(null);
  const [isCheckoutPricingLoading, setIsCheckoutPricingLoading] = useState(false);

  // Strict Auth Gate without redirect flash on refresh
  useEffect(() => {
    if (!authLoading && !user) {
      router.replace(`/login?next=${encodeURIComponent(`/design/${sessionId}`)}`);
    }
  }, [authLoading, user, router, sessionId]);

  const {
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
  } = useDesignSession(sessionId, !authLoading && Boolean(user));

  // Ensure activePlacement always points to an enabled placement in category.placements
  useEffect(() => {
    const enabled = category?.placements?.filter((p) => p.is_enabled !== false) || [];
    if (enabled.length > 0 && !enabled.some((p) => p.placement === activePlacement)) {
      setActivePlacement(enabled[0].placement);
    }
  }, [category, activePlacement, setActivePlacement]);

  const activePlacementConfig = category?.placements?.find(
    (p) => p.placement === activePlacement
  ) || {
    placement: activePlacement,
    max_width_inches: 14.0,
    max_height_inches: 18.0,
    maxInches: { w: 14.0, h: 18.0 },
    printArea: { x: 0.28, y: 0.22, w: 0.44, h: 0.56 },
    canvasSize: { width: 1200, height: 1200 },
    layers: {},
  };

  // Preload extracted garment PNG layers across all placements
  useEffect(() => {
    if (category?.placements) {
      category.placements.forEach((p) => {
        const layers = p.layers || {};
        [layers.base, layers.mask, layers.shadow, layers.highlight].forEach((url) => {
          if (url && typeof url === 'string') {
            const img = new Image();
            img.src = url;
          }
        });
      });
    }
  }, [category?.placements]);

  // Live debounced studio pricing whenever category, printing method, or placements change
  const studioPricingDepsKey = JSON.stringify(
    Object.entries(placementsState).map(([code, p]) => [
      code,
      Boolean(p?.hasArtwork),
      Number((p?.widthInches || 0).toFixed(2)),
      Number((p?.heightInches || 0).toFixed(2)),
    ])
  );

  useEffect(() => {
    if (!category?.id) return;
    let cancelled = false;
    const parsedEntries = JSON.parse(studioPricingDepsKey);
    const activePlacementsPayload = parsedEntries
      .filter(([, hasArt]) => hasArt)
      .map(([code, , widthIn, heightIn]) => ({
        zone: code,
        width_in: Number(widthIn || 0),
        height_in: Number(heightIn || 0),
      }));

    setIsStudioPricingLoading(true);
    const timer = setTimeout(async () => {
      try {
        const res = await apiPost(DESIGN_ENDPOINTS.PRICING.CALCULATE, {
          category_id: category.id,
          print_method_id: selectedPrintingMethod?.id || null,
          placements: activePlacementsPayload,
          is_cod: false,
          air_shipping: false,
          quantity: 1,
        });
        if (!cancelled) {
          setStudioPricing(res);
        }
      } catch {
        // Keep previous estimate if transient network blip
      } finally {
        if (!cancelled) setIsStudioPricingLoading(false);
      }
    }, 250);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [category?.id, selectedPrintingMethod?.id, studioPricingDepsKey]);

  // Live checkout pricing inside Checkout Modal
  useEffect(() => {
    if (!isOrderModalOpen || !category?.id) return;
    let cancelled = false;
    const modalPlacements =
      exportedPlacements.length > 0
        ? exportedPlacements.map((exp) => ({
            zone: exp.placement,
            width_in: Number(exp.width_inches || 0),
            height_in: Number(exp.height_inches || 0),
          }))
        : JSON.parse(studioPricingDepsKey)
            .filter(([, hasArt]) => hasArt)
            .map(([code, , widthIn, heightIn]) => ({
              zone: code,
              width_in: Number(widthIn || 0),
              height_in: Number(heightIn || 0),
            }));

    setIsCheckoutPricingLoading(true);
    const timer = setTimeout(async () => {
      try {
        const res = await apiPost(DESIGN_ENDPOINTS.PRICING.CALCULATE, {
          category_id: category.id,
          print_method_id: selectedPrintingMethod?.id || null,
          placements: modalPlacements,
          is_cod: gateway === 'COD',
          air_shipping: Boolean(airShipping),
          quantity: Number(quantity) || 1,
        });
        if (!cancelled) {
          setCheckoutPricing(res);
        }
      } catch {
        // Preserve previous modal breakdown on error
      } finally {
        if (!cancelled) setIsCheckoutPricingLoading(false);
      }
    }, 100);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [
    isOrderModalOpen,
    category?.id,
    selectedPrintingMethod?.id,
    exportedPlacements,
    studioPricingDepsKey,
    gateway,
    airShipping,
    quantity,
  ]);

  // Fetch user's saved addresses when opening checkout
  const fetchUserAddresses = async () => {
    setLoadingAddresses(true);
    try {
      const data = await apiGet(ENDPOINTS.AUTH.ADDRESSES);
      const list = data?.results || (Array.isArray(data) ? data : []);
      setAddresses(list);
      const def = list.find((a) => a.is_default) || list[0];
      if (def) {
        setSelectedAddressId(def.id);
        setShowNewAddressForm(false);
      } else {
        setSelectedAddressId(null);
        setShowNewAddressForm(true);
        setNewAddress((prev) => ({
          ...prev,
          full_name: prev.full_name || `${user?.first_name || ''} ${user?.last_name || ''}`.trim(),
          phone: prev.phone || user?.phone || '',
        }));
      }
    } catch {
      setAddresses([]);
      setShowNewAddressForm(true);
    } finally {
      setLoadingAddresses(false);
    }
  };

  const handleAddArtwork = async (file) => {
    setIsPreparingArtwork(true);
    try {
      let uploadTarget = file;
      try {
        const trimmed = await trimTransparentBounds(file, { filename: file?.name || 'artwork.png' });
        if (trimmed.wasTrimmed && trimmed.file) {
          uploadTarget = trimmed.file;
        }
      } catch {
        // Proceed with original file if browser trim fails
      }

      const asset = await uploadArtworkFile(uploadTarget);
      if (canvasRef.current && asset?.image_url) {
        await canvasRef.current.addArtwork(
          asset.image_url,
          asset.width_px || 1200,
          asset.height_px || 1200,
          { alreadyTrimmed: true }
        );
      }
    } finally {
      setIsPreparingArtwork(false);
    }
  };

  const placementLabels = {
    fr: 'Front Placement',
    bk: 'Back Placement',
    lp: 'Left Pocket Placement',
    rp: 'Right Pocket Placement',
    ls: 'Left Sleeve Placement',
    rs: 'Right Sleeve Placement',
  };

  const handleUseAIArtwork = async (imageUrl, widthPx = 1024, heightPx = 1024) => {
    if (!imageUrl) return;
    // Immediately close AI chat so user returns straight to the active garment placement
    setIsAIDrawerOpen(false);
    setIsPreparingArtwork(true);

    try {
      let targetUrl = imageUrl;
      let finalW = widthPx;
      let finalH = heightPx;

      try {
        const trimmed = await trimTransparentBounds(imageUrl, { filename: 'ai_design.png' });
        if (trimmed.wasTrimmed && trimmed.file) {
          const uploaded = await uploadArtworkFile(trimmed.file);
          if (uploaded?.image_url) {
            targetUrl = uploaded.image_url;
            finalW = uploaded.width_px || trimmed.width;
            finalH = uploaded.height_px || trimmed.height;
          }
        }
      } catch {
        // Fall back to original AI artwork URL if trim/re-upload is skipped
      }

      if (canvasRef.current) {
        await canvasRef.current.addArtwork(targetUrl, finalW, finalH, { alreadyTrimmed: true });
      }
    } finally {
      setIsPreparingArtwork(false);
    }
  };

  const handleCanvasMetricsChange = (metrics) => {
    updatePlacementMetrics(activePlacement, metrics);
  };

  // Persistent Save with composite thumbnail capture
  const handleSaveDesign = async () => {
    let thumbnailBlob = null;
    try {
      if (canvasRef.current && category?.placements?.length) {
        const primaryCfg =
          category.placements.find((p) => placementsState[p.placement]?.hasArtwork) ||
          category.placements.find((p) => p.placement === activePlacement) ||
          category.placements[0];
        const colorHex = selectedColor?.canvas_hex || selectedColor?.hex_code || '#FFFFFF';
        thumbnailBlob = await canvasRef.current.capturePreviewBlob(
          primaryCfg,
          placementsState[primaryCfg.placement] || {},
          colorHex
        );
      }
    } catch (thumbErr) {
      console.warn('Composite thumbnail capture skipped:', thumbErr);
    }
    await saveSession({ thumbnailBlob });
  };

  // Export 300 DPI PNGs + composite mockups in parallel with staged user-friendly progress
  const handleProceedToOrder = async () => {
    if (!canvasRef.current || !category) return;
    const activeList = (category.placements || []).filter(
      (p) => placementsState[p.placement]?.hasArtwork
    );

    if (activeList.length === 0) {
      alert('Please place at least one artwork on the garment before ordering.');
      return;
    }

    const activeNames = activeList
      .map((p) => (placementLabels[p.placement] || p.placement).replace(' Placement', ''))
      .join(', ');

    setIsExportingOrder(true);
    setOrderError('');
    setExportProgress({
      stepIndex: 0,
      percent: 15,
      title: 'Saving your design',
      detail: 'Locking your latest placement positions and garment selections...',
    });

    try {
      await handleSaveDesign();

      setExportProgress({
        stepIndex: 1,
        percent: 42,
        title: `Capturing exact placements (${activeNames})`,
        detail: 'Measuring true printable dimensions and generating garment previews...',
      });

      const colorHex = selectedColor?.canvas_hex || selectedColor?.hex_code || '#FFFFFF';
      const renderedAssets = await Promise.all(
        activeList.map(async (pCfg) => {
          const pData = placementsState[pCfg.placement];
          const exported = await canvasRef.current.exportPlacementAssets(pCfg, pData, colorHex);
          return { pCfg, exported };
        })
      );

      const results = [];
      for (let i = 0; i < renderedAssets.length; i++) {
        const { pCfg, exported } = renderedAssets[i];
        const pLabel = (placementLabels[pCfg.placement] || pCfg.placement).replace(' Placement', '');
        const pct = 60 + Math.round(((i + 0.5) / renderedAssets.length) * 32);
        setExportProgress({
          stepIndex: 2,
          percent: pct,
          title:
            renderedAssets.length > 1
              ? `Enhancing ${pLabel} to 300 DPI (${i + 1}/${renderedAssets.length})`
              : 'Enhancing print quality to 300 DPI',
          detail: 'Upscaling artwork with alpha-safe sharpening so prints come out razor sharp...',
        });
        const uploaded = await exportPlacementFiles(
          pCfg.placement,
          exported.designBlob,
          exported.mockupBlob,
          exported.widthInches,
          exported.heightInches
        );
        results.push(uploaded);
      }

      setExportProgress({
        stepIndex: 3,
        percent: 96,
        title: 'Preparing checkout',
        detail: 'Securing print files and loading your delivery options...',
      });

      setExportedPlacements(results);
      setIdempotencyKey(makeIdempotencyKey());
      setIsOrderModalOpen(true);
      await fetchUserAddresses();
    } catch (err) {
      alert(err.message || 'Failed to export 300 DPI print files.');
    } finally {
      setIsExportingOrder(false);
    }
  };

  const handleSaveNewAddress = async (e) => {
    e?.preventDefault();
    setOrderError('');
    setIsSavingAddress(true);
    try {
      const created = await apiPost(ENDPOINTS.AUTH.ADDRESSES, newAddress);
      const list = [created, ...addresses.filter((a) => a.id !== created.id)];
      setAddresses(list);
      setSelectedAddressId(created.id);
      setShowNewAddressForm(false);
      return created.id;
    } catch (err) {
      setOrderError(err.message || 'Could not save address.');
      return null;
    } finally {
      setIsSavingAddress(false);
    }
  };

  const loadRazorpaySDK = () =>
    new Promise((resolve) => {
      if (typeof window !== 'undefined' && window.Razorpay) {
        resolve(true);
        return;
      }
      const script = document.createElement('script');
      script.src = 'https://checkout.razorpay.com/v1/checkout.js';
      script.async = true;
      script.onload = () => resolve(true);
      script.onerror = () => resolve(false);
      document.body.appendChild(script);
    });

  const handleConfirmUnifiedOrder = async (e) => {
    e.preventDefault();
    setOrderError('');

    let addrId = selectedAddressId;
    if (showNewAddressForm || !addrId) {
      addrId = await handleSaveNewAddress();
      if (!addrId) return;
    }

    const commonOrderDetails = {
      address_id: addrId,
      size_id: selectedSize?.id || null,
      quantity: Number(quantity) || 1,
      air_shipping: Boolean(airShipping),
      idempotency_key: idempotencyKey,
    };

    setIsSubmittingOrder(true);

    if (gateway === 'Prepaid') {
      try {
        const sdkLoaded = await loadRazorpaySDK();
        if (!sdkLoaded || typeof window.Razorpay !== 'function') {
          setOrderError('Could not load Razorpay online payment gateway. Please check your connection or use COD.');
          setIsSubmittingOrder(false);
          return;
        }

        const rzpData = await createPrepaidPayment({
          ...commonOrderDetails,
          gateway: 'Prepaid',
        });

        const selectedAddrObj = addresses.find((a) => a.id === addrId);
        const rzp = new window.Razorpay({
          key: rzpData.razorpay_key_id || process.env.NEXT_PUBLIC_RAZORPAY_KEY_ID,
          amount: rzpData.amount,
          currency: rzpData.currency || 'INR',
          name: 'CustomCollection',
          description: `${title || category?.name} (${selectedSize?.name || 'M'} × ${commonOrderDetails.quantity})`,
          order_id: rzpData.razorpay_order_id,
          prefill: {
            name:
              selectedAddrObj?.full_name ||
              `${user?.first_name || ''} ${user?.last_name || ''}`.trim(),
            email: user?.email || '',
            contact: selectedAddrObj?.phone || user?.phone || '',
          },
          handler: async (response) => {
            try {
              const verifiedRes = await verifyPrepaidPayment({
                ...commonOrderDetails,
                gateway: 'Prepaid',
                razorpay_order_id: response.razorpay_order_id,
                razorpay_payment_id: response.razorpay_payment_id,
                razorpay_signature: response.razorpay_signature,
              });
              if (verifiedRes?.order_number) {
                setIsOrderModalOpen(false);
                router.push(`/account/orders/${encodeURIComponent(verifiedRes.order_number)}`);
              } else {
                setOrderError('Payment succeeded, but order number was missing. Check My Orders.');
                setIsSubmittingOrder(false);
              }
            } catch (err) {
              setOrderError(err.message || 'Payment verification failed. Contact support.');
              setIsSubmittingOrder(false);
            }
          },
          modal: {
            ondismiss: () => {
              setOrderError('Online payment cancelled. No order was placed.');
              setIsSubmittingOrder(false);
            },
          },
          theme: { color: '#C9A96E' },
        });
        rzp.open();
      } catch (err) {
        setOrderError(err.message || 'Failed to initiate online payment.');
        setIsSubmittingOrder(false);
      }
      return;
    }

    try {
      const res = await submitUnifiedOrder({
        ...commonOrderDetails,
        gateway: 'COD',
      });

      if (res?.order_number) {
        setIsOrderModalOpen(false);
        router.push(`/account/orders/${encodeURIComponent(res.order_number)}`);
      } else {
        setOrderError('Order submitted but missing order number. Please check My Orders.');
      }
    } catch (err) {
      setOrderError(err.message || 'Failed to place order. Please review details and retry.');
    } finally {
      setIsSubmittingOrder(false);
    }
  };

  const activePricing = checkoutPricing || studioPricing;
  const qtyNum = Number(quantity) || 1;
  const baseUnitDisplay = Number(
    activePricing?.base_display_price ?? category?.display_base_price ?? category?.base_price ?? 0
  );
  const baseGarmentTotal = baseUnitDisplay * qtyNum;
  const printTotal = Number(activePricing?.print_total ?? 0) * qtyNum;
  const gstPercent = activePricing?.gst_percent ? Number(activePricing.gst_percent) : 5;
  const gstAmount = Number(checkoutPricing?.gst_amount ?? Number(studioPricing?.gst_amount ?? 0) * qtyNum);
  const shippingCost = Number(checkoutPricing?.shipping_cost ?? (airShipping ? 63.7 : 50.0));
  const codFee = gateway === 'COD' ? Number(checkoutPricing?.cod_fee ?? 40.12) : 0;
  const orderTotal = Number(
    checkoutPricing?.total_price ?? (baseGarmentTotal + printTotal + gstAmount + shippingCost + codFee)
  );

  if (authLoading || !user || isLoading) {
    return (
      <div className="min-h-[75vh] flex flex-col items-center justify-center p-8 pt-28 bg-background">
        <Loader2 className="w-9 h-9 animate-spin text-accent mb-4" />
        <p className="text-xs uppercase tracking-widest text-text-secondary">
          {authLoading || !user ? 'Checking account access...' : 'Loading Custom Design Studio...'}
        </p>
      </div>
    );
  }

  if (error && !session) {
    return (
      <div className="min-h-[70vh] flex flex-col items-center justify-center p-8 pt-28 max-w-md mx-auto text-center">
        <div className="w-12 h-12 rounded-full bg-error-light text-error flex items-center justify-center mb-4">
          <AlertCircle className="w-6 h-6" />
        </div>
        <h2 className="text-base font-semibold uppercase tracking-widest text-text-primary mb-2">Design Unavailable</h2>
        <p className="text-xs text-text-secondary mb-6">{error}</p>
        <Link
          href="/design"
          className="px-5 py-2.5 bg-primary hover:bg-accent text-background hover:text-primary text-xs font-semibold uppercase tracking-widest transition-colors"
        >
          Return to Design Studio
        </Link>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface pt-20 sm:pt-24 pb-16">
      {/* Studio Sub-Header Bar */}
      <div className="bg-background border-b border-border sticky top-20 sm:top-24 z-30">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 lg:px-8 py-2.5 sm:py-3 flex items-center justify-between gap-2 sm:gap-3">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0 flex-1">
            <Link
              href="/design"
              className="p-1.5 sm:p-2 rounded hover:bg-surface text-text-secondary hover:text-text-primary transition-colors flex items-center gap-1 text-xs font-semibold uppercase tracking-wider shrink-0"
            >
              <ArrowLeft className="w-4 h-4" />
              <span className="hidden sm:inline">Studio</span>
            </Link>

            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
              placeholder="Design title..."
              aria-label="Design Title"
              className="min-w-0 flex-1 sm:max-w-xs px-2.5 sm:px-3 py-1.5 rounded border border-border bg-surface text-xs sm:text-sm font-medium text-text-primary focus:outline-hidden focus:border-accent"
            />
          </div>

          <div className="hidden lg:block text-center truncate">
            <span className="text-xs text-text-secondary uppercase tracking-wider">
              {category?.name} • {selectedColor?.name || 'White'} • Size {selectedSize?.name || 'M'}
            </span>
          </div>

          <div className="flex items-center gap-2 sm:gap-3 shrink-0">
            {lastSavedAt && saveStatus !== 'saving' && (
              <span className="hidden sm:inline-flex items-center gap-1 text-[11px] font-medium text-success">
                <Check className="w-3.5 h-3.5" /> Saved at {lastSavedAt}
              </span>
            )}
            <button
              type="button"
              disabled={isSaving}
              onClick={handleSaveDesign}
              className="py-2 px-3 sm:px-4 rounded-lg bg-primary hover:bg-accent text-background hover:text-primary text-[11px] sm:text-xs font-semibold uppercase tracking-wider flex items-center gap-1.5 transition-all cursor-pointer disabled:opacity-50"
            >
              {isSaving ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Save className="w-3.5 h-3.5" />
              )}
              <span>{isSaving ? 'Saving...' : 'Save'}</span>
              <span className="hidden sm:inline">{isSaving ? '' : 'Design'}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Main Studio Body */}
      <main className="max-w-7xl mx-auto px-3 sm:px-6 lg:px-8 py-4 sm:py-6">
        <div className="flex flex-col lg:flex-row gap-4 sm:gap-6 items-start justify-center">
          <PlacementSidebar
            activePlacement={activePlacement}
            onSelectPlacement={setActivePlacement}
            placementsState={placementsState}
            category={category}
            selectedColor={selectedColor}
          />

          <div className="flex-1 flex flex-col items-center w-full">
            <FabricCanvas
              ref={canvasRef}
              activePlacement={activePlacement}
              selectedColor={selectedColor}
              placementConfig={activePlacementConfig}
              savedPlacementData={placementsState[activePlacement]}
              onMetricsChange={handleCanvasMetricsChange}
              onUploadTrimmedBlob={uploadArtworkFile}
              isPreparingArtwork={isPreparingArtwork}
            />
          </div>

          <DesignMetricsPanel
            category={category}
            selectedColor={selectedColor}
            onSelectColor={setSelectedColor}
            selectedSize={selectedSize}
            onSelectSize={setSelectedSize}
            selectedPrintingMethod={selectedPrintingMethod}
            onSelectPrintingMethod={setSelectedPrintingMethod}
            metrics={activeMetrics}
            activePlacement={activePlacement}
            pricing={studioPricing}
            isPricingLoading={isStudioPricingLoading}
            onAddArtwork={handleAddArtwork}
            onOpenAIDrawer={() => setIsAIDrawerOpen(true)}
            onSave={handleSaveDesign}
            onProceedToOrder={handleProceedToOrder}
            isSaving={isSaving}
            isExportingOrder={isExportingOrder}
            saveStatus={saveStatus}
            lastSavedAt={lastSavedAt}
          />
        </div>
      </main>

      <AIDesignDrawer
        isOpen={isAIDrawerOpen}
        onClose={() => setIsAIDrawerOpen(false)}
        activePlacement={activePlacement}
        placementLabel={placementLabels[activePlacement] || activePlacement}
        onUseArtwork={handleUseAIArtwork}
      />

      {/* Print-Ready Export Progress Overlay */}
      {isExportingOrder && (
        <div className="fixed inset-0 z-50 bg-black/65 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-background border border-border rounded-xl max-w-md w-full p-6 shadow-2xl space-y-5">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-secondary border border-accent/40 flex items-center justify-center shrink-0">
                <Loader2 className="w-5 h-5 animate-spin text-accent-dark" />
              </div>
              <div>
                <h3 className="text-sm font-semibold uppercase tracking-widest text-text-primary">
                  Preparing Your Print Order
                </h3>
                <p className="text-xs text-text-muted mt-0.5">
                  High-resolution print preparation in progress
                </p>
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-text-primary">{exportProgress.title}</span>
                <span className="font-mono text-accent-dark font-semibold">{exportProgress.percent}%</span>
              </div>
              <div className="h-2 w-full rounded-full bg-surface border border-border overflow-hidden">
                <div
                  className="h-full bg-accent transition-all duration-500 rounded-full"
                  style={{ width: `${exportProgress.percent}%` }}
                />
              </div>
              <p className="text-xs text-text-secondary leading-relaxed">
                {exportProgress.detail}
              </p>
            </div>

            <div className="grid grid-cols-4 gap-1.5 pt-1 text-[10px] font-semibold uppercase tracking-wider text-center">
              {['Save', 'Placements', '300 DPI', 'Checkout'].map((lbl, idx) => (
                <div
                  key={lbl}
                  className={`py-1.5 px-1 rounded border ${
                    idx <= exportProgress.stepIndex
                      ? 'border-accent bg-secondary/70 text-accent-dark'
                      : 'border-border-light bg-surface text-text-muted'
                  }`}
                >
                  {lbl}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Unified Platform Order Checkout Modal */}
      {isOrderModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-3 sm:p-4">
          <div className="bg-background border border-border rounded-xl max-w-2xl w-full max-h-[92vh] overflow-y-auto p-4 sm:p-6 shadow-2xl space-y-5">
            <div className="flex items-center justify-between pb-4 border-b border-border">
              <div>
                <h2 className="text-sm sm:text-base font-semibold uppercase tracking-widest text-text-primary">
                  Confirm &amp; Place Custom Order
                </h2>
                <p className="text-xs text-text-secondary mt-0.5">
                  {title || category?.name} • {selectedColor?.name} • Exported at 300 DPI
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsOrderModalOpen(false)}
                className="p-1.5 rounded text-text-muted hover:text-text-primary cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Exported Placements Summary */}
            <div className="space-y-2">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-text-muted">
                Exported 300 DPI Placements ({exportedPlacements.length})
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {exportedPlacements.map((exp) => (
                  <div
                    key={exp.placement}
                    className="flex items-center gap-3 p-2.5 rounded-lg border border-border bg-surface"
                  >
                    <img
                      src={exp.mockup_link}
                      alt={exp.placement}
                      className="w-14 h-14 rounded object-contain bg-white border border-border-light"
                    />
                    <div className="text-xs min-w-0">
                      <div className="font-semibold uppercase tracking-wider text-accent-dark">{exp.placement}</div>
                      <div className="text-text-primary font-medium">
                        {exp.width_inches}&quot; × {exp.height_inches}&quot; @ {exp.dpi || 300} DPI
                      </div>
                      <div className="text-[10px] text-text-muted truncate">
                        {exp.width_px}×{exp.height_px}px •{' '}
                        {exp.file_size_bytes >= 1024 * 1024
                          ? `${(exp.file_size_bytes / (1024 * 1024)).toFixed(2)} MB`
                          : `${(exp.file_size_bytes / 1024).toFixed(0)} KB`}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {orderError && (
              <div className="p-3 rounded-lg bg-error-light border border-error/30 text-error text-xs font-medium">
                {orderError}
              </div>
            )}

            <form onSubmit={handleConfirmUnifiedOrder} className="space-y-5">
              {/* Size & Quantity */}
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="block font-semibold uppercase tracking-wider text-[11px] text-text-secondary mb-1">
                    Size
                  </label>
                  <select
                    value={selectedSize?.id || ''}
                    onChange={(e) => {
                      const chosen = (category?.sizes || []).find(
                        (s) => String(s.id) === e.target.value
                      );
                      if (chosen) setSelectedSize(chosen);
                    }}
                    className="w-full px-3 py-2 rounded-lg border border-border bg-background text-text-primary"
                  >
                    {(category?.sizes || []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block font-semibold uppercase tracking-wider text-[11px] text-text-secondary mb-1">
                    Quantity
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={quantity}
                    onChange={(e) => setQuantity(Math.max(1, Math.min(50, Number(e.target.value) || 1)))}
                    className="w-full px-3 py-2 rounded-lg border border-border bg-background text-text-primary"
                  />
                </div>
              </div>

              {/* Payment Method Cards */}
              <div className="space-y-2 text-xs">
                <label className="block font-semibold uppercase tracking-wider text-[11px] text-text-secondary">
                  Payment Method
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <button
                    type="button"
                    onClick={() => setGateway('Prepaid')}
                    className={`p-3 rounded-lg border text-left transition-all cursor-pointer flex items-center justify-between gap-2 ${
                      gateway === 'Prepaid'
                        ? 'border-accent bg-secondary/60 ring-1 ring-accent/30'
                        : 'border-border bg-background hover:border-accent/50'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <CreditCard className="w-4 h-4 text-accent-dark shrink-0" />
                      <div className="min-w-0">
                        <div className="font-semibold text-text-primary truncate">Prepaid (UPI / Cards)</div>
                        <div className="text-[10px] text-text-muted">Instant verification</div>
                      </div>
                    </div>
                    <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-success-light text-success">
                      No extra fee
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setGateway('COD')}
                    className={`p-3 rounded-lg border text-left transition-all cursor-pointer flex items-center justify-between gap-2 ${
                      gateway === 'COD'
                        ? 'border-accent bg-secondary/60 ring-1 ring-accent/30'
                        : 'border-border bg-background hover:border-accent/50'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-text-primary truncate">Cash on Delivery (COD)</div>
                      <div className="text-[10px] text-text-muted">Pay when delivered</div>
                    </div>
                    <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300">
                      +₹40
                    </span>
                  </button>
                </div>
              </div>

              {/* Shipping Method Toggle */}
              <div className="space-y-2 text-xs">
                <label className="block font-semibold uppercase tracking-wider text-[11px] text-text-secondary">
                  Shipping Method
                </label>
                <div className="grid grid-cols-2 gap-2.5">
                  <button
                    type="button"
                    onClick={() => setAirShipping(false)}
                    className={`p-2.5 rounded-lg border text-left transition-all cursor-pointer flex items-center justify-between ${
                      !airShipping
                        ? 'border-accent bg-secondary/60 ring-1 ring-accent/30'
                        : 'border-border bg-background hover:border-accent/50'
                    }`}
                  >
                    <div>
                      <div className="font-semibold text-text-primary">Standard (Surface)</div>
                      <div className="text-[10px] text-text-muted">5–7 business days</div>
                    </div>
                    <span className="font-semibold text-text-primary">₹50</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setAirShipping(true)}
                    className={`p-2.5 rounded-lg border text-left transition-all cursor-pointer flex items-center justify-between ${
                      airShipping
                        ? 'border-accent bg-secondary/60 ring-1 ring-accent/30'
                        : 'border-border bg-background hover:border-accent/50'
                    }`}
                  >
                    <div>
                      <div className="font-semibold text-text-primary">Express (Air)</div>
                      <div className="text-[10px] text-text-muted">2–4 business days</div>
                    </div>
                    <span className="font-semibold text-text-primary">₹63.70</span>
                  </button>
                </div>
              </div>

              {/* Saved Delivery Address Selector */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-semibold uppercase tracking-[0.18em] text-text-muted flex items-center gap-1.5">
                    <MapPin className="w-3.5 h-3.5 text-accent" /> Delivery Address
                  </span>
                  {addresses.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setShowNewAddressForm((v) => !v)}
                      className="text-xs font-semibold text-accent-dark hover:underline flex items-center gap-1 cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      {showNewAddressForm ? 'Use Saved Address' : 'Add New Address'}
                    </button>
                  )}
                </div>

                {loadingAddresses ? (
                  <div className="flex items-center gap-2 text-xs text-text-secondary py-3">
                    <Loader2 className="w-4 h-4 animate-spin text-accent" /> Loading saved addresses...
                  </div>
                ) : !showNewAddressForm && addresses.length > 0 ? (
                  <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                    {addresses.map((addr) => (
                      <label
                        key={addr.id}
                        className={`flex items-start gap-3 p-3 rounded-lg border cursor-pointer transition-colors text-xs ${
                          selectedAddressId === addr.id
                            ? 'border-accent bg-secondary/50'
                            : 'border-border hover:border-accent/50'
                        }`}
                      >
                        <input
                          type="radio"
                          name="delivery_address"
                          checked={selectedAddressId === addr.id}
                          onChange={() => setSelectedAddressId(addr.id)}
                          className="mt-0.5 accent-accent"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="font-semibold text-text-primary flex items-center gap-2">
                            <span>{addr.full_name}</span>
                            {addr.is_default && (
                              <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 border border-accent/40 bg-background text-accent-dark font-semibold">
                                Default
                              </span>
                            )}
                          </div>
                          <div className="text-text-secondary mt-0.5">{addr.phone}</div>
                          <div className="text-text-secondary mt-0.5">
                            {addr.address_line_1}
                            {addr.address_line_2 ? `, ${addr.address_line_2}` : ''}, {addr.city},{' '}
                            {addr.state} — {addr.pincode}
                          </div>
                        </div>
                      </label>
                    ))}
                  </div>
                ) : (
                  <div className="p-4 rounded-lg border border-border bg-surface space-y-3 text-xs">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="block font-medium mb-1">Full Name *</label>
                        <input
                          required
                          value={newAddress.full_name}
                          onChange={(e) => setNewAddress({ ...newAddress, full_name: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-border bg-background"
                        />
                      </div>
                      <div>
                        <label className="block font-medium mb-1">Phone (10 digits) *</label>
                        <input
                          required
                          value={newAddress.phone}
                          onChange={(e) => setNewAddress({ ...newAddress, phone: e.target.value })}
                          placeholder="9876543210"
                          className="w-full px-3 py-2 rounded-lg border border-border bg-background"
                        />
                      </div>
                      <div className="sm:col-span-2">
                        <label className="block font-medium mb-1">Address Line 1 *</label>
                        <input
                          required
                          value={newAddress.address_line_1}
                          onChange={(e) =>
                            setNewAddress({ ...newAddress, address_line_1: e.target.value })
                          }
                          className="w-full px-3 py-2 rounded-lg border border-border bg-background"
                        />
                      </div>
                      <div className="sm:col-span-2">
                        <label className="block font-medium mb-1">Address Line 2</label>
                        <input
                          value={newAddress.address_line_2}
                          onChange={(e) =>
                            setNewAddress({ ...newAddress, address_line_2: e.target.value })
                          }
                          className="w-full px-3 py-2 rounded-lg border border-border bg-background"
                        />
                      </div>
                      <div>
                        <label className="block font-medium mb-1">City *</label>
                        <input
                          required
                          value={newAddress.city}
                          onChange={(e) => setNewAddress({ ...newAddress, city: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-border bg-background"
                        />
                      </div>
                      <div>
                        <label className="block font-medium mb-1">State *</label>
                        <input
                          required
                          value={newAddress.state}
                          onChange={(e) => setNewAddress({ ...newAddress, state: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-border bg-background"
                        />
                      </div>
                      <div>
                        <label className="block font-medium mb-1">PIN Code *</label>
                        <input
                          required
                          value={newAddress.pincode}
                          onChange={(e) => setNewAddress({ ...newAddress, pincode: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-border bg-background"
                        />
                      </div>
                      <div className="flex items-center pt-5">
                        <label className="flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={newAddress.is_default}
                            onChange={(e) =>
                              setNewAddress({ ...newAddress, is_default: e.target.checked })
                            }
                            className="accent-accent"
                          />
                          <span className="font-medium">Save as default address</span>
                        </label>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Exact Price Breakdown */}
              <div
                className={`rounded-lg bg-surface border border-border p-4 space-y-1.5 text-xs transition-opacity ${
                  isCheckoutPricingLoading ? 'opacity-70 animate-pulse' : ''
                }`}
              >
                <div className="flex justify-between text-text-secondary">
                  <span>
                    Base Garment ({qtyNum} × {formatExactPrice(baseUnitDisplay)})
                  </span>
                  <span className="font-medium text-text-primary">{formatExactPrice(baseGarmentTotal)}</span>
                </div>
                <div className="flex justify-between text-text-secondary gap-3">
                  <span className="truncate">
                    Custom Print Charges
                    {(activePricing?.placements_breakdown || []).length > 0 && (
                      <span className="text-[11px] text-text-muted ml-1">
                        (
                        {(activePricing.placements_breakdown || [])
                          .map((p) =>
                            `${String(p.zone || '').replace(/_/g, ' ')} ${Number(p.width_in || 0).toFixed(2)}"×${Number(p.height_in || 0).toFixed(2)}"`
                          )
                          .join(', ')}
                        )
                      </span>
                    )}
                  </span>
                  <span className="font-medium text-text-primary shrink-0">{formatExactPrice(printTotal)}</span>
                </div>
                <div className="flex justify-between text-text-secondary">
                  <span>GST ({gstPercent}%)</span>
                  <span className="font-medium text-text-primary">{formatExactPrice(gstAmount)}</span>
                </div>
                <div className="flex justify-between text-text-secondary">
                  <span>Shipping ({airShipping ? 'Express Air' : 'Standard Surface'})</span>
                  <span className="font-medium text-text-primary">{formatExactPrice(shippingCost)}</span>
                </div>
                {gateway === 'COD' && (
                  <div className="flex justify-between text-amber-800 font-medium">
                    <span>COD Handling Fee</span>
                    <span>+{formatExactPrice(codFee)}</span>
                  </div>
                )}
                <div className="flex justify-between font-semibold text-sm text-text-primary border-t border-border pt-2">
                  <span>Total</span>
                  <span data-testid="checkout-modal-total">{formatExactPrice(orderTotal)}</span>
                </div>
              </div>

              <div className="flex flex-col-reverse sm:flex-row justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setIsOrderModalOpen(false)}
                  className="px-4 py-2.5 rounded-lg border border-border text-xs font-semibold uppercase tracking-wider text-text-primary cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingOrder || isSavingAddress}
                  className="px-5 py-2.5 rounded-lg bg-primary hover:bg-accent text-background hover:text-primary text-xs font-semibold uppercase tracking-wider flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50 transition-all"
                >
                  {isSubmittingOrder || isSavingAddress ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <PackageCheck className="w-4 h-4" />
                  )}
                  <span>
                    {isSubmittingOrder
                      ? gateway === 'Prepaid'
                        ? 'Processing Payment...'
                        : 'Placing Order...'
                      : gateway === 'Prepaid'
                        ? `Pay ${formatExactPrice(orderTotal)} & Place Order`
                        : `Confirm & Place Order (COD · ${formatExactPrice(orderTotal)})`}
                  </span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
