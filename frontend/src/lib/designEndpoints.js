/**
 * Design Engine API endpoint constants.
 * Separated from main endpoints.js to keep the design engine feature modular.
 * All paths are relative to NEXT_PUBLIC_API_URL (default: /api/v1).
 */
export const DESIGN_ENDPOINTS = {
  // Live Pricing Engine
  PRICING: {
    CALCULATE: '/pricing/calculate/',
  },

  // Catalog & Garment Blanks (Phase 2)
  CATALOG: {
    CATEGORIES: '/catalog/categories/',
    CATEGORY_DETAIL: (slug) => `/catalog/categories/${slug}/`,
    CATEGORY_VARIANTS: (slug) => `/catalog/categories/${slug}/variants/`,
    CATEGORY_PLACEMENTS: (slug) => `/catalog/categories/${slug}/placements/`,
    PRINTING_METHODS: '/catalog/printing-methods/',
    PLACEMENTS: '/catalog/placements/',
    CALIBRATE_PLACEMENT: '/catalog/calibrate-placement/',
  },

  // Fabric.js Design Editor (Phase 3)
  DESIGNER: {
    SESSIONS: '/designer/sessions/',
    SESSION_DETAIL: (id) => `/designer/sessions/${id}/`,
    SESSION_SAVE: (id) => `/designer/sessions/${id}/save/`,
    SESSION_EXPORT_PLACEMENT: (id) => `/designer/sessions/${id}/export-placement/`,
    SESSION_PLACEMENTS: (id) => `/designer/sessions/${id}/placements/`,
    PLACEMENT_DETAIL: (sessionId, placement) =>
      `/designer/sessions/${sessionId}/placements/${placement}/`,
    UPLOAD_ASSET: '/designer/assets/upload/',
    PRESIGNED_URL: '/designer/assets/presigned-url/',
    VERSIONS: (sessionId) => `/designer/sessions/${sessionId}/versions/`,
    VERSION_DETAIL: (sessionId, versionId) =>
      `/designer/sessions/${sessionId}/versions/${versionId}/`,
  },

  // AI Design Studio (Phase 4)
  AI_STUDIO: {
    CHATS: '/ai-studio/chats/',
    CHAT_DETAIL: (id) => `/ai-studio/chats/${id}/`,
    SEND_MESSAGE: (chatId) => `/ai-studio/chats/${chatId}/send/`,
    SEND_MESSAGE_STREAM: (chatId) => `/ai-studio/chats/${chatId}/send-stream/`,
    ARTWORK_DELETE: (id) => `/ai-studio/artworks/${id}/`,
    TOKEN_BALANCE: '/ai-studio/tokens/balance/',
    TOKEN_PACKAGES: '/ai-studio/tokens/packages/',
    CREATE_TOKEN_ORDER: '/ai-studio/tokens/create-order/',
    VERIFY_TOKEN_PAYMENT: '/ai-studio/tokens/verify-payment/',
  },

  // Fulfillment & Tracking (Phase 1 Sandbox + Phase 2 Tracking)
  FULFILLMENT: {
    SUBMIT_ORDER: '/fulfillment/submit/',
    SUBMIT_DESIGN_ORDER: '/fulfillment/submit-design-order/',
    CREATE_PREPAID_PAYMENT: '/fulfillment/create-prepaid-payment/',
    VERIFY_PREPAID_PAYMENT: '/fulfillment/verify-prepaid-payment/',
    ORDER_STATUS: (orderId) => `/fulfillment/orders/${orderId}/status/`,
  },
};
