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
    <aside className="w-full lg:w-28 flex-shrink-0 flex flex-col items-center py-2 px-1 select-none">
      <div className="text-[10px] font-bold uppercase tracking-wider text-neutral-400 mb-2">
        Views ({placementsList.length})
      </div>

      <div className="flex flex-row lg:flex-col gap-2.5 w-full overflow-x-auto lg:overflow-visible pb-2 lg:pb-0">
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
                'group relative flex flex-col items-center min-w-[76px] lg:min-w-0 lg:w-full p-1.5 rounded-xl border transition-all duration-200 cursor-pointer shrink-0',
                isActive
                  ? 'border-orange-500 bg-orange-50/40 dark:bg-orange-950/20 shadow-md ring-2 ring-orange-500/20'
                  : 'border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-900 hover:border-neutral-300 dark:hover:border-neutral-700'
              )}
            >
              {/* Thumbnail Container */}
              <div className="relative w-full aspect-square rounded-lg overflow-hidden flex items-center justify-center p-1 bg-white">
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
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                    <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500 border border-white"></span>
                  </span>
                )}
              </div>

              {/* Label */}
              <span
                className={cn(
                  'mt-1.5 text-[11px] font-semibold tracking-tight text-center truncate max-w-full',
                  isActive
                    ? 'text-orange-600 dark:text-orange-400 font-bold'
                    : 'text-neutral-600 dark:text-neutral-400 group-hover:text-neutral-900 dark:group-hover:text-neutral-200'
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
