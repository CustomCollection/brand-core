'use client';

import { cn } from '@/lib/utils';

/**
 * Lightweight CSS composite renderer for the extracted 3-layer PSD garment stack:
 *  0. Optional static model base layer (`base.png`)
 *  1. Garment silhouette mask (`mask.png`) tinted with `canvasHex`
 *  2. Fabric folds / drop shadow (`shadow.png`, multiply)
 *  3. Fabric highlights / sheen (`highlight.png`, screen @ 20% opacity)
 */
export default function GarmentLayerPreview({
  layers = null,
  fallbackSrc = '/mockups/front.svg',
  canvasHex = '#FFFFFF',
  alt = 'Garment Preview',
  className = '',
  highlightOpacity = 0.2,
}) {
  const hasLayers = Boolean(layers?.mask);

  if (!hasLayers) {
    return (
      <img
        src={fallbackSrc}
        alt={alt}
        className={cn('w-full h-full object-contain select-none pointer-events-none', className)}
      />
    );
  }

  return (
    <div
      className={cn('relative w-full h-full flex items-center justify-center select-none pointer-events-none', className)}
      style={{ isolation: 'isolate' }}
    >
      {/* Layer 0: Optional static human model (skin/hair/pants) */}
      {layers.base && (
        <img
          src={layers.base}
          alt=""
          aria-hidden="true"
          className="absolute inset-0 w-full h-full object-contain"
        />
      )}

      {/* Layer 1: Garment silhouette mask tinted dynamically */}
      <div
        className="absolute inset-0 w-full h-full transition-colors duration-200"
        style={{
          backgroundColor: canvasHex || '#FFFFFF',
          WebkitMaskImage: `url("${layers.mask}")`,
          maskImage: `url("${layers.mask}")`,
          WebkitMaskSize: 'contain',
          maskSize: 'contain',
          WebkitMaskPosition: 'center',
          maskPosition: 'center',
          WebkitMaskRepeat: 'no-repeat',
          maskRepeat: 'no-repeat',
        }}
      />

      {/* Layer 2: Fabric folds & drop shadow (multiply) */}
      {layers.shadow && (
        <img
          src={layers.shadow}
          alt=""
          aria-hidden="true"
          className="absolute inset-0 w-full h-full object-contain mix-blend-multiply"
        />
      )}

      {/* Layer 3: Fabric sheen & fold highlights (screen @ ~20% opacity) */}
      {layers.highlight && (
        <img
          src={layers.highlight}
          alt={alt}
          className="absolute inset-0 w-full h-full object-contain mix-blend-screen"
          style={{ opacity: highlightOpacity }}
        />
      )}
    </div>
  );
}
