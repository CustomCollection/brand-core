'use client';

import { useState, useRef } from 'react';
import { Upload, Sparkles, Check, AlertTriangle, ShieldCheck, ChevronRight, Save, ShoppingBag, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';

const ZONE_LABELS = {
  front: 'Front',
  back: 'Back',
  left_pocket: 'Left Pocket',
  right_pocket: 'Right Pocket',
  left_chest: 'Left Chest',
  right_chest: 'Right Chest',
  pocket: 'Pocket',
  left_sleeve: 'Left Sleeve',
  right_sleeve: 'Right Sleeve',
  fr: 'Front',
  bk: 'Back',
  lp: 'Left Pocket',
  rp: 'Right Pocket',
  ls: 'Left Sleeve',
  rs: 'Right Sleeve',
};

function fmtRupees(val) {
  const num = Number(val || 0);
  return Number.isInteger(num) ? `₹${num}` : `₹${num.toFixed(2)}`;
}

export default function DesignMetricsPanel({
  category,
  selectedColor,
  onSelectColor,
  selectedSize,
  onSelectSize,
  selectedPrintingMethod,
  onSelectPrintingMethod,
  metrics,
  activePlacement,
  pricing,
  isPricingLoading = false,
  onAddArtwork,
  onOpenAIDrawer,
  onSave,
  onProceedToOrder,
  isSaving,
  isExportingOrder = false,
  saveStatus,
  lastSavedAt = '',
}) {
  const [activeTab, setActiveTab] = useState('design'); // 'design' | 'details'
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef(null);

  // Available options from category
  const colors = category?.colors || [];
  const sizes = category?.sizes || [];
  const printingMethods = category?.printing_methods || [];

  // File picker handler
  const handleFileChange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setIsUploading(true);
    try {
      await onAddArtwork(file);
    } catch (err) {
      alert(err.message || 'Failed to upload artwork.');
    } finally {
      setIsUploading(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  // Compute live price breakdown from /api/pricing/calculate/ (fallback to category display base)
  const displayBasePrice = Number(
    pricing?.base_display_price ?? category?.display_base_price ?? category?.base_price ?? 0
  );
  const printTotal = Number(pricing?.print_total ?? 0);
  const gstAmount = Number(pricing?.gst_amount ?? 0);
  const gstPercent = pricing?.gst_percent ? Number(pricing.gst_percent) : 5;
  const placementsBreakdown = pricing?.placements_breakdown || [];
  const totalEstimateBeforeShipping = displayBasePrice + printTotal + gstAmount;

  // Placement label
  const placementLabels = {
    fr: 'Front Placement',
    bk: 'Back Placement',
    lp: 'Left Pocket Placement',
    rp: 'Right Pocket Placement',
    ls: 'Left Sleeve Placement',
    rs: 'Right Sleeve Placement',
  };

  return (
    <aside className="w-full lg:w-96 flex flex-col bg-background border border-border rounded-xl shadow-sm overflow-hidden">
      {/* Top Tabs */}
      <div className="flex border-b border-border bg-surface">
        <button
          type="button"
          onClick={() => setActiveTab('design')}
          className={cn(
            'flex-1 py-3.5 text-xs font-semibold uppercase tracking-[0.15em] transition-colors cursor-pointer text-center',
            activeTab === 'design'
              ? 'text-text-primary border-b-2 border-accent bg-background'
              : 'text-text-secondary hover:text-text-primary'
          )}
        >
          Design
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('details')}
          className={cn(
            'flex-1 py-3.5 text-xs font-semibold uppercase tracking-[0.15em] transition-colors cursor-pointer text-center',
            activeTab === 'details'
              ? 'text-text-primary border-b-2 border-accent bg-background'
              : 'text-text-secondary hover:text-text-primary'
          )}
        >
          Product Details
        </button>
      </div>

      <div className="p-4 sm:p-6 flex-1 overflow-y-auto space-y-5 sm:space-y-6">
        {activeTab === 'design' ? (
          <>
            {/* Active Placement Indicator */}
            <div className="flex items-center justify-between pb-3 border-b border-border-light">
              <span className="text-[11px] font-semibold uppercase tracking-widest text-text-muted">
                Active View
              </span>
              <span className="text-[11px] font-semibold uppercase tracking-wider text-accent-dark bg-secondary border border-accent/30 px-2.5 py-0.5 rounded">
                {placementLabels[activePlacement] || activePlacement}
              </span>
            </div>

            {/* Hidden File Input */}
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/svg+xml"
              className="hidden"
              onChange={handleFileChange}
            />

            {/* Dual Action Buttons: Add Design & Design by AI */}
            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                disabled={isUploading}
                onClick={() => fileInputRef.current?.click()}
                className="py-3 px-3 rounded-lg bg-primary hover:bg-primary/90 text-background font-semibold text-xs uppercase tracking-wider shadow-xs transition-all flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
                title="Upload image from your device"
              >
                {isUploading ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin shrink-0" />
                    <span className="truncate">Uploading...</span>
                  </>
                ) : (
                  <>
                    <Upload className="w-4 h-4 shrink-0" />
                    <span className="truncate">Add Design</span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={onOpenAIDrawer}
                className="py-3 px-3 rounded-lg bg-accent hover:bg-accent-dark text-primary font-semibold text-xs uppercase tracking-wider shadow-xs transition-all flex items-center justify-center gap-1.5 cursor-pointer group"
                title="Design with AI Artwork Studio"
              >
                <Sparkles className="w-4 h-4 text-primary group-hover:rotate-12 transition-transform shrink-0" />
                <span className="truncate">Design by AI</span>
              </button>
            </div>

            {/* Live Design Metrics Box */}
            <div className="bg-surface border border-border rounded-lg p-4 space-y-2">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-text-muted mb-1">
                Design Position &amp; Resolution
              </div>

              <div className="flex items-center justify-between text-xs py-1 border-b border-border-light">
                <span className="text-text-secondary">Width</span>
                <span className="font-semibold text-text-primary">
                  {metrics?.widthInches ? `${metrics.widthInches.toFixed(2)} in` : '0.00 in'}
                </span>
              </div>

              <div className="flex items-center justify-between text-xs py-1 border-b border-border-light">
                <span className="text-text-secondary">Height</span>
                <span className="font-semibold text-text-primary">
                  {metrics?.heightInches ? `${metrics.heightInches.toFixed(2)} in` : '0.00 in'}
                </span>
              </div>

              <div className="flex items-center justify-between text-xs py-1 border-b border-border-light">
                <span className="text-text-secondary">Source DPI</span>
                <span className="font-semibold text-text-primary">
                  {metrics?.hasArtwork ? `${metrics.dpi} DPI` : '—'}
                </span>
              </div>

              <div className="flex items-center justify-between gap-2 text-xs py-1 border-b border-border-light">
                <span className="text-text-secondary shrink-0">Export Quality</span>
                <div className="text-right">
                  {!metrics?.hasArtwork ? (
                    <span className="text-text-muted text-[11px]">No Design Placed</span>
                  ) : metrics?.dpi >= 300 ? (
                    <span className="inline-flex items-center gap-1 text-success font-semibold bg-success-light px-2 py-0.5 rounded text-[11px]">
                      <ShieldCheck className="w-3.5 h-3.5" /> 300+ DPI Print-Ready
                    </span>
                  ) : metrics?.dpi >= 72 ? (
                    <span className="inline-flex items-center gap-1 text-accent-dark font-semibold bg-secondary border border-accent/30 px-2 py-0.5 rounded text-[11px]">
                      Auto-upscale to 300 DPI on export
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-warning font-semibold bg-warning-light px-2 py-0.5 rounded text-[11px]">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0" /> Soft source (&lt;72 DPI) • Auto-upscales to 300 DPI
                    </span>
                  )}
                </div>
              </div>

              <div className="flex items-center justify-between text-xs pt-1">
                <span className="text-text-secondary">Design Angle</span>
                <span className="font-semibold text-text-primary font-mono">
                  {metrics?.rotationAngle ? `${metrics.rotationAngle.toFixed(1)}°` : '0.0°'}
                </span>
              </div>
            </div>

            {/* Printing Options */}
            <div className="space-y-2">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-text-muted">
                Printing Options
              </div>
              <div className="space-y-1.5">
                {printingMethods.map((method) => {
                  const isSelected = selectedPrintingMethod?.id === method.id;
                  return (
                    <label
                      key={method.id}
                      className={cn(
                        'flex items-center justify-between p-3 rounded-lg border transition-all cursor-pointer text-xs',
                        isSelected
                          ? 'border-accent bg-secondary/50 text-text-primary'
                          : 'border-border hover:border-accent/50'
                      )}
                    >
                      <div className="flex items-center gap-2.5">
                        <input
                          type="radio"
                          name="printing_method"
                          checked={isSelected}
                          onChange={() => onSelectPrintingMethod(method)}
                          className="w-4 h-4 accent-accent border-border"
                        />
                        <span className="font-medium">{method.name}</span>
                      </div>
                      <span className="text-[11px] text-text-muted">
                        {method.additional_cost > 0 ? `+₹${method.additional_cost}` : 'Included'}
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>

            {/* Product Colors Swatches */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-semibold uppercase tracking-[0.18em] text-text-muted">
                  Product Colors
                </span>
                <span className="text-xs font-medium text-text-primary">
                  {selectedColor?.name || 'Select Color'}
                </span>
              </div>

              <div className="flex flex-wrap gap-2.5 pt-1">
                {colors.map((color) => {
                  const isSelected = selectedColor?.id === color.id;
                  return (
                    <button
                      key={color.id}
                      type="button"
                      title={color.name}
                      onClick={() => onSelectColor(color)}
                      className={cn(
                        'w-8 h-8 rounded-full border-2 transition-all cursor-pointer relative shadow-2xs hover:scale-110 flex items-center justify-center',
                        isSelected
                          ? 'border-accent ring-2 ring-accent/35 scale-110'
                          : 'border-border'
                      )}
                      style={{ backgroundColor: color.swatch_hex || color.hex_code }}
                    >
                      {isSelected && (
                        <Check
                          className={cn(
                            'w-4 h-4',
                            ['#ffffff', '#fff', '#f5f5f0', '#fffae7', '#e6e6fa', '#ffd5db', '#bffcf7', '#ccf5c9', '#ffdec6'].includes(
                              (color.swatch_hex || color.hex_code || '').toLowerCase()
                            )
                              ? 'text-primary'
                              : 'text-white'
                          )}
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Available Sizes Chips */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-semibold uppercase tracking-[0.18em] text-text-muted">
                  Available Sizes
                </span>
                <span className="text-xs font-medium text-text-secondary">
                  {sizes.length} Sizes
                </span>
              </div>

              <div className="flex flex-wrap gap-2">
                {sizes.map((size) => {
                  const isSelected = selectedSize?.id === size.id;
                  return (
                    <button
                      key={size.id}
                      type="button"
                      onClick={() => onSelectSize(size)}
                      className={cn(
                        'px-3.5 py-1.5 rounded border text-xs font-semibold tracking-wider transition-all cursor-pointer',
                        isSelected
                          ? 'bg-primary text-background border-primary shadow-2xs'
                          : 'bg-background border-border text-text-primary hover:border-accent'
                      )}
                    >
                      {size.name}
                    </button>
                  );
                })}
              </div>
            </div>
          </>
        ) : (
          /* Product Details Tab */
          <div className="space-y-4 text-xs leading-relaxed text-text-secondary font-light">
            <div>
              <h4 className="font-semibold uppercase tracking-wider text-sm text-text-primary mb-1.5">
                {category?.name}
              </h4>
              <p>{category?.description || category?.short_description}</p>
            </div>

            <div className="border-t border-border-light pt-3 space-y-2">
              <div className="font-semibold uppercase tracking-wider text-[11px] text-text-primary">
                Specifications
              </div>
              <ul className="list-disc pl-4 space-y-1 text-text-secondary">
                <li>100% Super Combed Cotton</li>
                <li>Bio-washed &amp; Pre-shrunk fabric</li>
                <li>Ribbed crew neckline &amp; double stitching</li>
                <li>Supported for DTG and DTF high-resolution prints</li>
              </ul>
            </div>
          </div>
        )}
      </div>

      {/* Bottom Action Footer */}
      <div className="p-4 sm:p-5 border-t border-border bg-surface space-y-3">
        {/* Live Price Breakdown */}
        <div
          className={cn(
            'rounded-lg bg-background border border-border p-3 space-y-1.5 text-xs transition-opacity',
            isPricingLoading && 'opacity-70 animate-pulse'
          )}
        >
          <div className="flex items-center justify-between text-text-secondary">
            <span>Base Tee</span>
            <span className="font-medium text-text-primary">{fmtRupees(displayBasePrice)}</span>
          </div>

          {placementsBreakdown.length > 0 ? (
            placementsBreakdown.map((item, idx) => (
              <div key={`${item.zone}-${idx}`} className="flex items-center justify-between text-text-secondary gap-2">
                <span className="truncate">
                  {ZONE_LABELS[item.zone] || item.zone}
                  {item.width_in && item.height_in
                    ? ` (${Number(item.width_in).toFixed(1)}" × ${Number(item.height_in).toFixed(1)}")`
                    : ''}
                </span>
                <span className="font-medium text-text-primary shrink-0">{fmtRupees(item.cost)}</span>
              </div>
            ))
          ) : (
            <div className="flex items-center justify-between text-text-muted">
              <span>Custom Print(s)</span>
              <span>₹0</span>
            </div>
          )}

          <div className="flex items-center justify-between text-text-secondary">
            <span>Estimated GST ({gstPercent}%)</span>
            <span className="font-medium text-text-primary">{fmtRupees(gstAmount)}</span>
          </div>

          <div className="border-t border-border-light pt-2 flex items-center justify-between">
            <div>
              <span className="text-[10px] uppercase font-semibold text-text-muted block tracking-widest">
                Total Estimate
              </span>
              <span className="text-[10px] text-text-muted">Before shipping</span>
            </div>
            <div className="text-right">
              <span className="text-2xl font-light text-text-primary" data-testid="studio-total-estimate">
                {fmtRupees(totalEstimateBeforeShipping)}
              </span>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-end min-h-[20px]">
          {saveStatus === 'saving' ? (
            <span className="inline-flex items-center gap-1 text-xs font-medium text-text-secondary">
              <Loader2 className="w-3.5 h-3.5 animate-spin" /> Saving...
            </span>
          ) : saveStatus === 'saved' || lastSavedAt ? (
            <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-success bg-success-light px-2.5 py-1 rounded animate-in fade-in">
              <Check className="w-3.5 h-3.5" /> {lastSavedAt ? `Saved at ${lastSavedAt}` : 'Saved'}
            </span>
          ) : null}
        </div>

        <div className="grid grid-cols-2 gap-2.5">
          <button
            type="button"
            disabled={isSaving}
            onClick={onSave}
            className="py-3 px-3 rounded-lg border border-border bg-background hover:border-primary text-text-primary font-semibold text-xs uppercase tracking-wider flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
          >
            {isSaving ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Save className="w-4 h-4" />
            )}
            <span>Save Design</span>
          </button>

          <button
            type="button"
            disabled={isSaving || isExportingOrder}
            onClick={onProceedToOrder || onSave}
            className="py-3 px-3 rounded-lg bg-primary hover:bg-accent text-background hover:text-primary font-semibold text-xs uppercase tracking-wider flex items-center justify-center gap-1.5 shadow-sm transition-all cursor-pointer disabled:opacity-50"
          >
            {isExportingOrder ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <ShoppingBag className="w-4 h-4" />
            )}
            <span>{isExportingOrder ? 'Exporting...' : 'Order Now'}</span>
          </button>
        </div>
      </div>
    </aside>
  );
}
