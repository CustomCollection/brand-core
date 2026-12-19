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
import { FREE_SHIPPING_THRESHOLD, SHIPPING_CHARGE } from '@/lib/constants';
import { formatPrice } from '@/lib/utils';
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

  // Unified Checkout state
  const [isExportingOrder, setIsExportingOrder] = useState(false);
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
    const asset = await uploadArtworkFile(file);
    if (canvasRef.current && asset?.image_url) {
      canvasRef.current.addArtwork(
        asset.image_url,
        asset.width_px || 1200,
        asset.height_px || 1200
      );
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

  const handleUseAIArtwork = (imageUrl, widthPx = 1024, heightPx = 1024) => {
    if (canvasRef.current && imageUrl) {
      canvasRef.current.addArtwork(imageUrl, widthPx, heightPx);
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

  // Export 300 DPI PNGs + composite mockups and open unified Checkout Modal
  const handleProceedToOrder = async () => {
    if (!canvasRef.current || !category) return;
    setIsExportingOrder(true);
    setOrderError('');

    try {
      await handleSaveDesign();

      const colorHex = selectedColor?.canvas_hex || selectedColor?.hex_code || '#FFFFFF';
      const activeList = (category.placements || []).filter(
        (p) => placementsState[p.placement]?.hasArtwork
      );

      if (activeList.length === 0) {
        alert('Please place at least one artwork on the garment before ordering.');
        setIsExportingOrder(false);
        return;
      }

      const results = [];
      for (const pCfg of activeList) {
        const pData = placementsState[pCfg.placement];
        const { designBlob, mockupBlob, widthInches, heightInches } =
          await canvasRef.current.exportPlacementAssets(pCfg, pData, colorHex);
        const uploaded = await exportPlacementFiles(
          pCfg.placement,
          designBlob,
          mockupBlob,
          widthInches,
          heightInches
        );
        results.push(uploaded);
      }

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

  const handleConfirmUnifiedOrder = async (e) => {
    e.preventDefault();
    setOrderError('');

    let addrId = selectedAddressId;
    if (showNewAddressForm || !addrId) {
      addrId = await handleSaveNewAddress();
      if (!addrId) return;
    }

    setIsSubmittingOrder(true);
    try {
      const res = await submitUnifiedOrder({
        address_id: addrId,
        size_id: selectedSize?.id || null,
        quantity: Number(quantity) || 1,
        gateway,
        idempotency_key: idempotencyKey,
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

  const unitPrice = Number(category?.base_price || 0);
  const subtotal = unitPrice * (Number(quantity) || 1);
  const shippingCost = subtotal >= FREE_SHIPPING_THRESHOLD ? 0 : SHIPPING_CHARGE;
  const orderTotal = subtotal + shippingCost;

  if (authLoading || !user || isLoading) {
    return (
      <div className="min-h-[75vh] flex flex-col items-center justify-center p-8 pt-28">
        <Loader2 className="w-10 h-10 animate-spin text-orange-500 mb-4" />
        <p className="text-sm font-semibold text-neutral-600 dark:text-neutral-400">
          {authLoading || !user ? 'Checking account access...' : 'Loading Custom Design Studio...'}
        </p>
      </div>
    );
  }

  if (error && !session) {
    return (
      <div className="min-h-[70vh] flex flex-col items-center justify-center p-8 pt-28 max-w-md mx-auto text-center">
        <div className="w-12 h-12 rounded-full bg-red-100 text-red-600 flex items-center justify-center mb-4">
          <AlertCircle className="w-6 h-6" />
        </div>
        <h2 className="text-lg font-bold mb-2">Design Unavailable</h2>
        <p className="text-xs text-neutral-500 mb-6">{error}</p>
        <Link
          href="/design"
          className="px-5 py-2.5 rounded-xl bg-neutral-900 text-white text-xs font-bold uppercase tracking-wider"
        >
          Return to Design Studio
        </Link>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-neutral-100/60 dark:bg-neutral-950 pt-20 sm:pt-24 pb-16">
      {/* Studio Sub-Header Bar */}
      <div className="bg-white dark:bg-neutral-900 border-b border-neutral-200 dark:border-neutral-800 sticky top-20 sm:top-24 z-30 shadow-xs">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <Link
              href="/design"
              className="p-2 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-600 dark:text-neutral-300 transition-colors flex items-center gap-1.5 text-xs font-semibold shrink-0"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>Studio</span>
            </Link>

            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
              placeholder="Design title..."
              aria-label="Design Title"
              className="min-w-[180px] sm:w-72 px-3 py-1.5 rounded-lg border border-neutral-200 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-800 text-xs sm:text-sm font-bold text-neutral-900 dark:text-neutral-100 focus:outline-hidden focus:border-orange-500"
            />
          </div>

          <div className="hidden lg:block text-center truncate">
            <span className="text-xs text-neutral-500 font-semibold">
              {category?.name} • {selectedColor?.name || 'White'} • Size {selectedSize?.name || 'M'}
            </span>
          </div>

          <div className="flex items-center gap-3">
            {lastSavedAt && saveStatus !== 'saving' && (
              <span className="hidden sm:inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-600 dark:text-emerald-400">
                <Check className="w-3.5 h-3.5" /> Saved at {lastSavedAt}
              </span>
            )}
            <button
              type="button"
              disabled={isSaving}
              onClick={handleSaveDesign}
              className="py-2 px-4 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-bold uppercase tracking-wider flex items-center gap-1.5 shadow-sm transition-all cursor-pointer disabled:opacity-50"
            >
              {isSaving ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Save className="w-4 h-4" />
              )}
              <span>{isSaving ? 'Saving...' : 'Save Design'}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Main Studio Body */}
      <main className="max-w-7xl mx-auto px-2 sm:px-4 lg:px-8 py-6">
        <div className="flex flex-col lg:flex-row gap-6 items-start justify-center">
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

      {/* Unified Platform Order Checkout Modal */}
      {isOrderModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 rounded-2xl max-w-2xl w-full max-h-[92vh] overflow-y-auto p-6 shadow-2xl space-y-5">
            <div className="flex items-center justify-between pb-4 border-b border-neutral-200 dark:border-neutral-800">
              <div>
                <h2 className="text-base font-extrabold text-neutral-900 dark:text-neutral-100">
                  Confirm &amp; Place Custom Order
                </h2>
                <p className="text-xs text-neutral-500">
                  {title || category?.name} • {selectedColor?.name} • Print files exported at 300 DPI
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsOrderModalOpen(false)}
                className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Exported Placements Summary */}
            <div className="space-y-2">
              <div className="text-[11px] font-bold uppercase tracking-wider text-neutral-400">
                Exported 300 DPI Placements ({exportedPlacements.length})
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {exportedPlacements.map((exp) => (
                  <div
                    key={exp.placement}
                    className="flex items-center gap-3 p-2.5 rounded-xl border border-neutral-200 dark:border-neutral-800 bg-neutral-50 dark:bg-neutral-800/40"
                  >
                    <img
                      src={exp.mockup_link}
                      alt={exp.placement}
                      className="w-14 h-14 rounded-lg object-contain bg-white border"
                    />
                    <div className="text-xs min-w-0">
                      <div className="font-bold uppercase text-orange-600">{exp.placement}</div>
                      <div className="text-neutral-600 dark:text-neutral-300">
                        {exp.width_inches}&quot; × {exp.height_inches}&quot; @ {exp.dpi || 300} DPI
                      </div>
                      <div className="text-[10px] text-neutral-400 truncate">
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
              <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium">
                {orderError}
              </div>
            )}

            <form onSubmit={handleConfirmUnifiedOrder} className="space-y-5">
              {/* Size, Quantity & Payment */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                <div>
                  <label className="block font-bold text-neutral-600 dark:text-neutral-300 mb-1">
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
                    className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                  >
                    {(category?.sizes || []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block font-bold text-neutral-600 dark:text-neutral-300 mb-1">
                    Quantity
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={quantity}
                    onChange={(e) => setQuantity(Math.max(1, Math.min(50, Number(e.target.value) || 1)))}
                    className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                  />
                </div>

                <div>
                  <label className="block font-bold text-neutral-600 dark:text-neutral-300 mb-1">
                    Payment Method
                  </label>
                  <div className="relative">
                    <CreditCard className="w-3.5 h-3.5 text-neutral-400 absolute left-3 top-2.5 pointer-events-none" />
                    <select
                      value={gateway}
                      onChange={(e) => setGateway(e.target.value)}
                      className="w-full pl-8 pr-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                    >
                      <option value="Prepaid">Prepaid</option>
                      <option value="COD">Cash on Delivery (COD)</option>
                    </select>
                  </div>
                </div>
              </div>

              {/* Saved Delivery Address Selector */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-neutral-400 flex items-center gap-1.5">
                    <MapPin className="w-3.5 h-3.5 text-orange-500" /> Delivery Address
                  </span>
                  {addresses.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setShowNewAddressForm((v) => !v)}
                      className="text-xs font-bold text-orange-600 hover:underline flex items-center gap-1 cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      {showNewAddressForm ? 'Use Saved Address' : 'Add New Address'}
                    </button>
                  )}
                </div>

                {loadingAddresses ? (
                  <div className="flex items-center gap-2 text-xs text-neutral-500 py-3">
                    <Loader2 className="w-4 h-4 animate-spin" /> Loading saved addresses...
                  </div>
                ) : !showNewAddressForm && addresses.length > 0 ? (
                  <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                    {addresses.map((addr) => (
                      <label
                        key={addr.id}
                        className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition-colors text-xs ${
                          selectedAddressId === addr.id
                            ? 'border-orange-500 bg-orange-50/40 dark:bg-orange-950/20'
                            : 'border-neutral-200 dark:border-neutral-800 hover:border-neutral-300'
                        }`}
                      >
                        <input
                          type="radio"
                          name="delivery_address"
                          checked={selectedAddressId === addr.id}
                          onChange={() => setSelectedAddressId(addr.id)}
                          className="mt-0.5 accent-orange-500"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="font-bold text-neutral-900 dark:text-neutral-100 flex items-center gap-2">
                            <span>{addr.full_name}</span>
                            {addr.is_default && (
                              <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-orange-100 text-orange-700 font-bold">
                                Default
                              </span>
                            )}
                          </div>
                          <div className="text-neutral-500 mt-0.5">{addr.phone}</div>
                          <div className="text-neutral-600 dark:text-neutral-300 mt-0.5">
                            {addr.address_line_1}
                            {addr.address_line_2 ? `, ${addr.address_line_2}` : ''}, {addr.city},{' '}
                            {addr.state} — {addr.pincode}
                          </div>
                        </div>
                      </label>
                    ))}
                  </div>
                ) : (
                  <div className="p-4 rounded-xl border border-neutral-200 dark:border-neutral-800 bg-neutral-50/60 dark:bg-neutral-800/30 space-y-3 text-xs">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="block font-semibold mb-1">Full Name *</label>
                        <input
                          required
                          value={newAddress.full_name}
                          onChange={(e) => setNewAddress({ ...newAddress, full_name: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold mb-1">Phone (10 digits) *</label>
                        <input
                          required
                          value={newAddress.phone}
                          onChange={(e) => setNewAddress({ ...newAddress, phone: e.target.value })}
                          placeholder="9876543210"
                          className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                        />
                      </div>
                      <div className="sm:col-span-2">
                        <label className="block font-semibold mb-1">Address Line 1 *</label>
                        <input
                          required
                          value={newAddress.address_line_1}
                          onChange={(e) =>
                            setNewAddress({ ...newAddress, address_line_1: e.target.value })
                          }
                          className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                        />
                      </div>
                      <div className="sm:col-span-2">
                        <label className="block font-semibold mb-1">Address Line 2</label>
                        <input
                          value={newAddress.address_line_2}
                          onChange={(e) =>
                            setNewAddress({ ...newAddress, address_line_2: e.target.value })
                          }
                          className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold mb-1">City *</label>
                        <input
                          required
                          value={newAddress.city}
                          onChange={(e) => setNewAddress({ ...newAddress, city: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold mb-1">State *</label>
                        <input
                          required
                          value={newAddress.state}
                          onChange={(e) => setNewAddress({ ...newAddress, state: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold mb-1">PIN Code *</label>
                        <input
                          required
                          value={newAddress.pincode}
                          onChange={(e) => setNewAddress({ ...newAddress, pincode: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800"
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
                            className="accent-orange-500"
                          />
                          <span className="font-semibold">Save as default address</span>
                        </label>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Price Summary */}
              <div className="rounded-xl bg-neutral-50 dark:bg-neutral-800/50 border border-neutral-200 dark:border-neutral-800 p-4 space-y-1.5 text-xs">
                <div className="flex justify-between text-neutral-600 dark:text-neutral-300">
                  <span>
                    Subtotal ({quantity} × {formatPrice(unitPrice)})
                  </span>
                  <span>{formatPrice(subtotal)}</span>
                </div>
                <div className="flex justify-between text-neutral-600 dark:text-neutral-300">
                  <span>Shipping</span>
                  <span className={shippingCost === 0 ? 'text-emerald-600 font-bold' : ''}>
                    {shippingCost === 0 ? 'Free' : formatPrice(shippingCost)}
                  </span>
                </div>
                <div className="flex justify-between font-extrabold text-sm text-neutral-900 dark:text-neutral-100 border-t border-neutral-200 dark:border-neutral-700 pt-2">
                  <span>Total</span>
                  <span>{formatPrice(orderTotal)}</span>
                </div>
              </div>

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setIsOrderModalOpen(false)}
                  className="px-4 py-2.5 rounded-xl border border-neutral-300 dark:border-neutral-700 text-xs font-bold cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingOrder || isSavingAddress}
                  className="px-5 py-2.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-bold flex items-center gap-2 cursor-pointer disabled:opacity-50"
                >
                  {isSubmittingOrder || isSavingAddress ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <PackageCheck className="w-4 h-4" />
                  )}
                  <span>
                    {isSubmittingOrder ? 'Placing Order...' : 'Confirm & Place Order'}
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
