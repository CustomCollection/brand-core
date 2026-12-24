'use client';

import {
  useEffect,
  useRef,
  useState,
  useCallback,
  useImperativeHandle,
  forwardRef,
  useMemo,
} from 'react';
import { Trash2, RotateCw, AlignCenter, AlertCircle, AlertTriangle, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { trimTransparentBounds } from '@/lib/imageTrim';

const LOGICAL_WIDTH = 600;
const HIGHLIGHT_OPACITY = 0.2;

function loadFabricImage(fabricLib, url, allowCacheBust = true) {
  return new Promise((resolve, reject) => {
    if (!url) {
      resolve(null);
      return;
    }
    const tryLoad = (attemptUrl, canRetry) => {
      fabricLib.Image.fromURL(
        attemptUrl,
        (img, isError) => {
          const el = img?.getElement?.();
          const hasDims = Boolean(
            img && !isError && ((img.width > 0 && img.height > 0) || (el?.naturalWidth > 0 && el?.naturalHeight > 0))
          );
          if (hasDims) {
            if ((!img.width || !img.height) && el?.naturalWidth && el?.naturalHeight) {
              img.set({ width: el.naturalWidth, height: el.naturalHeight });
            }
            resolve(img);
            return;
          }
          if (canRetry && allowCacheBust && !attemptUrl.startsWith('data:') && !attemptUrl.startsWith('blob:')) {
            const sep = attemptUrl.includes('?') ? '&' : '?';
            tryLoad(`${attemptUrl}${sep}_cb=${Date.now()}`, false);
            return;
          }
          reject(new Error(`Failed to load image with valid dimensions: ${url}`));
        },
        { crossOrigin: 'anonymous' }
      );
    };
    tryLoad(url, true);
  });
}

async function enlivenWithCors(fabricLib, objectsData) {
  const validData = Array.isArray(objectsData)
    ? objectsData.filter((o) => !(o?.type === 'image' && (!o.width || !o.height) && !o.assetUrl && !o.src))
    : [];

  return new Promise((resolve) => {
    fabricLib.util.enlivenObjects(
      validData,
      async (objs) => {
        const healed = await Promise.all(
          objs.map(async (o) => {
            if (o?.type === 'image') {
              o.set({ crossOrigin: 'anonymous', minScaleLimit: 0.02 });
              if (!o.width || !o.height) {
                const reloadUrl = o.assetUrl || o.getSrc?.() || o.src;
                if (reloadUrl) {
                  try {
                    const fresh = await loadFabricImage(fabricLib, reloadUrl);
                    if (fresh) {
                      fresh.set({
                        left: o.left || 0,
                        top: o.top || 0,
                        scaleX: Math.max(0.05, o.scaleX || 0.3),
                        scaleY: Math.max(0.05, o.scaleY || 0.3),
                        angle: o.angle || 0,
                        originalWidthPx: o.originalWidthPx || fresh.width,
                        originalHeightPx: o.originalHeightPx || fresh.height,
                        assetUrl: reloadUrl,
                        minScaleLimit: 0.02,
                      });
                      return fresh;
                    }
                  } catch {
                    return null;
                  }
                }
                return null;
              }
            }
            return o;
          })
        );
        resolve(healed.filter(Boolean));
      },
      ''
    );
  });
}

function getPlacementGeometry(targetCfg) {
  const tSize = targetCfg?.canvasSize || { width: 1200, height: 1200 };
  const tLogicalW = LOGICAL_WIDTH;
  const tLogicalH = Math.max(
    300,
    Math.round((LOGICAL_WIDTH * (tSize.height || 1200)) / (tSize.width || 1200))
  );
  const tArea = targetCfg?.printArea || {
    x: (targetCfg?.print_area_left_pct ?? 28) / 100,
    y: (targetCfg?.print_area_top_pct ?? 24) / 100,
    w: (targetCfg?.print_area_width_pct ?? 44) / 100,
    h: (targetCfg?.print_area_height_pct ?? 52) / 100,
  };
  const tMaxIn = targetCfg?.maxInches || {
    w: Number(targetCfg?.max_width_inches ?? 14),
    h: Number(targetCfg?.max_height_inches ?? 18),
  };
  return {
    tLogicalW,
    tLogicalH,
    tBoxLeft: tArea.x * tLogicalW,
    tBoxTop: tArea.y * tLogicalH,
    tBoxW: tArea.w * tLogicalW,
    tBoxH: tArea.h * tLogicalH,
    tMaxIn,
  };
}

function canvasToBlobAsync(canvasEl, type = 'image/png') {
  return new Promise((resolve, reject) => {
    canvasEl.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error('Failed to export canvas blob.'));
    }, type);
  });
}

const FabricCanvas = forwardRef(function FabricCanvas(
  {
    activePlacement = 'fr',
    selectedColor = null,
    placementConfig = null,
    savedPlacementData = null,
    onMetricsChange = () => {},
    onUploadTrimmedBlob = null,
    isPreparingArtwork = false,
  },
  ref
) {
  const frameRef = useRef(null);
  const canvasElRef = useRef(null);
  const fabricCanvasRef = useRef(null);
  const maskLayerRef = useRef(null);
  const activeObjRef = useRef(null);
  const savedPlacementRef = useRef(savedPlacementData);
  savedPlacementRef.current = savedPlacementData;
  const uploadTrimmedRef = useRef(onUploadTrimmedBlob);
  uploadTrimmedRef.current = onUploadTrimmedBlob;

  const [hasSelection, setHasSelection] = useState(false);
  const [isOutsidePrintArea, setIsOutsidePrintArea] = useState(false);
  const [liveDpi, setLiveDpi] = useState(300);
  const [hasArtworkOnCanvas, setHasArtworkOnCanvas] = useState(false);
  const [fabricLib, setFabricLib] = useState(null);
  const [isLayersLoading, setIsLayersLoading] = useState(false);

  // Derive logical canvas dimensions from extracted PSD aspect ratio
  const canvasSize = placementConfig?.canvasSize || { width: 1200, height: 1200 };
  const logicalW = LOGICAL_WIDTH;
  const logicalH = Math.max(
    300,
    Math.round((LOGICAL_WIDTH * (canvasSize.height || 1200)) / (canvasSize.width || 1200))
  );

  // Normalized 0.0-1.0 printArea & physical maxInches from config
  const printArea = useMemo(() => {
    if (placementConfig?.printArea) {
      return placementConfig.printArea;
    }
    return {
      x: (placementConfig?.print_area_left_pct ?? 28.0) / 100,
      y: (placementConfig?.print_area_top_pct ?? 24.0) / 100,
      w: (placementConfig?.print_area_width_pct ?? 44.0) / 100,
      h: (placementConfig?.print_area_height_pct ?? 52.0) / 100,
    };
  }, [placementConfig]);

  const maxInches = useMemo(() => {
    return {
      w: Number(placementConfig?.maxInches?.w ?? placementConfig?.max_width_inches ?? 14.0),
      h: Number(placementConfig?.maxInches?.h ?? placementConfig?.max_height_inches ?? 18.0),
    };
  }, [placementConfig]);

  const boxLeftPx = printArea.x * logicalW;
  const boxTopPx = printArea.y * logicalH;
  const boxWidthPx = printArea.w * logicalW;
  const boxHeightPx = printArea.h * logicalH;

  const canvasHex = selectedColor?.canvas_hex || selectedColor?.hex_code || '#FFFFFF';
  const canvasHexRef = useRef(canvasHex);
  canvasHexRef.current = canvasHex;

  // Load Fabric.js client-side only
  useEffect(() => {
    let mounted = true;
    import('fabric').then((module) => {
      if (mounted) {
        const lib = module.fabric || module.default || module;
        lib.textureSize = 4096;
        setFabricLib(lib);
      }
    });
    return () => {
      mounted = false;
    };
  }, []);

  // Build absolutePositioned clipPath matching active printArea
  const createPrintClipRect = useCallback(
    (lib) =>
      new lib.Rect({
        left: boxLeftPx,
        top: boxTopPx,
        width: boxWidthPx,
        height: boxHeightPx,
        absolutePositioned: true,
      }),
    [boxLeftPx, boxTopPx, boxWidthPx, boxHeightPx]
  );

  // Enforce strict 3-layer stack Z-order:
  // base (optional) -> mask -> artwork(s) -> shadow (multiply) -> highlight (screen @ 20%)
  const enforceLayerOrder = useCallback((canvas) => {
    if (!canvas) return;
    const objects = canvas.getObjects();
    const baseObj = objects.find((o) => o.layerRole === 'base');
    const maskObj = objects.find((o) => o.layerRole === 'mask');
    const shadowObj = objects.find((o) => o.layerRole === 'shadow');
    const highlightObj = objects.find((o) => o.layerRole === 'highlight');

    let idx = 0;
    if (baseObj) {
      baseObj.moveTo(idx++);
    }
    if (maskObj) {
      maskObj.moveTo(idx++);
    }
    objects
      .filter((o) => !o.isGarmentLayer)
      .forEach((art) => {
        art.moveTo(idx++);
      });
    if (shadowObj) {
      shadowObj.moveTo(idx++);
    }
    if (highlightObj) {
      highlightObj.moveTo(idx++);
    }
    canvas.requestRenderAll();
  }, []);

  // Calculate live physical inches & effective DPI
  const calculateMetrics = useCallback(
    (obj) => {
      if (!obj) {
        return {
          widthInches: 0,
          heightInches: 0,
          dpi: 300,
          qualityRating: 'Good',
          rotationAngle: 0,
          hasArtwork: false,
        };
      }

      const scaledW = obj.getScaledWidth();
      const scaledH = obj.getScaledHeight();

      const inchesPerPixelW = maxInches.w / Math.max(1, boxWidthPx);
      const inchesPerPixelH = maxInches.h / Math.max(1, boxHeightPx);

      const rawWInches = scaledW * inchesPerPixelW;
      const rawHInches = scaledH * inchesPerPixelH;

      // Clipped bounding rect intersection with printArea for exact printed physical size
      const objBound = obj.getBoundingRect(true);
      const interLeft = Math.max(boxLeftPx, objBound.left);
      const interTop = Math.max(boxTopPx, objBound.top);
      const interRight = Math.min(boxLeftPx + boxWidthPx, objBound.left + objBound.width);
      const interBottom = Math.min(boxTopPx + boxHeightPx, objBound.top + objBound.height);
      const clippedPxW = Math.max(1, interRight - interLeft);
      const clippedPxH = Math.max(1, interBottom - interTop);

      const widthInches = Math.max(0.1, Number(Math.min(maxInches.w, clippedPxW * inchesPerPixelW).toFixed(2)));
      const heightInches = Math.max(0.1, Number(Math.min(maxInches.h, clippedPxH * inchesPerPixelH).toFixed(2)));

      // Effective DPI = originalImageWidthPx / currentPrintWidthInches (unclipped physical width)
      const origWidth = obj.originalWidthPx || obj.width || 1024;
      const effectivePrintWidth = Math.max(0.25, rawWInches);
      const dpi = Math.round(origWidth / effectivePrintWidth);

      let qualityRating = 'Good';
      if (dpi >= 300) qualityRating = 'Excellent';
      else if (dpi < 150) qualityRating = 'Bad';

      let rawAngle = Math.round((obj.angle || 0) % 360);
      if (rawAngle > 180) rawAngle -= 360;

      const isOutside =
        objBound.left < boxLeftPx - 3 ||
        objBound.top < boxTopPx - 3 ||
        objBound.left + objBound.width > boxLeftPx + boxWidthPx + 3 ||
        objBound.top + objBound.height > boxTopPx + boxHeightPx + 3;

      setIsOutsidePrintArea(isOutside);
      setLiveDpi(dpi);
      setHasArtworkOnCanvas(true);

      return {
        widthInches,
        heightInches,
        dpi,
        qualityRating,
        rotationAngle: rawAngle,
        hasArtwork: true,
      };
    },
    [boxLeftPx, boxTopPx, boxWidthPx, boxHeightPx, maxInches.w, maxInches.h]
  );

  // Serialize artwork-only objects (exclude garment mask/shadow/highlight/base layers)
  const emitMetricsUpdate = useCallback(() => {
    const canvas = fabricCanvasRef.current;
    if (!canvas) return;

    const artworkObjects = canvas.getObjects().filter((o) => !o.isGarmentLayer);
    const artworkObj = artworkObjects[0];

    if (artworkObj) {
      const metrics = calculateMetrics(artworkObj);
      const serializedObjects = artworkObjects.map((o) => {
        const objData = o.toObject(['originalWidthPx', 'originalHeightPx', 'assetUrl', 'isTrimmed']);
        delete objData.clipPath; // rebuilt cleanly from config on load
        return objData;
      });
      const canvasJson = {
        version: fabricLib?.version || '5.3.0',
        objects: serializedObjects,
      };
      onMetricsChange({
        ...metrics,
        canvasJson,
        designImageUrl: artworkObj.assetUrl || '',
      });
    } else {
      setIsOutsidePrintArea(false);
      setHasArtworkOnCanvas(false);
      setLiveDpi(300);
      onMetricsChange({
        widthInches: 0,
        heightInches: 0,
        dpi: 300,
        qualityRating: 'Good',
        rotationAngle: 0,
        hasArtwork: false,
        canvasJson: {},
        designImageUrl: '',
      });
    }
  }, [calculateMetrics, fabricLib, onMetricsChange]);

  // Sync CSS responsive sizing so pointer coordinates stay exact across desktop & mobile
  const syncResponsiveSize = useCallback(() => {
    const canvas = fabricCanvasRef.current;
    const frame = frameRef.current;
    if (!canvas || !frame) return;
    const rect = frame.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      canvas.setDimensions(
        { width: `${rect.width}px`, height: `${rect.height}px` },
        { cssOnly: true }
      );
      canvas.calcOffset();
      canvas.requestRenderAll();
    }
  }, []);

  useEffect(() => {
    if (!frameRef.current) return;
    const observer = new ResizeObserver(() => {
      syncResponsiveSize();
    });
    observer.observe(frameRef.current);
    window.addEventListener('resize', syncResponsiveSize);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', syncResponsiveSize);
    };
  }, [syncResponsiveSize]);

  // Initialize Fabric.js canvas + 3-layer garment stack when placement changes
  useEffect(() => {
    if (!fabricLib || !canvasElRef.current) return;

    let cancelled = false;

    if (fabricCanvasRef.current) {
      fabricCanvasRef.current.dispose();
      fabricCanvasRef.current = null;
      maskLayerRef.current = null;
    }
    setHasSelection(false);
    activeObjRef.current = null;

    const canvas = new fabricLib.Canvas(canvasElRef.current, {
      width: logicalW,
      height: logicalH,
      selection: true,
      preserveObjectStacking: true,
      backgroundColor: '#FFFFFF',
    });

    fabricCanvasRef.current = canvas;
    syncResponsiveSize();

    canvas.on('object:moving', (e) => {
      if (e.target && !e.target.isGarmentLayer) {
        activeObjRef.current = e.target;
        emitMetricsUpdate();
      }
    });
    canvas.on('object:scaling', (e) => {
      if (e.target && !e.target.isGarmentLayer) {
        if ((e.target.scaleX || 0) < 0.02) e.target.set('scaleX', 0.02);
        if ((e.target.scaleY || 0) < 0.02) e.target.set('scaleY', 0.02);
        activeObjRef.current = e.target;
        emitMetricsUpdate();
      }
    });
    canvas.on('object:rotating', (e) => {
      if (e.target && !e.target.isGarmentLayer) {
        activeObjRef.current = e.target;
        emitMetricsUpdate();
      }
    });
    canvas.on('object:modified', (e) => {
      if (e.target && !e.target.isGarmentLayer) {
        emitMetricsUpdate();
      }
    });
    canvas.on('selection:created', (e) => {
      const sel = e.selected?.[0];
      if (sel && !sel.isGarmentLayer) {
        setHasSelection(true);
        activeObjRef.current = sel;
        emitMetricsUpdate();
      }
    });
    canvas.on('selection:updated', (e) => {
      const sel = e.selected?.[0];
      if (sel && !sel.isGarmentLayer) {
        setHasSelection(true);
        activeObjRef.current = sel;
        emitMetricsUpdate();
      }
    });
    canvas.on('selection:cleared', () => {
      setHasSelection(false);
      activeObjRef.current = null;
    });

    const layers = placementConfig?.layers || {};
    const loadAll = async () => {
      setIsLayersLoading(true);
      try {
        const [baseImg, maskImg, shadowImg, highlightImg] = await Promise.all([
          loadFabricImage(fabricLib, layers.base || ''),
          loadFabricImage(fabricLib, layers.mask || ''),
          loadFabricImage(fabricLib, layers.shadow || ''),
          loadFabricImage(fabricLib, layers.highlight || ''),
        ]);

        if (cancelled || fabricCanvasRef.current !== canvas) return;

        const configureGarmentLayer = (img, role, extra = {}) => {
          if (!img) return null;
          img.set({
            left: 0,
            top: 0,
            scaleX: logicalW / (img.width || logicalW),
            scaleY: logicalH / (img.height || logicalH),
            selectable: false,
            evented: false,
            hasControls: false,
            hasBorders: false,
            excludeFromExport: false,
            isGarmentLayer: true,
            layerRole: role,
            ...extra,
          });
          return img;
        };

        if (baseImg) {
          canvas.add(configureGarmentLayer(baseImg, 'base'));
        }

        if (maskImg) {
          configureGarmentLayer(maskImg, 'mask');
          maskImg.filters = [
            new fabricLib.Image.filters.BlendColor({
              color: canvasHexRef.current,
              mode: 'multiply',
              alpha: 1.0,
            }),
          ];
          maskImg.applyFilters();
          maskLayerRef.current = maskImg;
          canvas.add(maskImg);
        }

        if (shadowImg) {
          canvas.add(
            configureGarmentLayer(shadowImg, 'shadow', {
              globalCompositeOperation: 'multiply',
            })
          );
        }

        if (highlightImg) {
          canvas.add(
            configureGarmentLayer(highlightImg, 'highlight', {
              globalCompositeOperation: 'screen',
              opacity: HIGHLIGHT_OPACITY,
            })
          );
        }

        // Restore saved artwork for this placement (auto-trimming legacy untrimmed images)
        const savedJson = savedPlacementRef.current?.canvasJson;
        if (savedJson && Array.isArray(savedJson.objects) && savedJson.objects.length > 0) {
          const enlivened = await enlivenWithCors(fabricLib, savedJson.objects);
          if (!cancelled && fabricCanvasRef.current === canvas) {
            const clipRect = createPrintClipRect(fabricLib);
            for (const obj of enlivened) {
              if (obj?.type === 'image' && !obj.isTrimmed) {
                const rawSrc = obj.assetUrl || obj.getSrc?.() || obj.src;
                if (rawSrc && !rawSrc.startsWith('data:') && !rawSrc.startsWith('blob:')) {
                  try {
                    const trimmed = await trimTransparentBounds(rawSrc);
                    if (trimmed.wasTrimmed && trimmed.blob && !cancelled && fabricCanvasRef.current === canvas) {
                      const prevScaleX = obj.scaleX || 1;
                      const prevScaleY = obj.scaleY || 1;
                      const dxLocal =
                        (obj.flipX
                          ? trimmed.originalWidth - trimmed.minX - trimmed.width
                          : trimmed.minX) * prevScaleX;
                      const dyLocal =
                        (obj.flipY
                          ? trimmed.originalHeight - trimmed.minY - trimmed.height
                          : trimmed.minY) * prevScaleY;
                      const rad = ((obj.angle || 0) * Math.PI) / 180;
                      const dx = dxLocal * Math.cos(rad) - dyLocal * Math.sin(rad);
                      const dy = dxLocal * Math.sin(rad) + dyLocal * Math.cos(rad);

                      const blobUrl = URL.createObjectURL(trimmed.blob);
                      const trimmedImgEl = await new Promise((resolveEl, rejectEl) => {
                        const im = new Image();
                        im.onload = () => resolveEl(im);
                        im.onerror = rejectEl;
                        im.src = blobUrl;
                      });
                      obj.setElement(trimmedImgEl);
                      URL.revokeObjectURL(blobUrl);

                      obj.set({
                        left: (obj.left || 0) + dx,
                        top: (obj.top || 0) + dy,
                        width: trimmed.width,
                        height: trimmed.height,
                        originalWidthPx: trimmed.width,
                        originalHeightPx: trimmed.height,
                        isTrimmed: true,
                      });
                      obj.setCoords();

                      // Upload trimmed PNG cleanly in background so S3 URL matches permanent assets
                      if (uploadTrimmedRef.current && trimmed.file) {
                        uploadTrimmedRef.current(trimmed.file)
                          .then((uploaded) => {
                            if (!cancelled && fabricCanvasRef.current === canvas && uploaded?.image_url) {
                              obj.assetUrl = uploaded.image_url;
                              if (typeof obj.setSrc === 'function') {
                                obj.setSrc(uploaded.image_url, () => canvas.requestRenderAll(), {
                                  crossOrigin: 'anonymous',
                                });
                              }
                              emitMetricsUpdate();
                            }
                          })
                          .catch(() => {});
                      }
                    } else {
                      obj.isTrimmed = true;
                    }
                  } catch {
                    // Keep original loaded image cleanly on trim error
                  }
                }
              }

              obj.set({
                clipPath: clipRect,
                cornerColor: '#C9A96E',
                cornerStrokeColor: '#0A0A0A',
                cornerSize: 10,
                transparentCorners: false,
                borderColor: '#C9A96E',
                padding: 0,
              });
              canvas.add(obj);
            }
          }
        }

        if (!cancelled && fabricCanvasRef.current === canvas) {
          enforceLayerOrder(canvas);
          syncResponsiveSize();
          emitMetricsUpdate();
        }
      } catch (err) {
        console.error('Failed to load garment layers:', err);
      } finally {
        if (!cancelled) {
          setIsLayersLoading(false);
        }
      }
    };

    loadAll();

    return () => {
      cancelled = true;
      canvas.dispose();
      fabricCanvasRef.current = null;
      maskLayerRef.current = null;
    };
  }, [fabricLib, activePlacement, logicalW, logicalH, placementConfig]); // eslint-disable-line react-hooks/exhaustive-deps

  // Dynamic 0ms color switching on existing maskLayer without reloading canvas or resetting design
  useEffect(() => {
    const maskImg = maskLayerRef.current;
    const canvas = fabricCanvasRef.current;
    if (!maskImg || !canvas || !fabricLib) return;

    maskImg.filters = [
      new fabricLib.Image.filters.BlendColor({
        color: canvasHex,
        mode: 'multiply',
        alpha: 1.0,
      }),
    ];
    maskImg.applyFilters();
    canvas.requestRenderAll();
  }, [canvasHex, fabricLib]);

  // Shared headless garment + artwork composite renderer (used for Save thumbnails & 300 DPI checkout mockups)
  const renderCompositeMockupBlob = useCallback(
    async (targetCfg, placementData, overrideColorHex, mockW = 1000) => {
      if (!fabricLib) throw new Error('Canvas engine not ready.');
      const { tLogicalW, tLogicalH, tBoxLeft, tBoxTop, tBoxW, tBoxH } =
        getPlacementGeometry(targetCfg);
      const mockH = Math.round((mockW * tLogicalH) / tLogicalW);
      const mockScale = mockW / tLogicalW;

      const mockCanvas = new fabricLib.StaticCanvas(null, {
        width: mockW,
        height: mockH,
        backgroundColor: '#FFFFFF',
      });

      const tLayers = targetCfg?.layers || {};
      const [baseImg, maskImg, shadowImg, hlImg] = await Promise.all([
        loadFabricImage(fabricLib, tLayers.base || ''),
        loadFabricImage(fabricLib, tLayers.mask || ''),
        loadFabricImage(fabricLib, tLayers.shadow || ''),
        loadFabricImage(fabricLib, tLayers.highlight || ''),
      ]);

      const scaleBg = (img, extra = {}) => {
        if (!img) return null;
        img.set({
          left: 0,
          top: 0,
          scaleX: mockW / (img.width || mockW),
          scaleY: mockH / (img.height || mockH),
          ...extra,
        });
        return img;
      };

      if (baseImg) mockCanvas.add(scaleBg(baseImg));
      if (maskImg) {
        scaleBg(maskImg);
        maskImg.filters = [
          new fabricLib.Image.filters.BlendColor({
            color: overrideColorHex || canvasHexRef.current,
            mode: 'multiply',
            alpha: 1.0,
          }),
        ];
        maskImg.applyFilters();
        mockCanvas.add(maskImg);
      }

      const objectsData = placementData?.canvasJson?.objects || [];
      if (objectsData.length > 0) {
        const mockClip = new fabricLib.Rect({
          left: tBoxLeft * mockScale,
          top: tBoxTop * mockScale,
          width: tBoxW * mockScale,
          height: tBoxH * mockScale,
          absolutePositioned: true,
        });

        const mockObjects = await enlivenWithCors(fabricLib, objectsData);
        mockObjects.forEach((obj) => {
          obj.set({
            left: obj.left * mockScale,
            top: obj.top * mockScale,
            scaleX: (obj.scaleX || 1) * mockScale,
            scaleY: (obj.scaleY || 1) * mockScale,
            clipPath: mockClip,
          });
          mockCanvas.add(obj);
        });
      }

      if (shadowImg) {
        mockCanvas.add(scaleBg(shadowImg, { globalCompositeOperation: 'multiply' }));
      }
      if (hlImg) {
        mockCanvas.add(
          scaleBg(hlImg, { globalCompositeOperation: 'screen', opacity: HIGHLIGHT_OPACITY })
        );
      }

      mockCanvas.renderAll();
      const mockupBlob = await canvasToBlobAsync(mockCanvas.getElement(), 'image/png');
      mockCanvas.dispose();
      return mockupBlob;
    },
    [fabricLib]
  );

  // Headless export helper for ANY placement (active or inactive)
  const exportPlacementAssets = useCallback(
    async (targetCfg, placementData, overrideColorHex) => {
      if (!fabricLib) throw new Error('Canvas engine not ready.');
      const objectsData = placementData?.canvasJson?.objects || [];
      if (!objectsData.length) {
        throw new Error(`No artwork found on placement ${targetCfg.placement}`);
      }

      const { tLogicalW, tLogicalH, tBoxLeft, tBoxTop, tBoxW, tBoxH, tMaxIn } =
        getPlacementGeometry(targetCfg);

      // 1. Export transparent print-ready PNG clipped to exact artwork intersection inside printArea
      const printObjects = await enlivenWithCors(fabricLib, objectsData);
      let uLeft = Infinity;
      let uTop = Infinity;
      let uRight = -Infinity;
      let uBottom = -Infinity;
      printObjects.forEach((obj) => {
        obj.setCoords();
        const b = obj.getBoundingRect(true);
        uLeft = Math.min(uLeft, b.left);
        uTop = Math.min(uTop, b.top);
        uRight = Math.max(uRight, b.left + b.width);
        uBottom = Math.max(uBottom, b.top + b.height);
      });

      const interLeft = Math.max(tBoxLeft, uLeft);
      const interTop = Math.max(tBoxTop, uTop);
      const interRight = Math.min(tBoxLeft + tBoxW, uRight);
      const interBottom = Math.min(tBoxTop + tBoxH, uBottom);
      const clippedPxW = Math.max(1, interRight - interLeft);
      const clippedPxH = Math.max(1, interBottom - interTop);

      const widthInches = Math.max(
        0.1,
        Number(Math.min(tMaxIn.w, (clippedPxW / Math.max(1, tBoxW)) * tMaxIn.w).toFixed(2))
      );
      const heightInches = Math.max(
        0.1,
        Number(Math.min(tMaxIn.h, (clippedPxH / Math.max(1, tBoxH)) * tMaxIn.h).toFixed(2))
      );

      // Render at source density (<= 300 DPI) so backend HighQualityLocalUpscaler handles upscaling
      const primaryObj = printObjects[0];
      const origWidth = primaryObj.originalWidthPx || primaryObj.width || 1024;
      const rawWIn = Math.max(
        0.25,
        (primaryObj.getScaledWidth() || clippedPxW) * (tMaxIn.w / Math.max(1, tBoxW))
      );
      const sourceDpi = origWidth / rawWIn;
      const renderDpi = Math.min(300, Math.max(40, sourceDpi));

      const rawRenderW = Math.max(16, Math.round(widthInches * renderDpi));
      const rawRenderH = Math.max(16, Math.round(heightInches * renderDpi));
      const capScale = Math.max(rawRenderW, rawRenderH) > 4800 ? 4800 / Math.max(rawRenderW, rawRenderH) : 1;
      const renderW = Math.max(16, Math.round(rawRenderW * capScale));
      const renderH = Math.max(16, Math.round(rawRenderH * capScale));
      const scaleX = renderW / clippedPxW;
      const scaleY = renderH / clippedPxH;

      const printCanvas = new fabricLib.StaticCanvas(null, {
        width: renderW,
        height: renderH,
        backgroundColor: null,
      });

      printObjects.forEach((obj) => {
        obj.set({
          left: (obj.left - interLeft) * scaleX,
          top: (obj.top - interTop) * scaleY,
          scaleX: (obj.scaleX || 1) * scaleX,
          scaleY: (obj.scaleY || 1) * scaleY,
          clipPath: undefined,
        });
        printCanvas.add(obj);
      });
      printCanvas.renderAll();
      const designBlob = await canvasToBlobAsync(printCanvas.getElement(), 'image/png');
      printCanvas.dispose();

      // 2. Export full garment + design composite Mockup Preview PNG (1200px wide)
      const mockupBlob = await renderCompositeMockupBlob(
        targetCfg,
        placementData,
        overrideColorHex,
        1200
      );

      return { designBlob, mockupBlob, widthInches, heightInches };
    },
    [fabricLib, renderCompositeMockupBlob]
  );

  // Imperative handle for parent editor
  useImperativeHandle(
    ref,
    () => ({
      addArtwork: async (imageUrl, widthPx = 0, heightPx = 0, { alreadyTrimmed = false } = {}) => {
        const canvas = fabricCanvasRef.current;
        if (!canvas || !fabricLib || !imageUrl) return;

        try {
          let finalUrl = imageUrl;
          let trimmedWidth = widthPx;
          let trimmedHeight = heightPx;

          if (!alreadyTrimmed && !imageUrl.startsWith('data:') && !imageUrl.startsWith('blob:')) {
            try {
              const trimmed = await trimTransparentBounds(imageUrl);
              if (trimmed.wasTrimmed && trimmed.file && uploadTrimmedRef.current) {
                const uploaded = await uploadTrimmedRef.current(trimmed.file);
                if (uploaded?.image_url) {
                  finalUrl = uploaded.image_url;
                  trimmedWidth = uploaded.width_px || trimmed.width;
                  trimmedHeight = uploaded.height_px || trimmed.height;
                }
              }
            } catch {
              // Fall back to direct URL if trim fails
            }
          }

          const img = await loadFabricImage(fabricLib, finalUrl);
          if (!img || fabricCanvasRef.current !== canvas) return;

          const el = img.getElement?.();
          const imgW = img.width || el?.naturalWidth || trimmedWidth;
          const imgH = img.height || el?.naturalHeight || trimmedHeight;
          if (!imgW || !imgH) {
            throw new Error('Loaded artwork image has invalid 0x0 dimensions.');
          }

          if (!img.width || !img.height) {
            img.set({ width: imgW, height: imgH });
          }

          const natW = trimmedWidth || el?.naturalWidth || imgW;
          const natH = trimmedHeight || el?.naturalHeight || imgH;

          img.originalWidthPx = natW;
          img.originalHeightPx = natH;
          img.assetUrl = finalUrl;
          img.isTrimmed = true;

          // Remove existing artwork only after the replacement loads cleanly
          const existing = canvas.getObjects().filter((o) => !o.isGarmentLayer);
          existing.forEach((o) => canvas.remove(o));

          const targetW = boxWidthPx * 0.78;
          const targetH = boxHeightPx * 0.78;
          const scale = Math.max(
            0.02,
            Math.min(targetW / imgW, targetH / imgH)
          );

          img.scale(scale);
          img.set({
            left: boxLeftPx + (boxWidthPx - img.getScaledWidth()) / 2,
            top: boxTopPx + (boxHeightPx - img.getScaledHeight()) / 2,
            crossOrigin: 'anonymous',
            clipPath: createPrintClipRect(fabricLib),
            minScaleLimit: 0.02,
            cornerColor: '#C9A96E',
            cornerStrokeColor: '#0A0A0A',
            cornerSize: 10,
            transparentCorners: false,
            borderColor: '#C9A96E',
            padding: 0,
          });

          canvas.add(img);
          enforceLayerOrder(canvas);
          canvas.setActiveObject(img);
          canvas.requestRenderAll();
          setHasSelection(true);
          activeObjRef.current = img;
          emitMetricsUpdate();
        } catch (err) {
          console.error('Failed to add artwork to canvas:', err);
        }
      },

      deleteActiveObject: () => {
        const canvas = fabricCanvasRef.current;
        if (!canvas) return;
        const activeObj = canvas.getActiveObject();
        if (activeObj && !activeObj.isGarmentLayer) {
          canvas.remove(activeObj);
          canvas.discardActiveObject();
          canvas.requestRenderAll();
          setHasSelection(false);
          emitMetricsUpdate();
        }
      },

      centerActiveObject: () => {
        const canvas = fabricCanvasRef.current;
        if (!canvas) return;
        const activeObj = canvas.getActiveObject();
        if (activeObj && !activeObj.isGarmentLayer) {
          activeObj.set({
            left: boxLeftPx + (boxWidthPx - activeObj.getScaledWidth()) / 2,
            top: boxTopPx + (boxHeightPx - activeObj.getScaledHeight()) / 2,
          });
          activeObj.setCoords();
          canvas.requestRenderAll();
          emitMetricsUpdate();
        }
      },

      rotateActiveObject: (deg = 45) => {
        const canvas = fabricCanvasRef.current;
        if (!canvas) return;
        const activeObj = canvas.getActiveObject();
        if (activeObj && !activeObj.isGarmentLayer) {
          const cur = activeObj.angle || 0;
          activeObj.rotate((cur + deg) % 360);
          activeObj.setCoords();
          canvas.requestRenderAll();
          emitMetricsUpdate();
        }
      },

      exportPlacementAssets,
      capturePreviewBlob: (targetCfg, placementData, overrideColorHex) =>
        renderCompositeMockupBlob(targetCfg, placementData, overrideColorHex, 600),
    }),
    [
      fabricLib,
      boxLeftPx,
      boxTopPx,
      boxWidthPx,
      boxHeightPx,
      createPrintClipRect,
      enforceLayerOrder,
      emitMetricsUpdate,
      exportPlacementAssets,
      renderCompositeMockupBlob,
    ]
  );

  const isVeryLowDpi = hasArtworkOnCanvas && liveDpi < 72;

  return (
    <div className="relative flex flex-col items-center justify-center w-full p-1 sm:p-3 select-none">
      {/* Very Low Source DPI Warning Banner */}
      {isVeryLowDpi && (
        <div className="mb-3 w-full max-w-[540px] flex items-center gap-2 rounded-lg bg-warning-light border border-warning/40 px-3.5 py-2 text-xs text-amber-900 shadow-2xs">
          <AlertTriangle className="w-4 h-4 shrink-0 text-warning" />
          <span>
            Very low source resolution (<strong>{liveDpi} DPI</strong>). Auto-upscale to <strong>300 DPI</strong> will run on export, though fine details may look soft.
          </span>
        </div>
      )}

      {/* Responsive Canvas Frame Container */}
      <div
        ref={frameRef}
        className="relative w-full max-w-[540px] bg-white rounded-xl shadow-md border border-border overflow-hidden"
        style={{ aspectRatio: `${logicalW} / ${logicalH}` }}
      >
        {/* Interactive Fabric.js Canvas (contains 3-layer stack + clipped artwork) */}
        <canvas ref={canvasElRef} className="block w-full h-full" />

        {/* Loading / Trimming indicator */}
        {(isLayersLoading || isPreparingArtwork) && (
          <div className="absolute inset-0 bg-background/75 backdrop-blur-[1px] flex flex-col items-center justify-center gap-2 pointer-events-none z-20">
            <Loader2 className="w-5 h-5 animate-spin text-accent-dark" />
            <div className="text-[11px] font-semibold uppercase tracking-widest text-text-secondary">
              {isPreparingArtwork ? 'Tightening artwork bounds...' : 'Loading garment...'}
            </div>
          </div>
        )}

        {/* Clean Dashed Print Area Boundary — shown when placing blank or actively adjusting artwork */}
        {(() => {
          const showBoundary = !hasArtworkOnCanvas || hasSelection || isOutsidePrintArea;
          return (
            <div
              data-testid="print-area-boundary"
              data-visible={showBoundary ? 'true' : 'false'}
              className={cn(
                'absolute border-2 border-dashed pointer-events-none transition-all duration-200 z-10',
                showBoundary ? 'opacity-100' : 'opacity-0',
                isOutsidePrintArea
                  ? 'border-error bg-error/10 ring-2 ring-error/25'
                  : hasSelection
                    ? 'border-accent/85'
                    : 'border-accent/60'
              )}
              style={{
                left: `${printArea.x * 100}%`,
                top: `${printArea.y * 100}%`,
                width: `${printArea.w * 100}%`,
                height: `${printArea.h * 100}%`,
              }}
            >
              {isOutsidePrintArea && (
                <div className="absolute -bottom-6 left-1/2 -translate-x-1/2 bg-error text-white text-[10px] font-semibold px-2.5 py-0.5 rounded-full flex items-center gap-1 shadow-md whitespace-nowrap">
                  <AlertCircle className="w-3 h-3" /> Clipped to Print Area
                </div>
              )}
            </div>
          );
        })()}
      </div>

      {/* Floating Canvas Quick Controls Bar when Artwork is Selected */}
      {hasSelection && (
        <div className="mt-3 flex items-center gap-1.5 bg-background border border-border rounded-lg px-3 py-1.5 shadow-sm z-20">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-text-muted mr-1">Adjust:</span>
          <button
            type="button"
            onClick={() => ref.current?.centerActiveObject()}
            title="Center Artwork"
            className="p-1.5 rounded hover:bg-surface text-text-primary transition-colors cursor-pointer"
          >
            <AlignCenter className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => ref.current?.rotateActiveObject(45)}
            title="Rotate 45°"
            className="p-1.5 rounded hover:bg-surface text-text-primary transition-colors cursor-pointer"
          >
            <RotateCw className="w-4 h-4" />
          </button>
          <div className="w-px h-4 bg-border mx-1" />
          <button
            type="button"
            onClick={() => ref.current?.deleteActiveObject()}
            title="Delete Artwork"
            className="p-1.5 rounded hover:bg-error-light text-error transition-colors cursor-pointer"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      )}
    </div>
  );
});

export default FabricCanvas;
