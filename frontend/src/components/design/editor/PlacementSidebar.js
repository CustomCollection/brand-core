'use client';

import { cn } from '@/lib/utils';
import GarmentLayerPreview from '@/components/design/common/GarmentLayerPreview';

const DEFAULT_FALLBACK_PLACEMENTS = [
  { placement: 'fr', placement_label: 'Front', mockup_url: '/mockups/front.svg' },
  { placement: 'bk', placement_label: 'Back', mockup_url: '/mockups/back.svg' },
];

export default function PlacementSidebar({
  activePlacement,
  onSelectPlacement,
  placementsState = {},
  category = null,
  selectedColor = null,
}) {
  const placementsList =
    category?.placements && category.placements.length > 0
      ? category.placements.filter((p) => p.is_enabled !== false)
      : DEFAULT_FALLBACK_PLACEMENTS;

  const canvasHex = selectedColor?.canvas_hex || selectedColor?.hex_code || '#FFFFFF';

  return (
    <aside className="w-full lg:w-28 flex-shrink-0 flex flex-col items-center py-1 lg:py-2 px-0.5 select-none">
      <div className="w-full flex items-center justify-between lg:justify-center mb-2 px-1">
        <span className="text-[10px] font-semibold uppercase tracking-[0.18em] text-text-muted">
          Views ({placementsList.length})
        </span>
      </div>

      <div className="flex flex-row lg:flex-col gap-2 w-full overflow-x-auto lg:overflow-visible pb-2 lg:pb-0 snap-x">
        {placementsList.map((item) => {
          const code = item.placement;
          const label = item.placement_label || code.toUpperCase();
          const isActive = activePlacement === code;
          const placementData = placementsState[code] || {};
          const hasArtwork = !!placementData.hasArtwork;

          return (
            <button
              key={code}
              type="button"
              onClick={() => onSelectPlacement(code)}
              className={cn(
                'group relative flex flex-col items-center min-w-[72px] sm:min-w-[80px] lg:min-w-0 lg:w-full p-1.5 rounded-lg border transition-all duration-200 cursor-pointer shrink-0 snap-start',
                isActive
                  ? 'border-accent bg-secondary/70 shadow-sm ring-2 ring-accent/25'
                  : 'border-border bg-background hover:border-accent/50'
              )}
            >
              {/* Thumbnail Container */}
              <div className="relative w-full aspect-square rounded overflow-hidden flex items-center justify-center p-1 bg-surface">
                <div className="relative w-full h-full flex items-center justify-center transition-transform group-hover:scale-105">
                  <GarmentLayerPreview
                    layers={item.layers}
                    fallbackSrc={item.mockup_url || '/mockups/front.svg'}
                    canvasHex={canvasHex}
                    alt={label}
                  />
                </div>

                {/* Has Artwork Active Dot */}
                {hasArtwork && (
                  <span className="absolute top-1 right-1 flex h-2.5 w-2.5 z-10">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-accent opacity-75"></span>
                    <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-accent border border-background"></span>
                  </span>
                )}
              </div>

              {/* Label */}
              <span
                className={cn(
                  'mt-1.5 text-[10px] uppercase tracking-wider text-center truncate max-w-full',
                  isActive
                    ? 'text-accent-dark font-semibold'
                    : 'text-text-secondary font-medium group-hover:text-text-primary'
                )}
              >
                {label}
              </span>
            </button>
          );
        })}
      </div>
    </aside>
  );
}
