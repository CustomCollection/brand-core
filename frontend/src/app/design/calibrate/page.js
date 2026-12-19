'use client';

import { useEffect, useRef, useState, useCallback, useMemo } from 'react';
import Link from 'next/link';
import { ArrowLeft, Save, Check, Loader2, Eye, EyeOff, Lock } from 'lucide-react';
import { apiGet, apiPost } from '@/lib/api';
import { DESIGN_ENDPOINTS } from '@/lib/designEndpoints';

const IS_DEV =
  process.env.NODE_ENV === 'development' ||
  process.env.NEXT_PUBLIC_ENABLE_CALIBRATOR === 'true';

const LOGICAL_WIDTH = 600;

function loadFabricImage(lib, url) {
  return new Promise((resolve) => {
    if (!url) {
      resolve(null);
      return;
    }
    lib.Image.fromURL(
      url,
      (img, isError) => resolve(isError ? null : img),
      { crossOrigin: 'anonymous' }
    );
  });
}

export default function PlacementCalibratorPage() {
  const [categories, setCategories] = useState([]);
  const [selectedSlug, setSelectedSlug] = useState('');
  const [categoryDetail, setCategoryDetail] = useState(null);
  const [selectedPlacementCode, setSelectedPlacementCode] = useState('fr');
  const [printArea, setPrintArea] = useState({ x: 0.3, y: 0.22, w: 0.4, h: 0.5 });
  const [showSampleLogo, setShowSampleLogo] = useState(true);
  const [previewHex, setPreviewHex] = useState('#0E1824');
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState('');

  const [fabricLib, setFabricLib] = useState(null);
  const canvasElRef = useRef(null);
  const fabricCanvasRef = useRef(null);
  const boxRectRef = useRef(null);
  const logoGroupRef = useRef(null);

  useEffect(() => {
    if (!IS_DEV) return;
    import('fabric').then((m) => {
      const lib = m.fabric || m.default || m;
      lib.textureSize = 4096;
      setFabricLib(lib);
    });
  }, []);

  useEffect(() => {
    if (!IS_DEV) return;
    apiGet(DESIGN_ENDPOINTS.CATALOG.CATEGORIES)
      .then((data) => {
        const list = data?.results || (Array.isArray(data) ? data : []);
        setCategories(list);
        if (list.length > 0) setSelectedSlug(list[0].slug);
      })
      .finally(() => setIsLoading(false));
  }, []);

  useEffect(() => {
    if (!IS_DEV || !selectedSlug) return;
    apiGet(DESIGN_ENDPOINTS.CATALOG.CATEGORY_DETAIL(selectedSlug)).then((detail) => {
      setCategoryDetail(detail);
      const pls = detail?.placements || [];
      if (pls.length > 0) {
        const first = pls.find((p) => p.placement === selectedPlacementCode) || pls[0];
        setSelectedPlacementCode(first.placement);
        setPrintArea(first.printArea);
      }
      const navy = detail?.colors?.find((c) => c.name === 'Navy Blue') || detail?.colors?.[0];
      if (navy) setPreviewHex(navy.canvas_hex || navy.hex_code || '#0E1824');
    });
  }, [selectedSlug]); // eslint-disable-line react-hooks/exhaustive-deps

  const activePlacementCfg = useMemo(() => {
    return (
      categoryDetail?.placements?.find((p) => p.placement === selectedPlacementCode) || null
    );
  }, [categoryDetail, selectedPlacementCode]);

  const canvasSize = activePlacementCfg?.canvasSize || { width: 1200, height: 1200 };
  const logicalW = LOGICAL_WIDTH;
  const logicalH = Math.max(
    300,
    Math.round((LOGICAL_WIDTH * (canvasSize.height || 1200)) / (canvasSize.width || 1200))
  );
  const maxInches = activePlacementCfg?.maxInches || { w: 14, h: 18 };

  // Compute exact normalized height from normalized width while preserving maxInches physical aspect
  const lockHeightFromWidth = useCallback(
    (wNorm) => {
      const targetPixelAspect = maxInches.w / Math.max(0.1, maxInches.h);
      const wPx = wNorm * logicalW;
      const hPx = wPx / targetPixelAspect;
      return Number((hPx / logicalH).toFixed(4));
    },
    [logicalW, logicalH, maxInches.w, maxInches.h]
  );

  // Sync sample logo center inside boxRect
  const syncLogoInsideBox = useCallback(
    (canvas, rect) => {
      const logo = logoGroupRef.current;
      if (!canvas || !rect || !logo) return;
      const bw = rect.getScaledWidth();
      const bh = rect.getScaledHeight();
      const side = Math.min(bw, bh) * 0.62;
      const baseSize = logo.width || 200;
      logo.set({
        left: rect.left + bw / 2,
        top: rect.top + bh / 2,
        scaleX: side / baseSize,
        scaleY: side / baseSize,
        visible: showSampleLogo,
      });
      canvas.requestRenderAll();
    },
    [showSampleLogo]
  );

  // Initialize Fabric canvas whenever category/placement changes
  useEffect(() => {
    if (!IS_DEV || !fabricLib || !canvasElRef.current || !activePlacementCfg) return;
    let cancelled = false;

    if (fabricCanvasRef.current) {
      fabricCanvasRef.current.dispose();
      fabricCanvasRef.current = null;
    }

    const canvas = new fabricLib.Canvas(canvasElRef.current, {
      width: logicalW,
      height: logicalH,
      selection: false,
      preserveObjectStacking: true,
      backgroundColor: '#FFFFFF',
    });
    fabricCanvasRef.current = canvas;

    const layers = activePlacementCfg.layers || {};
    const pa = activePlacementCfg.printArea || { x: 0.3, y: 0.22, w: 0.4, h: 0.5 };
    setPrintArea(pa);

    const setup = async () => {
      const [baseImg, maskImg, shadowImg, hlImg] = await Promise.all([
        loadFabricImage(fabricLib, layers.base || ''),
        loadFabricImage(fabricLib, layers.mask || ''),
        loadFabricImage(fabricLib, layers.shadow || ''),
        loadFabricImage(fabricLib, layers.highlight || ''),
      ]);
      if (cancelled || fabricCanvasRef.current !== canvas) return;

      const scaleBg = (img, extra = {}) => {
        if (!img) return null;
        img.set({
          left: 0,
          top: 0,
          scaleX: logicalW / (img.width || logicalW),
          scaleY: logicalH / (img.height || logicalH),
          selectable: false,
          evented: false,
          ...extra,
        });
        return img;
      };

      if (baseImg) canvas.add(scaleBg(baseImg));
      if (maskImg) {
        scaleBg(maskImg);
        maskImg.filters = [
          new fabricLib.Image.filters.BlendColor({
            color: previewHex,
            mode: 'multiply',
            alpha: 1.0,
          }),
        ];
        maskImg.applyFilters();
        canvas.add(maskImg);
      }
      if (shadowImg) canvas.add(scaleBg(shadowImg, { globalCompositeOperation: 'multiply' }));
      if (hlImg) canvas.add(scaleBg(hlImg, { globalCompositeOperation: 'screen', opacity: 0.2 }));

      // Sample square logo inside printArea
      const circle = new fabricLib.Circle({
        radius: 100,
        fill: '#f97316',
        stroke: '#ffffff',
        strokeWidth: 8,
        originX: 'center',
        originY: 'center',
      });
      const innerSq = new fabricLib.Rect({
        width: 86,
        height: 86,
        fill: '#ffffff',
        originX: 'center',
        originY: 'center',
      });
      const logoGroup = new fabricLib.Group([circle, innerSq], {
        originX: 'center',
        originY: 'center',
        selectable: false,
        evented: false,
        visible: showSampleLogo,
      });
      logoGroupRef.current = logoGroup;
      canvas.add(logoGroup);

      // Draggable, aspect-locked printArea rect
      const rect = new fabricLib.Rect({
        left: pa.x * logicalW,
        top: pa.y * logicalH,
        width: pa.w * logicalW,
        height: pa.h * logicalH,
        fill: 'rgba(239, 68, 68, 0.10)',
        stroke: '#ef4444',
        strokeWidth: 2.5,
        strokeDashArray: [10, 6],
        strokeUniform: true,
        cornerColor: '#ef4444',
        cornerStrokeColor: '#ffffff',
        cornerSize: 11,
        transparentCorners: false,
        lockRotation: true,
        lockScalingFlip: true,
        lockUniScaling: true,
        hasRotatingPoint: false,
      });
      rect.setControlsVisibility({
        mt: false,
        mb: false,
        ml: false,
        mr: false,
        mtr: false,
      });

      boxRectRef.current = rect;
      canvas.add(rect);
      canvas.setActiveObject(rect);
      syncLogoInsideBox(canvas, rect);

      const emitBoxState = () => {
        const curW = rect.getScaledWidth();
        const curH = rect.getScaledHeight();
        const nx = Number(Math.max(0, Math.min(0.95, rect.left / logicalW)).toFixed(4));
        const ny = Number(Math.max(0, Math.min(0.95, rect.top / logicalH)).toFixed(4));
        const nw = Number(Math.max(0.03, Math.min(0.95, curW / logicalW)).toFixed(4));
        const nh = Number(Math.max(0.03, Math.min(0.95, curH / logicalH)).toFixed(4));
        setPrintArea({ x: nx, y: ny, w: nw, h: nh });
        syncLogoInsideBox(canvas, rect);
      };

      rect.on('moving', emitBoxState);
      rect.on('scaling', emitBoxState);
      rect.on('modified', emitBoxState);
      canvas.requestRenderAll();
    };

    setup();

    return () => {
      cancelled = true;
      canvas.dispose();
      fabricCanvasRef.current = null;
      boxRectRef.current = null;
      logoGroupRef.current = null;
    };
  }, [fabricLib, activePlacementCfg, logicalW, logicalH, previewHex]); // eslint-disable-line react-hooks/exhaustive-deps

  // Update logo visibility when toggled
  useEffect(() => {
    const canvas = fabricCanvasRef.current;
    const rect = boxRectRef.current;
    if (canvas && rect) syncLogoInsideBox(canvas, rect);
  }, [showSampleLogo, syncLogoInsideBox]);

  // Apply numeric nudge from inputs onto Fabric rect
  const handleNumericChange = (field, rawVal) => {
    const val = Number(rawVal);
    if (Number.isNaN(val)) return;
    let next = { ...printArea, [field]: val };
    if (field === 'w') {
      next.h = lockHeightFromWidth(val);
    }
    setPrintArea(next);

    const rect = boxRectRef.current;
    const canvas = fabricCanvasRef.current;
    if (rect && canvas) {
      rect.set({
        left: next.x * logicalW,
        top: next.y * logicalH,
        scaleX: 1,
        scaleY: 1,
        width: next.w * logicalW,
        height: next.h * logicalH,
      });
      rect.setCoords();
      syncLogoInsideBox(canvas, rect);
    }
  };

  const handleSave = async () => {
    if (!categoryDetail || !activePlacementCfg) return;
    setIsSaving(true);
    setSaveMessage('');
    try {
      const res = await apiPost(DESIGN_ENDPOINTS.CATALOG.CALIBRATE_PLACEMENT, {
        category_slug: categoryDetail.slug,
        placement: activePlacementCfg.placement,
        printArea,
        maxInches,
      });
      // Update local categoryDetail copy
      setCategoryDetail((prev) => ({
        ...prev,
        placements: prev.placements.map((p) =>
          p.placement === activePlacementCfg.placement ? { ...p, printArea } : p
        ),
      }));
      setSaveMessage(res.message || 'Saved to DB & catalog_config.json');
      setTimeout(() => setSaveMessage(''), 3500);
    } catch (err) {
      alert(err.message || 'Failed to save placement.');
    } finally {
      setIsSaving(false);
    }
  };

  if (!IS_DEV) {
    return (
      <div className="min-h-[70vh] flex flex-col items-center justify-center p-8 text-center">
        <Lock className="w-10 h-10 text-neutral-400 mb-3" />
        <h1 className="text-lg font-bold">Development Only Route</h1>
        <p className="text-xs text-neutral-500 mt-1">
          The placement calibrator is disabled in production builds.
        </p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-neutral-100 dark:bg-neutral-950 pt-24 pb-10 px-4">
      <div className="max-w-6xl mx-auto space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4 bg-white dark:bg-neutral-900 p-4 rounded-2xl border border-neutral-200 dark:border-neutral-800 shadow-xs">
          <div className="flex items-center gap-3">
            <Link
              href="/design"
              className="p-2 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800 text-xs font-semibold flex items-center gap-1.5"
            >
              <ArrowLeft className="w-4 h-4" /> Studio
            </Link>
            <div>
              <h1 className="text-base font-extrabold">Visual Placement Calibrator (Dev Only)</h1>
              <p className="text-xs text-neutral-500">
                Drag or corner-resize the aspect-locked printArea box and save straight to DB + catalog_config.json.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setShowSampleLogo((v) => !v)}
            className="px-3 py-2 rounded-xl border border-neutral-300 dark:border-neutral-700 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
          >
            {showSampleLogo ? <Eye className="w-4 h-4" /> : <EyeOff className="w-4 h-4" />}
            <span>{showSampleLogo ? 'Hide Test Logo' : 'Show Test Logo'}</span>
          </button>
        </div>

        {isLoading ? (
          <div className="py-20 flex justify-center">
            <Loader2 className="w-8 h-8 animate-spin text-orange-500" />
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            {/* Canvas */}
            <div className="lg:col-span-7 flex justify-center">
              <div
                className="bg-white rounded-3xl shadow-xl border border-neutral-200 overflow-hidden"
                style={{ width: `${logicalW}px`, maxWidth: '100%' }}
              >
                <canvas ref={canvasElRef} />
              </div>
            </div>

            {/* Controls */}
            <div className="lg:col-span-5 bg-white dark:bg-neutral-900 p-6 rounded-3xl border border-neutral-200 dark:border-neutral-800 shadow-xl space-y-5">
              <div>
                <label className="block text-xs font-bold uppercase text-neutral-400 mb-1.5">
                  Category ({categories.length})
                </label>
                <select
                  value={selectedSlug}
                  onChange={(e) => setSelectedSlug(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800 text-sm font-semibold"
                >
                  {categories.map((c) => (
                    <option key={c.slug} value={c.slug}>
                      {c.name} ({c.sku_prefix})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold uppercase text-neutral-400 mb-1.5">
                  Placement View ({categoryDetail?.placements?.length || 0})
                </label>
                <select
                  value={selectedPlacementCode}
                  onChange={(e) => {
                    const code = e.target.value;
                    setSelectedPlacementCode(code);
                    const found = categoryDetail?.placements?.find((p) => p.placement === code);
                    if (found) setPrintArea(found.printArea);
                  }}
                  className="w-full px-3 py-2.5 rounded-xl border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-800 text-sm font-semibold"
                >
                  {(categoryDetail?.placements || []).map((p) => (
                    <option key={p.placement} value={p.placement}>
                      {p.placement_label} ({p.placement}) — {p.maxInches.w}&quot; × {p.maxInches.h}&quot;
                    </option>
                  ))}
                </select>
              </div>

              <div className="p-4 rounded-2xl bg-neutral-50 dark:bg-neutral-800/60 border border-neutral-200 dark:border-neutral-700 space-y-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold uppercase text-neutral-400">
                    Normalized printArea (0.0–1.0)
                  </span>
                  <span className="font-bold text-orange-600">
                    Locked {maxInches.w}&quot; × {maxInches.h}&quot;
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="block font-semibold mb-1">x (left)</label>
                    <input
                      type="number"
                      step="0.005"
                      min="0"
                      max="0.95"
                      value={printArea.x}
                      onChange={(e) => handleNumericChange('x', e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border font-mono bg-white dark:bg-neutral-900"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold mb-1">y (top)</label>
                    <input
                      type="number"
                      step="0.005"
                      min="0"
                      max="0.95"
                      value={printArea.y}
                      onChange={(e) => handleNumericChange('y', e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border font-mono bg-white dark:bg-neutral-900"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold mb-1">w (width)</label>
                    <input
                      type="number"
                      step="0.005"
                      min="0.03"
                      max="0.95"
                      value={printArea.w}
                      onChange={(e) => handleNumericChange('w', e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border font-mono bg-white dark:bg-neutral-900"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold mb-1">h (locked)</label>
                    <input
                      type="number"
                      readOnly
                      value={printArea.h}
                      className="w-full px-2.5 py-1.5 rounded-lg border font-mono bg-neutral-100 dark:bg-neutral-800 text-neutral-500"
                    />
                  </div>
                </div>
              </div>

              <button
                type="button"
                disabled={isSaving}
                onClick={handleSave}
                className="w-full py-3 px-4 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-bold text-xs uppercase tracking-wider flex items-center justify-center gap-2 shadow-md cursor-pointer disabled:opacity-50"
              >
                {isSaving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                <span>Save Placement</span>
              </button>

              {saveMessage && (
                <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-semibold flex items-center gap-2">
                  <Check className="w-4 h-4" />
                  <span>{saveMessage}</span>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
