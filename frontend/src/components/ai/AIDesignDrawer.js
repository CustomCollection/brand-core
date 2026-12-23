'use client';

import { useState, useRef, useEffect } from 'react';
import {
  Sparkles,
  X,
  Plus,
  Coins,
  Send,
  Image as ImageIcon,
  Trash2,
  Check,
  Loader2,
  AlertCircle,
  MessageSquare,
  Maximize2,
  Shirt,
  Info,
  CreditCard,
  ShieldCheck,
  Zap,
  PanelLeft,
} from 'lucide-react';
import useAIChat from '@/hooks/useAIChat';
import { useToast } from '@/components/ui/Toast';
import { apiGet, apiPost } from '@/lib/api';
import { DESIGN_ENDPOINTS } from '@/lib/designEndpoints';
import { cn } from '@/lib/utils';

export default function AIDesignDrawer({
  isOpen,
  onClose,
  activePlacement = 'fr',
  placementLabel = 'Front',
  onUseArtwork, // Callback when user clicks 'Use It'
}) {
  const toast = useToast();
  const {
    conversations,
    activeChatId,
    setActiveChatId,
    activeConversation,
    tokenBalance,
    isLoadingChats,
    isLoadingConversation,
    isGenerating,
    loadingStage,
    error,
    createNewChat,
    deleteChat,
    deleteArtwork,
    sendMessage,
    refreshTokenBalance,
  } = useAIChat();

  const [promptInput, setPromptInput] = useState('');
  const [referenceFile, setReferenceFile] = useState(null);
  const [referencePreviewUrl, setReferencePreviewUrl] = useState('');
  const [selectedImagePreview, setSelectedImagePreview] = useState(null);
  const [usedArtworkId, setUsedArtworkId] = useState(null);
  const [isHistoryOpen, setIsHistoryOpen] = useState(false);

  // Buy Tokens Modal State
  const [isBuyTokensModalOpen, setIsBuyTokensModalOpen] = useState(false);
  const [tokenPackages, setTokenPackages] = useState([]);
  const [isLoadingPackages, setIsLoadingPackages] = useState(false);
  const [purchasingPackageId, setPurchasingPackageId] = useState(null);

  const fileInputRef = useRef(null);
  const chatScrollRef = useRef(null);

  // Auto-scroll chat to bottom on new messages
  useEffect(() => {
    if (chatScrollRef.current) {
      chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
    }
  }, [activeConversation?.messages, isGenerating]);

  // Load Razorpay JS SDK dynamically
  const loadRazorpaySDK = () => {
    return new Promise((resolve) => {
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
  };

  // Open Buy Tokens modal & load active packages
  const handleOpenBuyTokens = async () => {
    setIsBuyTokensModalOpen(true);
    setIsLoadingPackages(true);
    try {
      const data = await apiGet(DESIGN_ENDPOINTS.AI_STUDIO.TOKEN_PACKAGES);
      const list = Array.isArray(data?.results) ? data.results : Array.isArray(data) ? data : [];
      setTokenPackages(list);
    } catch (err) {
      toast.error('Failed to load token packages. Please try again.');
    } finally {
      setIsLoadingPackages(false);
    }
  };

  // Handle Razorpay checkout for token pack
  const handleBuyPackage = async (pkg) => {
    setPurchasingPackageId(pkg.id);
    try {
      const isLoaded = await loadRazorpaySDK();
      if (!isLoaded) {
        toast.error('Could not load Razorpay payment gateway. Please check your internet connection.');
        setPurchasingPackageId(null);
        return;
      }

      const orderData = await apiPost(DESIGN_ENDPOINTS.AI_STUDIO.CREATE_TOKEN_ORDER, {
        package_id: pkg.id,
      });

      const rzp = new window.Razorpay({
        key: orderData.razorpay_key_id || process.env.NEXT_PUBLIC_RAZORPAY_KEY_ID,
        amount: orderData.amount,
        currency: orderData.currency || 'INR',
        name: 'CustomCollection',
        description: `Purchase ${pkg.name} (${pkg.tokens} AI Tokens)`,
        order_id: orderData.razorpay_order_id,
        handler: async (response) => {
          try {
            const verifyRes = await apiPost(DESIGN_ENDPOINTS.AI_STUDIO.VERIFY_TOKEN_PAYMENT, {
              package_id: pkg.id,
              razorpay_order_id: response.razorpay_order_id,
              razorpay_payment_id: response.razorpay_payment_id,
              razorpay_signature: response.razorpay_signature,
            });
            toast.success(verifyRes.message || `Added ${pkg.tokens} tokens to your account!`);
            setIsBuyTokensModalOpen(false);
            if (refreshTokenBalance) {
              refreshTokenBalance();
            }
          } catch (err) {
            toast.error(err.message || 'Payment verification failed. Please contact support.');
          } finally {
            setPurchasingPackageId(null);
          }
        },
        modal: {
          ondismiss: () => {
            setPurchasingPackageId(null);
          },
        },
        theme: { color: '#C9A96E' },
      });

      rzp.open();
    } catch (err) {
      toast.error(err.message || 'Failed to initiate token purchase.');
      setPurchasingPackageId(null);
    }
  };

  // Handle reference file pick (single reference image rule)
  const handleReferencePick = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    if (file.size > 15 * 1024 * 1024) {
      toast.error('Reference image size must be under 15MB.');
      return;
    }

    setReferenceFile(file);
    const url = URL.createObjectURL(file);
    setReferencePreviewUrl(url);
  };

  const removeReferenceImage = () => {
    setReferenceFile(null);
    if (referencePreviewUrl) {
      URL.revokeObjectURL(referencePreviewUrl);
      setReferencePreviewUrl('');
    }
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  // Submit prompt
  const handleGenerate = async (e) => {
    e?.preventDefault();
    if (!promptInput.trim() || isGenerating) return;

    const currentPrompt = promptInput.trim();
    const currentRefFile = referenceFile;

    setPromptInput('');
    removeReferenceImage();

    try {
      await sendMessage(currentPrompt, currentRefFile);
    } catch (err) {
      // Error is captured and displayed in useAIChat
    }
  };

  // Handle "Use It" click
  const handleUseArtwork = (artwork) => {
    if (!artwork?.image_url) return;
    setUsedArtworkId(artwork.id);
    onUseArtwork(artwork.image_url, artwork.width || 1024, artwork.height || 1024);
    toast.success(`Artwork applied to ${placementLabel} placement!`);
    setTimeout(() => {
      setUsedArtworkId(null);
    }, 2500);
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-xs animate-in fade-in duration-200">
      {/* Background dismissal backdrop */}
      <div className="absolute inset-0" onClick={onClose} />

      {/* Main Drawer Panel (full-width on mobile, max-w-4xl on desktop) */}
      <div className="relative w-full md:max-w-4xl bg-background shadow-2xl flex flex-col h-full md:border-l border-border animate-in slide-in-from-right duration-300 z-10 overflow-hidden">
        {/* Top Header */}
        <div className="px-3 sm:px-6 py-3 sm:py-4 border-b border-border flex items-center justify-between gap-2 bg-surface">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            {/* Mobile ChatGPT-style History Sidebar Toggle */}
            <button
              type="button"
              onClick={() => setIsHistoryOpen(true)}
              className="md:hidden p-2 rounded-lg border border-border bg-background text-text-primary hover:border-accent transition-colors cursor-pointer shrink-0"
              aria-label="Open chat history"
              title="Chat History"
            >
              <PanelLeft className="w-4 h-4" />
            </button>

            <div className="hidden sm:flex p-2 rounded-lg bg-primary text-accent border border-accent/30 shrink-0">
              <Sparkles className="w-4 h-4" />
            </div>

            <div className="min-w-0">
              <h2 className="text-xs sm:text-sm font-semibold uppercase tracking-widest text-text-primary flex items-center gap-2 truncate">
                <span className="truncate">AI Design Studio</span>
              </h2>
              <p className="text-[11px] text-text-secondary truncate">
                Target: <span className="font-semibold text-accent-dark">{placementLabel}</span>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            {/* Combined compact balance pill on mobile, split on sm+ */}
            <div
              className="flex items-center gap-1.5 px-2 sm:px-2.5 py-1.5 rounded-lg bg-background border border-border text-[11px] font-medium text-text-primary"
              title="Daily free tokens replenish to 5 daily at midnight IST; Paid tokens never expire"
            >
              <Coins className="w-3.5 h-3.5 text-accent shrink-0" />
              <span className="whitespace-nowrap">{tokenBalance?.daily_free_tokens ?? 5}/5 Free</span>
              <span className="hidden sm:inline text-border">•</span>
              <span className="hidden sm:inline whitespace-nowrap text-success font-semibold">
                {tokenBalance?.purchased_tokens ?? 0} Paid
              </span>
            </div>

            {/* Buy Tokens Button */}
            <button
              type="button"
              onClick={handleOpenBuyTokens}
              className="flex items-center gap-1 px-2.5 sm:px-3 py-1.5 rounded-lg bg-accent hover:bg-accent-dark text-primary text-[11px] font-semibold uppercase tracking-wider transition-all cursor-pointer shrink-0"
            >
              <Plus className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Buy Tokens</span>
              <span className="sm:hidden">Buy</span>
            </button>

            {/* Close Drawer Button */}
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 sm:p-2 rounded-lg text-text-muted hover:text-text-primary hover:bg-secondary transition-colors cursor-pointer shrink-0"
              aria-label="Close AI Studio"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* 2-Column Body Layout: ChatGPT-Style Slide-Over History (< md) + Docked Sidebar (>= md) */}
        <div className="relative flex-1 flex overflow-hidden">
          {/* Mobile Slide-Over Backdrop */}
          {isHistoryOpen && (
            <div
              className="md:hidden absolute inset-0 z-20 bg-black/45 backdrop-blur-[1px] animate-in fade-in duration-150"
              onClick={() => setIsHistoryOpen(false)}
            />
          )}

          {/* Conversations History Drawer (Slide-over on mobile, docked on md+) */}
          <aside
            className={cn(
              'absolute md:static inset-y-0 left-0 z-30 w-72 md:w-64 border-r border-border flex flex-col bg-surface transition-transform duration-300 ease-out shadow-2xl md:shadow-none',
              isHistoryOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
            )}
          >
            <div className="p-3 border-b border-border flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  createNewChat('New Design Chat');
                  setIsHistoryOpen(false);
                }}
                className="flex-1 py-2.5 px-3 rounded-lg bg-primary hover:bg-accent text-background hover:text-primary text-xs font-semibold uppercase tracking-wider flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                <span>New Design Chat</span>
              </button>
              <button
                type="button"
                onClick={() => setIsHistoryOpen(false)}
                className="md:hidden p-2 rounded-lg text-text-secondary hover:text-text-primary hover:bg-secondary cursor-pointer"
                aria-label="Close chat history"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Conversation Threads List */}
            <div className="flex-1 overflow-y-auto p-2 space-y-1">
              {isLoadingChats ? (
                <div className="flex items-center justify-center py-8 text-text-muted">
                  <Loader2 className="w-5 h-5 animate-spin text-accent" />
                </div>
              ) : conversations.length === 0 ? (
                <div className="text-center py-8 px-4 text-xs text-text-muted">
                  No design chats yet. Start a new one!
                </div>
              ) : (
                conversations.map((chat) => {
                  const isActive = activeChatId === chat.id;
                  return (
                    <div
                      key={chat.id}
                      onClick={() => {
                        setActiveChatId(chat.id);
                        setIsHistoryOpen(false);
                      }}
                      className={cn(
                        'group flex items-center justify-between p-2.5 rounded-lg text-xs cursor-pointer transition-all',
                        isActive
                          ? 'bg-secondary border border-accent/50 font-semibold text-text-primary'
                          : 'hover:bg-background text-text-secondary hover:text-text-primary'
                      )}
                    >
                      <div className="flex items-center gap-2 truncate mr-1">
                        <MessageSquare className={cn('w-3.5 h-3.5 flex-shrink-0', isActive ? 'text-accent-dark' : 'text-text-muted group-hover:text-accent')} />
                        <span className="truncate">{chat.title || 'Untitled Chat'}</span>
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (confirm('Delete this design conversation?')) {
                            deleteChat(chat.id);
                          }
                        }}
                        className="opacity-70 md:opacity-0 md:group-hover:opacity-100 p-1 text-text-muted hover:text-error transition-opacity cursor-pointer"
                        title="Delete Chat"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </aside>

          {/* Column 2: Active Chat Stream & Generation Results */}
          <div className="flex-1 min-w-0 flex flex-col bg-background">
            {/* Scrollable Messages Stream */}
            <div ref={chatScrollRef} className="flex-1 overflow-y-auto px-3 py-4 sm:p-6 space-y-5">
              {/* Error Alert */}
              {error && (
                <div className="p-3.5 rounded-lg bg-error-light border border-error/30 text-error text-xs flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 flex-shrink-0" />
                  <span>{error}</span>
                </div>
              )}

              {/* Empty Starter State */}
              {(!activeConversation?.messages || activeConversation.messages.length === 0) && (
                <div className="text-center py-6 sm:py-10 max-w-md mx-auto px-2">
                  <div className="w-11 h-11 rounded-xl bg-secondary border border-accent/30 text-accent-dark flex items-center justify-center mx-auto mb-3.5">
                    <Sparkles className="w-5 h-5" />
                  </div>
                  <h3 className="text-sm font-semibold uppercase tracking-widest text-text-primary mb-1.5">
                    Describe Your Artwork
                  </h3>
                  <p className="text-xs text-text-secondary mb-5 leading-relaxed font-light">
                    Describe what you envision, refine across turns, and apply print-ready graphics straight onto your garment.
                  </p>

                  {/* Suggestion Chips */}
                  <div className="space-y-2 text-left">
                    <span className="text-[10px] uppercase font-semibold tracking-widest text-text-muted block mb-1 text-center">
                      Try prompt suggestions
                    </span>
                    {[
                      'Cyberpunk wolf howling at neon moon with clean geometric lines',
                      'Minimalist line art mountain sunset badge with clean borders',
                      '90s vintage anime hero illustration with bold contour outlines',
                    ].map((suggestion, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => setPromptInput(suggestion)}
                        className="w-full text-left p-2.5 sm:p-3 rounded-lg border border-border bg-surface hover:border-accent text-xs text-text-primary transition-colors cursor-pointer"
                      >
                        &ldquo;{suggestion}&rdquo;
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Messages Stream */}
              {activeConversation?.messages?.map((msg) => (
                <div
                  key={msg.id}
                  className={cn(
                    'flex flex-col',
                    msg.role === 'user' ? 'items-end' : 'items-start'
                  )}
                >
                  <div
                    className={cn(
                      'max-w-[92%] sm:max-w-[82%] rounded-xl p-3.5 sm:p-4 text-xs sm:text-[13px] leading-relaxed',
                      msg.role === 'user'
                        ? 'bg-primary text-background rounded-tr-xs'
                        : 'bg-surface border border-border text-text-primary rounded-tl-xs'
                    )}
                  >
                    {/* User Reference Image */}
                    {msg.reference_image_url && (
                      <div className="mb-3 rounded-lg overflow-hidden border border-white/20 bg-black/15 p-1">
                        <span className="text-[10px] font-medium text-neutral-300 block px-1 mb-1">
                          Attached Reference:
                        </span>
                        <img
                          src={msg.reference_image_url}
                          alt="Reference preview"
                          className="w-28 h-28 sm:w-32 sm:h-32 object-cover rounded"
                        />
                      </div>
                    )}

                    <p className="whitespace-pre-wrap break-words">{msg.content}</p>

                    {/* Assistant Generated Image & 'Use It' Action Card */}
                    {msg.generated_image_url && (
                      <div className="mt-3.5 pt-3 border-t border-border">
                        <div className="relative group rounded-lg overflow-hidden bg-neutral-950 border border-border shadow-xs">
                          <img
                            src={msg.generated_image_url}
                            alt="Generated Design"
                            crossOrigin="anonymous"
                            className="w-full max-h-64 sm:max-h-72 object-contain bg-[radial-gradient(#333_1px,transparent_1px)] [background-size:16px_16px]"
                          />

                          {/* Quick Lightbox Zoom */}
                          <button
                            type="button"
                            onClick={() => setSelectedImagePreview(msg.generated_image_url)}
                            className="absolute top-2 right-2 p-1.5 rounded bg-black/65 text-white opacity-90 md:opacity-0 md:group-hover:opacity-100 transition-opacity hover:bg-black/85 cursor-pointer"
                            title="Expand view"
                          >
                            <Maximize2 className="w-3.5 h-3.5" />
                          </button>
                        </div>

                        {/* Action Bar with 'Use It' Button */}
                        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[11px] text-text-secondary">
                            Print-Ready • Upscaled to 300 DPI on export
                          </span>

                          <button
                            type="button"
                            onClick={() =>
                              handleUseArtwork({
                                id: msg.id,
                                image_url: msg.generated_image_url,
                                width: 1024,
                                height: 1024,
                              })
                            }
                            className={cn(
                              'py-2 px-3.5 rounded-lg font-semibold text-xs uppercase tracking-wider flex items-center gap-1.5 transition-all cursor-pointer ml-auto',
                              usedArtworkId === msg.id
                                ? 'bg-success text-white'
                                : 'bg-primary hover:bg-accent text-background hover:text-primary'
                            )}
                          >
                            {usedArtworkId === msg.id ? (
                              <>
                                <Check className="w-3.5 h-3.5" />
                                <span>Applied to {placementLabel}!</span>
                              </>
                            ) : (
                              <>
                                <Shirt className="w-3.5 h-3.5" />
                                <span>Use on {placementLabel}</span>
                              </>
                            )}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {/* Two-stage AI Loader */}
              {isGenerating && (
                loadingStage === 'generating_image' ? (
                  <div className="flex items-start gap-2.5">
                    <div className="p-2 rounded-lg bg-secondary border border-accent/40 text-accent-dark shrink-0">
                      <Sparkles className="w-4 h-4 animate-spin" />
                    </div>
                    <div className="bg-secondary/70 border border-accent/40 rounded-xl rounded-tl-xs p-3.5 text-xs text-text-primary space-y-1">
                      <div className="flex items-center gap-2 font-semibold text-text-primary">
                        <Loader2 className="w-3.5 h-3.5 animate-spin text-accent-dark" />
                        <span>Generating your design...</span>
                      </div>
                      <p className="text-[11px] text-text-secondary">
                        Synthesizing print-ready artwork with our image model.
                      </p>
                    </div>
                  </div>
                ) : (
                  <div className="flex items-start">
                    <div className="inline-flex items-center gap-2 bg-surface border border-border rounded-xl rounded-tl-xs px-3.5 py-2.5 text-xs text-text-secondary">
                      <span className="flex items-center gap-1">
                        <span className="w-1.5 h-1.5 rounded-full bg-accent animate-bounce [animation-delay:-0.3s]" />
                        <span className="w-1.5 h-1.5 rounded-full bg-accent animate-bounce [animation-delay:-0.15s]" />
                        <span className="w-1.5 h-1.5 rounded-full bg-accent animate-bounce" />
                      </span>
                      <span className="font-medium">Thinking...</span>
                    </div>
                  </div>
                )
              )}
            </div>

            {/* Bottom Generation Input Area */}
            <div className="px-3 py-3 sm:p-4 border-t border-border bg-surface">
              {/* Single Reference Image Chip */}
              {referencePreviewUrl && (
                <div className="mb-2 flex items-center gap-2 p-1.5 pr-2.5 rounded-lg bg-background border border-border w-fit">
                  <img
                    src={referencePreviewUrl}
                    alt="Ref preview"
                    className="w-7 h-7 rounded object-cover"
                  />
                  <span className="text-[11px] font-medium text-text-primary">
                    Reference Attached
                  </span>
                  <button
                    type="button"
                    onClick={removeReferenceImage}
                    className="p-1 text-text-muted hover:text-error transition-colors cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              )}

              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="hidden"
                onChange={handleReferencePick}
              />

              <form onSubmit={handleGenerate} className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  title="Attach 1 Reference Image"
                  className={cn(
                    'p-2.5 sm:p-3 rounded-lg border transition-colors cursor-pointer flex-shrink-0',
                    referenceFile
                      ? 'border-accent bg-secondary text-accent-dark'
                      : 'border-border bg-background text-text-secondary hover:text-text-primary hover:border-accent/50'
                  )}
                >
                  <ImageIcon className="w-4 h-4" />
                </button>

                <input
                  type="text"
                  value={promptInput}
                  onChange={(e) => setPromptInput(e.target.value)}
                  placeholder="Describe your design..."
                  className="min-w-0 flex-1 py-2.5 sm:py-3 px-3 sm:px-4 rounded-lg border border-border bg-background text-sm sm:text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent transition-all"
                  disabled={isGenerating}
                />

                <button
                  type="submit"
                  disabled={!promptInput.trim() || isGenerating}
                  className="py-2.5 sm:py-3 px-3.5 sm:px-5 rounded-lg bg-primary hover:bg-accent text-background hover:text-primary disabled:opacity-50 font-semibold text-xs uppercase tracking-wider flex items-center gap-1.5 transition-all cursor-pointer flex-shrink-0"
                >
                  {isGenerating ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Send className="w-3.5 h-3.5" />
                  )}
                  <span className="hidden sm:inline">Send</span>
                </button>
              </form>

              <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[10px] text-text-muted px-0.5">
                <span>1 Image Gen = 1 Token • Chat questions are free</span>
                <span className="hidden sm:inline">5 free daily tokens reset at 00:00 IST</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Lightbox Zoom Modal */}
      {selectedImagePreview && (
        <div
          className="fixed inset-0 z-60 bg-black/80 flex items-center justify-center p-4"
          onClick={() => setSelectedImagePreview(null)}
        >
          <div className="relative max-w-2xl max-h-[90vh]">
            <img
              src={selectedImagePreview}
              alt="Zoomed Design"
              crossOrigin="anonymous"
              className="w-full h-full object-contain rounded-lg shadow-2xl"
            />
            <button
              type="button"
              onClick={() => setSelectedImagePreview(null)}
              className="absolute -top-3 -right-3 p-2 rounded-full bg-background text-primary shadow-lg cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* Buy Tokens Modal */}
      {isBuyTokensModalOpen && (
        <div className="fixed inset-0 z-60 bg-black/70 backdrop-blur-xs flex items-center justify-center p-3 sm:p-4 animate-in fade-in duration-200">
          <div className="bg-background border border-border rounded-xl max-w-lg w-full p-5 sm:p-6 shadow-2xl relative animate-in zoom-in-95 duration-200">
            <div className="flex items-center justify-between pb-4 border-b border-border">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-lg bg-secondary border border-accent/30 text-accent-dark">
                  <Coins className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold uppercase tracking-widest text-text-primary">
                    Buy Design Tokens
                  </h3>
                  <p className="text-xs text-text-secondary">
                    Purchased tokens never expire &amp; roll over forever
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setIsBuyTokensModalOpen(false)}
                className="p-1.5 rounded text-text-muted hover:text-text-primary cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="my-4 p-3 rounded-lg bg-surface border border-border flex items-center justify-between text-xs">
              <span className="text-text-secondary">Your Current Balance:</span>
              <div className="flex items-center gap-2 font-semibold">
                <span className="text-accent-dark">
                  {tokenBalance?.daily_free_tokens ?? 5} / 5 Free
                </span>
                <span className="text-border">•</span>
                <span className="text-success">
                  {tokenBalance?.purchased_tokens ?? 0} Paid
                </span>
              </div>
            </div>

            {isLoadingPackages ? (
              <div className="py-12 flex flex-col items-center justify-center gap-2 text-text-muted">
                <Loader2 className="w-6 h-6 animate-spin text-accent" />
                <span className="text-xs">Loading available packages...</span>
              </div>
            ) : (
              <div className="space-y-3 my-4">
                {tokenPackages.map((pkg) => {
                  const isProcessing = purchasingPackageId === pkg.id;
                  const perTokenPrice = Math.round(Number(pkg.price) / pkg.tokens);
                  return (
                    <div
                      key={pkg.id}
                      className={cn(
                        'relative p-4 rounded-lg border transition-all flex items-center justify-between gap-3',
                        pkg.badge_text
                          ? 'border-accent bg-secondary/50'
                          : 'border-border bg-background'
                      )}
                    >
                      {pkg.badge_text && (
                        <span className="absolute -top-2.5 right-4 px-2 py-0.5 rounded bg-accent text-primary text-[10px] font-semibold uppercase tracking-wider">
                          {pkg.badge_text}
                        </span>
                      )}
                      <div>
                        <h4 className="text-sm font-semibold text-text-primary">{pkg.name}</h4>
                        <p className="text-xs text-text-secondary mt-0.5">
                          {pkg.tokens} AI {pkg.tokens === 1 ? 'Token' : 'Tokens'} • ₹{perTokenPrice}/token
                        </p>
                      </div>

                      <div className="flex items-center gap-3">
                        <div className="text-base font-semibold text-text-primary">
                          ₹{Number(pkg.price).toFixed(0)}
                        </div>

                        <button
                          type="button"
                          disabled={purchasingPackageId !== null}
                          onClick={() => handleBuyPackage(pkg)}
                          className="px-4 py-2 rounded-lg bg-primary hover:bg-accent text-background hover:text-primary disabled:opacity-50 font-semibold text-xs uppercase tracking-wider transition-colors cursor-pointer flex items-center gap-1.5"
                        >
                          {isProcessing ? (
                            <>
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              <span>Opening...</span>
                            </>
                          ) : (
                            <>
                              <CreditCard className="w-3.5 h-3.5" />
                              <span>Buy</span>
                            </>
                          )}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="pt-3 border-t border-border-light flex items-center justify-between text-[11px] text-text-muted">
              <div className="flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-success" />
                <span>Secured by Razorpay • UPI, Cards &amp; NetBanking</span>
              </div>
              <span>Instant</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
