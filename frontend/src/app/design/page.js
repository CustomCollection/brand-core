'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  Shirt,
  Palette,
  ChevronRight,
  Layers,
  Loader2,
  BookmarkCheck,
  Trash2,
  Clock,
  Pencil,
} from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { apiDelete, apiGet, apiPost } from '@/lib/api';
import { DESIGN_ENDPOINTS } from '@/lib/designEndpoints';
import { formatDateShort } from '@/lib/utils';
import GarmentLayerPreview from '@/components/design/common/GarmentLayerPreview';

export default function DesignHubPage() {
  const router = useRouter();
  const { user, isLoading: authLoading } = useAuth();
  const [categories, setCategories] = useState([]);
  const [savedDesigns, setSavedDesigns] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [startingSlug, setStartingSlug] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [failedMainImages, setFailedMainImages] = useState({});

  // Redirect unauthenticated users only after AuthContext hydration completes
  useEffect(() => {
    if (!authLoading && !user) {
      router.replace('/login?next=/design');
    }
  }, [authLoading, user, router]);

  useEffect(() => {
    if (authLoading || !user) return;
    let active = true;
    setIsLoading(true);
    Promise.all([
      apiGet(DESIGN_ENDPOINTS.CATALOG.CATEGORIES),
      apiGet(DESIGN_ENDPOINTS.DESIGNER.SESSIONS),
    ])
      .then(([catData, savedData]) => {
        if (!active) return;
        const catItems = catData?.results || (Array.isArray(catData) ? catData : []);
        const savedItems = savedData?.results || (Array.isArray(savedData) ? savedData : []);
        setCategories(catItems);
        setSavedDesigns(savedItems);
      })
      .catch((err) => {
        console.error('Failed to load design hub data:', err);
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [authLoading, user]);

  const handleStartDesigning = async (slug) => {
    setStartingSlug(slug);
    try {
      const res = await apiPost(DESIGN_ENDPOINTS.DESIGNER.SESSIONS, {
        category_slug: slug,
      });
      if (res?.id) {
        router.push(`/design/${res.id}`);
      }
    } catch (err) {
      alert(err.message || 'Failed to start design session');
      setStartingSlug(null);
    }
  };

  const handleDeleteSaved = async (id, title) => {
    if (!confirm(`Delete saved design "${title}"?`)) return;
    setDeletingId(id);
    try {
      await apiDelete(DESIGN_ENDPOINTS.DESIGNER.SESSION_DETAIL(id));
      setSavedDesigns((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      alert(err.message || 'Failed to delete saved design.');
    } finally {
      setDeletingId(null);
    }
  };

  if (authLoading || !user) {
    return (
      <div className="min-h-[75vh] flex flex-col items-center justify-center pt-24">
        <Loader2 className="w-8 h-8 animate-spin text-orange-500 mb-3" />
        <p className="text-sm font-semibold text-neutral-500">
          {authLoading ? 'Loading your design studio...' : 'Redirecting to login...'}
        </p>
      </div>
    );
  }

  return (
    <div className="container mx-auto px-4 pt-28 pb-14 max-w-6xl space-y-16">
      {/* Hero Header */}
      <div className="text-center max-w-2xl mx-auto">
        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold tracking-wider uppercase bg-orange-100 text-orange-800 dark:bg-orange-950/40 dark:text-orange-300">
          <Palette className="w-3.5 h-3.5 text-orange-600" /> Interactive Product Designer
        </span>
        <h1 className="text-3xl sm:text-5xl font-black mt-3 tracking-tight text-neutral-900 dark:text-neutral-100">
          Design Your Own Apparel
        </h1>
        <p className="text-neutral-500 dark:text-neutral-400 mt-3 text-base sm:text-lg">
          Choose a blank garment, upload or generate AI artwork across supported placements, save your work, and order directly at 300 DPI.
        </p>
        {savedDesigns.length > 0 && (
          <a
            href="#saved"
            className="inline-flex items-center gap-1.5 mt-4 px-4 py-2 rounded-full border border-neutral-200 dark:border-neutral-700 bg-white dark:bg-neutral-900 text-xs font-bold text-neutral-700 dark:text-neutral-200 hover:border-orange-500 transition-colors"
          >
            <BookmarkCheck className="w-3.5 h-3.5 text-orange-500" />
            Jump to Your Saved Designs ({savedDesigns.length})
          </a>
        )}
      </div>

      {/* Garments Grid */}
      <section>
        <div className="flex items-center justify-between mb-6">
          <h2 className="text-xl font-extrabold text-neutral-900 dark:text-neutral-100">
            1. Choose a Blank Garment
          </h2>
          <span className="text-xs font-semibold text-neutral-400">
            {categories.length} Styles Available
          </span>
        </div>

        {isLoading ? (
          <div className="flex flex-col items-center justify-center py-20">
            <Loader2 className="w-8 h-8 animate-spin text-orange-500 mb-3" />
            <p className="text-sm font-semibold text-neutral-500">Loading customizable blanks...</p>
          </div>
        ) : categories.length === 0 ? (
          <div className="text-center py-16 bg-neutral-50 dark:bg-neutral-900 rounded-3xl border border-neutral-200 dark:border-neutral-800 p-8">
            <Shirt className="w-12 h-12 text-neutral-400 mx-auto mb-3" />
            <h3 className="text-lg font-bold mb-1">No Categories Configured</h3>
            <p className="text-xs text-neutral-500">
              Please add customizable categories in Django Admin under Catalog &gt; Categories.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
            {categories.map((cat) => {
              const isStarting = startingSlug === cat.slug;
              return (
                <div
                  key={cat.id}
                  className="group relative bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 rounded-3xl p-6 shadow-sm hover:shadow-xl hover:border-orange-500/50 transition-all duration-300 flex flex-col justify-between"
                >
                  <div>
                    <div className="relative aspect-square w-full rounded-2xl bg-white border border-neutral-100 dark:border-neutral-800 overflow-hidden flex items-center justify-center p-4 mb-5">
                      <div className="w-full h-full group-hover:scale-105 transition-transform duration-300">
                        {cat.main_image && !failedMainImages[cat.slug] ? (
                          <img
                            src={cat.main_image}
                            alt={cat.name}
                            onError={() =>
                              setFailedMainImages((prev) => ({ ...prev, [cat.slug]: true }))
                            }
                            className="w-full h-full object-contain select-none pointer-events-none"
                          />
                        ) : (
                          <GarmentLayerPreview
                            layers={cat.front_layers}
                            fallbackSrc={cat.front_mockup || '/mockups/front.svg'}
                            canvasHex="#FFFFFF"
                            alt={cat.name}
                          />
                        )}
                      </div>
                      <div className="absolute top-3 left-3 bg-white/90 dark:bg-neutral-900/90 backdrop-blur-xs px-2.5 py-1 rounded-full text-[10px] font-extrabold uppercase tracking-wider text-neutral-700 dark:text-neutral-300 shadow-xs flex items-center gap-1">
                        <Layers className="w-3 h-3 text-orange-500" /> {cat.placements_count || 6} Placements
                      </div>
                    </div>

                    <h3 className="text-lg font-extrabold text-neutral-900 dark:text-neutral-100 group-hover:text-orange-600 dark:group-hover:text-orange-400 transition-colors">
                      {cat.name}
                    </h3>
                    <p className="text-xs text-neutral-500 dark:text-neutral-400 line-clamp-2 mt-1.5 leading-relaxed">
                      {cat.short_description || 'Premium customizable garment ready for DTF printing.'}
                    </p>

                    <div className="flex items-center gap-3 mt-4 text-[11px] font-semibold text-neutral-500">
                      <span className="flex items-center gap-1">
                        <span className="w-2 h-2 rounded-full bg-emerald-500"></span>
                        {cat.colors_count || 10} Colors
                      </span>
                      <span>•</span>
                      <span>{cat.sizes_count || 7} Sizes</span>
                      <span>•</span>
                      <span className="text-neutral-700 dark:text-neutral-300 font-bold">
                        From ₹{parseFloat(cat.base_price).toFixed(0)}
                      </span>
                    </div>
                  </div>

                  <div className="pt-6 mt-6 border-t border-neutral-100 dark:border-neutral-800">
                    <button
                      type="button"
                      disabled={isStarting}
                      onClick={() => handleStartDesigning(cat.slug)}
                      className="w-full py-3.5 px-4 rounded-xl bg-neutral-900 hover:bg-orange-500 text-white font-bold text-xs uppercase tracking-wider flex items-center justify-center gap-2 transition-all shadow-sm hover:shadow-md cursor-pointer disabled:opacity-50"
                    >
                      {isStarting ? (
                        <>
                          <Loader2 className="w-4 h-4 animate-spin" />
                          <span>Initializing Studio...</span>
                        </>
                      ) : (
                        <>
                          <span>Start Designing</span>
                          <ChevronRight className="w-4 h-4" />
                        </>
                      )}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Your Saved Designs Section */}
      <section id="saved" className="scroll-mt-28 pt-6 border-t border-neutral-200 dark:border-neutral-800">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h2 className="text-xl font-extrabold text-neutral-900 dark:text-neutral-100 flex items-center gap-2">
              <BookmarkCheck className="w-5 h-5 text-orange-500" />
              Your Saved Designs
            </h2>
            <p className="text-xs text-neutral-500 mt-1">
              Pick up any saved design right where you left off — all placements, artwork positions, and sizes preserved.
            </p>
          </div>
          <span className="text-xs font-semibold text-neutral-400">
            {savedDesigns.length} Saved
          </span>
        </div>

        {isLoading ? null : savedDesigns.length === 0 ? (
          <div className="rounded-3xl border border-dashed border-neutral-300 dark:border-neutral-700 bg-neutral-50/70 dark:bg-neutral-900/50 p-10 text-center">
            <BookmarkCheck className="w-10 h-10 text-neutral-400 mx-auto mb-3" />
            <h3 className="text-sm font-bold text-neutral-700 dark:text-neutral-200">
              No saved designs yet
            </h3>
            <p className="text-xs text-neutral-500 mt-1">
              Open a blank garment above, add your artwork, and click &ldquo;Save&rdquo; to build your library.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {savedDesigns.map((design) => {
              const colorHex = design.selected_color_detail?.hex_code || '#FFFFFF';
              const thumbUrl = design.preview_thumbnail_url || design.active_placements?.[0]?.preview_mockup_url;
              return (
                <div
                  key={design.id}
                  className="group bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 rounded-3xl p-5 shadow-sm hover:shadow-xl hover:border-orange-500/40 transition-all flex flex-col justify-between"
                >
                  <div>
                    <Link
                      href={`/design/${design.id}`}
                      className="block relative aspect-square w-full rounded-2xl bg-white border border-neutral-100 dark:border-neutral-800 overflow-hidden mb-4"
                    >
                      {thumbUrl ? (
                        <img
                          src={thumbUrl}
                          alt={design.title}
                          className="w-full h-full object-contain group-hover:scale-105 transition-transform duration-300"
                        />
                      ) : (
                        <GarmentLayerPreview
                          layers={design.front_layers}
                          fallbackSrc={design.category_main_image || '/mockups/front.svg'}
                          canvasHex={colorHex}
                          alt={design.title}
                        />
                      )}
                      {design.active_placements_count > 0 && (
                        <span className="absolute top-3 left-3 bg-white/95 dark:bg-neutral-900/95 px-2.5 py-1 rounded-full text-[10px] font-bold text-orange-600 shadow-xs">
                          {design.active_placements_count} Placement{design.active_placements_count > 1 ? 's' : ''}
                        </span>
                      )}
                    </Link>

                    <div className="flex items-start justify-between gap-2">
                      <Link href={`/design/${design.id}`} className="min-w-0 flex-1">
                        <h3 className="text-base font-extrabold text-neutral-900 dark:text-neutral-100 truncate group-hover:text-orange-600 transition-colors">
                          {design.title}
                        </h3>
                      </Link>
                      <button
                        type="button"
                        disabled={deletingId === design.id}
                        onClick={() => handleDeleteSaved(design.id, design.title)}
                        title="Delete saved design"
                        className="p-1.5 rounded-lg text-neutral-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30 transition-colors cursor-pointer disabled:opacity-50"
                      >
                        {deletingId === design.id ? (
                          <Loader2 className="w-4 h-4 animate-spin" />
                        ) : (
                          <Trash2 className="w-4 h-4" />
                        )}
                      </button>
                    </div>

                    <p className="text-xs text-neutral-500 mt-0.5 truncate">{design.category_name}</p>

                    <div className="flex flex-wrap items-center gap-2 mt-3 text-[11px] font-semibold text-neutral-600 dark:text-neutral-300">
                      {design.selected_color_detail && (
                        <span className="inline-flex items-center gap-1.5 bg-neutral-100 dark:bg-neutral-800 px-2 py-0.5 rounded-full">
                          <span
                            className="w-2.5 h-2.5 rounded-full border border-neutral-300"
                            style={{ backgroundColor: colorHex }}
                          />
                          {design.selected_color_detail.name}
                        </span>
                      )}
                      {design.selected_size_detail && (
                        <span className="bg-neutral-100 dark:bg-neutral-800 px-2 py-0.5 rounded-full">
                          Size {design.selected_size_detail.name}
                        </span>
                      )}
                      <span className="inline-flex items-center gap-1 text-neutral-400 ml-auto">
                        <Clock className="w-3 h-3" />
                        {formatDateShort(design.updated_at)}
                      </span>
                    </div>
                  </div>

                  <div className="pt-4 mt-4 border-t border-neutral-100 dark:border-neutral-800">
                    <Link
                      href={`/design/${design.id}`}
                      className="w-full py-2.5 px-4 rounded-xl bg-neutral-900 hover:bg-orange-500 text-white font-bold text-xs uppercase tracking-wider flex items-center justify-center gap-1.5 transition-colors"
                    >
                      <Pencil className="w-3.5 h-3.5" />
                      <span>Open in Studio</span>
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
