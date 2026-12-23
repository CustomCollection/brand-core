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
      <div className="min-h-[75vh] flex flex-col items-center justify-center pt-24 bg-background">
        <Loader2 className="w-8 h-8 animate-spin text-accent mb-3" />
        <p className="text-xs uppercase tracking-widest text-text-secondary">
          {authLoading ? 'Loading your design studio...' : 'Redirecting to sign in...'}
        </p>
      </div>
    );
  }

  return (
    <div className="bg-background min-h-screen">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8 pt-24 sm:pt-32 pb-16 space-y-14 sm:space-y-16">
        {/* Editorial Hero Header */}
        <div className="text-center max-w-2xl mx-auto">
          <span className="inline-flex items-center gap-2 px-3.5 py-1 border border-accent/40 bg-surface text-[11px] font-semibold tracking-[0.22em] uppercase text-accent-dark">
            <Palette className="w-3.5 h-3.5 text-accent" /> Interactive Product Designer
          </span>
          <h1 className="text-2xl sm:text-4xl font-light uppercase tracking-[0.18em] text-text-primary mt-4 leading-snug">
            Design Your Own Apparel
          </h1>
          <p className="text-text-secondary mt-3 text-sm sm:text-base font-light leading-relaxed max-w-xl mx-auto">
            Choose a blank garment, upload or generate AI artwork across supported placements, save your work, and order directly at 300 DPI.
          </p>
          {savedDesigns.length > 0 && (
            <a
              href="#saved"
              className="inline-flex items-center gap-2 mt-5 px-5 py-2.5 border border-border bg-background text-xs font-semibold uppercase tracking-widest text-text-primary hover:border-accent hover:text-accent-dark transition-colors"
            >
              <BookmarkCheck className="w-3.5 h-3.5 text-accent" />
              <span>Your Saved Designs ({savedDesigns.length})</span>
            </a>
          )}
        </div>

        {/* Garments Grid */}
        <section>
          <div className="flex items-end justify-between border-b border-border pb-3 mb-7">
            <h2 className="text-sm sm:text-base font-semibold uppercase tracking-[0.16em] text-text-primary">
              1. Choose a Blank Garment
            </h2>
            <span className="text-[11px] uppercase tracking-widest text-text-muted">
              {categories.length} Styles Available
            </span>
          </div>

          {isLoading ? (
            <div className="flex flex-col items-center justify-center py-20">
              <Loader2 className="w-8 h-8 animate-spin text-accent mb-3" />
              <p className="text-xs uppercase tracking-widest text-text-secondary">Loading customizable blanks...</p>
            </div>
          ) : categories.length === 0 ? (
            <div className="text-center py-16 bg-surface border border-border p-8">
              <Shirt className="w-12 h-12 text-text-muted mx-auto mb-3" />
              <h3 className="text-sm font-semibold uppercase tracking-widest text-text-primary mb-1">
                No Categories Configured
              </h3>
              <p className="text-xs text-text-secondary">
                Please add customizable categories in Django Admin under Catalog &gt; Categories.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6 sm:gap-8">
              {categories.map((cat) => {
                const isStarting = startingSlug === cat.slug;
                return (
                  <div
                    key={cat.id}
                    className="group relative bg-background border border-border hover:border-accent transition-all duration-300 p-5 flex flex-col justify-between shadow-2xs hover:shadow-md"
                  >
                    <div>
                      <div className="relative aspect-square w-full bg-surface border border-border-light overflow-hidden flex items-center justify-center p-4 mb-5">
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
                        <div className="absolute top-3 left-3 bg-background/95 border border-border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-text-primary flex items-center gap-1.5">
                          <Layers className="w-3 h-3 text-accent" /> {cat.placements_count || 6} Placements
                        </div>
                      </div>

                      <h3 className="text-sm font-semibold uppercase tracking-wider text-text-primary group-hover:text-accent-dark transition-colors">
                        {cat.name}
                      </h3>
                      <p className="text-xs text-text-secondary line-clamp-2 mt-1.5 leading-relaxed font-light">
                        {cat.short_description || 'Premium customizable garment ready for DTF printing.'}
                      </p>

                      <div className="flex items-center gap-2.5 mt-4 text-[11px] font-medium text-text-secondary">
                        <span className="flex items-center gap-1.5">
                          <span className="w-2 h-2 rounded-full bg-accent"></span>
                          {cat.colors_count || 10} Colors
                        </span>
                        <span className="text-border">•</span>
                        <span>{cat.sizes_count || 7} Sizes</span>
                        <span className="text-border">•</span>
                        <span className="text-text-primary font-semibold">
                          From ₹{parseFloat(cat.base_price).toFixed(0)}
                        </span>
                      </div>
                    </div>

                    <div className="pt-5 mt-5 border-t border-border-light">
                      <button
                        type="button"
                        disabled={isStarting}
                        onClick={() => handleStartDesigning(cat.slug)}
                        className="w-full py-3.5 px-4 bg-primary hover:bg-accent text-background hover:text-primary font-semibold text-xs uppercase tracking-[0.15em] flex items-center justify-center gap-2 transition-all cursor-pointer disabled:opacity-50"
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
        <section id="saved" className="scroll-mt-28 pt-8 border-t border-border">
          <div className="flex items-end justify-between mb-7">
            <div>
              <h2 className="text-sm sm:text-base font-semibold uppercase tracking-[0.16em] text-text-primary flex items-center gap-2">
                <BookmarkCheck className="w-4 h-4 text-accent" />
                Your Saved Designs
              </h2>
              <p className="text-xs text-text-secondary mt-1 font-light">
                Pick up any saved design right where you left off — all placements, artwork positions, and sizes preserved.
              </p>
            </div>
            <span className="text-[11px] uppercase tracking-widest text-text-muted shrink-0">
              {savedDesigns.length} Saved
            </span>
          </div>

          {isLoading ? null : savedDesigns.length === 0 ? (
            <div className="border border-dashed border-border bg-surface p-10 text-center">
              <BookmarkCheck className="w-9 h-9 text-text-muted mx-auto mb-3" />
              <h3 className="text-xs font-semibold uppercase tracking-widest text-text-primary">
                No saved designs yet
              </h3>
              <p className="text-xs text-text-secondary mt-1.5 font-light">
                Open a blank garment above, add your artwork, and click &ldquo;Save Design&rdquo; to build your library.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
              {savedDesigns.map((design) => {
                const colorHex = design.selected_color_detail?.hex_code || '#FFFFFF';
                const thumbUrl = design.preview_thumbnail_url || design.active_placements?.[0]?.preview_mockup_url;
                return (
                  <div
                    key={design.id}
                    className="group bg-background border border-border hover:border-accent transition-all p-5 flex flex-col justify-between shadow-2xs hover:shadow-md"
                  >
                    <div>
                      <Link
                        href={`/design/${design.id}`}
                        className="block relative aspect-square w-full bg-surface border border-border-light overflow-hidden mb-4"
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
                          <span className="absolute top-3 left-3 bg-background/95 border border-accent/40 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-accent-dark">
                            {design.active_placements_count} Placement{design.active_placements_count > 1 ? 's' : ''}
                          </span>
                        )}
                      </Link>

                      <div className="flex items-start justify-between gap-2">
                        <Link href={`/design/${design.id}`} className="min-w-0 flex-1">
                          <h3 className="text-xs sm:text-sm font-semibold uppercase tracking-wider text-text-primary truncate group-hover:text-accent-dark transition-colors">
                            {design.title}
                          </h3>
                        </Link>
                        <button
                          type="button"
                          disabled={deletingId === design.id}
                          onClick={() => handleDeleteSaved(design.id, design.title)}
                          title="Delete saved design"
                          className="p-1.5 text-text-muted hover:text-error hover:bg-error-light transition-colors cursor-pointer disabled:opacity-50"
                        >
                          {deletingId === design.id ? (
                            <Loader2 className="w-4 h-4 animate-spin" />
                          ) : (
                            <Trash2 className="w-4 h-4" />
                          )}
                        </button>
                      </div>

                      <p className="text-xs text-text-secondary mt-0.5 truncate font-light">{design.category_name}</p>

                      <div className="flex flex-wrap items-center gap-2 mt-3 text-[11px] font-medium text-text-secondary">
                        {design.selected_color_detail && (
                          <span className="inline-flex items-center gap-1.5 bg-surface border border-border-light px-2 py-0.5">
                            <span
                              className="w-2.5 h-2.5 rounded-full border border-border"
                              style={{ backgroundColor: colorHex }}
                            />
                            {design.selected_color_detail.name}
                          </span>
                        )}
                        {design.selected_size_detail && (
                          <span className="bg-surface border border-border-light px-2 py-0.5">
                            Size {design.selected_size_detail.name}
                          </span>
                        )}
                        <span className="inline-flex items-center gap-1 text-text-muted ml-auto">
                          <Clock className="w-3 h-3" />
                          {formatDateShort(design.updated_at)}
                        </span>
                      </div>
                    </div>

                    <div className="pt-4 mt-4 border-t border-border-light">
                      <Link
                        href={`/design/${design.id}`}
                        className="w-full py-2.5 px-4 bg-primary hover:bg-accent text-background hover:text-primary font-semibold text-xs uppercase tracking-[0.15em] flex items-center justify-center gap-1.5 transition-colors"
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
    </div>
  );
}
