import { ENDPOINTS } from '@/lib/endpoints';

// Compute the base URL — on the server inside Docker, 'localhost' must be
// replaced with the Docker service name 'backend' for container networking.
export function getBaseUrl() {
  const isServer = typeof window === 'undefined';
  const url = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1';
  if (isServer && url.includes('localhost')) {
    return url.replace('localhost', 'backend');
  }
  return url;
}

// ─── Token Storage Helpers (Fallback when cross-origin 3rd-party cookies are blocked) ───
const ACCESS_TOKEN_KEY = 'cc_access_token';
const REFRESH_TOKEN_KEY = 'cc_refresh_token';

function safeStorage() {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function getAccessToken() {
  return safeStorage()?.getItem(ACCESS_TOKEN_KEY) || '';
}

export function getRefreshToken() {
  return safeStorage()?.getItem(REFRESH_TOKEN_KEY) || '';
}

export function setAuthTokens(tokens) {
  const storage = safeStorage();
  if (!storage || !tokens) return;
  if (tokens.access) storage.setItem(ACCESS_TOKEN_KEY, tokens.access);
  if (tokens.refresh) storage.setItem(REFRESH_TOKEN_KEY, tokens.refresh);
}

export function clearAuthTokens() {
  const storage = safeStorage();
  if (!storage) return;
  storage.removeItem(ACCESS_TOKEN_KEY);
  storage.removeItem(REFRESH_TOKEN_KEY);
}

export function getAuthHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// ─── Refresh token queue to batch concurrent 401s ───
let isRefreshing = false;
let refreshQueue = [];

function processRefreshQueue(error) {
  refreshQueue.forEach(({ resolve, reject }) => {
    if (error) reject(error);
    else resolve();
  });
  refreshQueue = [];
}

async function refreshAccessToken() {
  const refreshUrl = `${getBaseUrl()}${ENDPOINTS.AUTH.REFRESH_TOKEN}`;
  const refresh = getRefreshToken();

  const response = await fetch(refreshUrl, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: refresh ? JSON.stringify({ refresh }) : undefined,
  });

  if (!response.ok) {
    clearAuthTokens();
    throw new Error('Token refresh failed');
  }
  const payload = await response.json().catch(() => null);
  const tokens = payload?.data?.tokens || payload?.tokens;
  if (tokens) {
    setAuthTokens(tokens);
  }
  return payload;
}

// ─── Custom error class ───
export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

// ─── Core request function ───
async function request(endpoint, options = {}) {
  const {
    method = 'GET',
    body,
    headers: customHeaders = {},
    cache,
    next: nextOptions,
    signal,
    isRetry = false,
  } = options;

  const skipAuthHeader =
    endpoint === ENDPOINTS.AUTH.LOGIN ||
    endpoint === ENDPOINTS.AUTH.REGISTER ||
    endpoint === ENDPOINTS.AUTH.REFRESH_TOKEN;

  const headers = {
    'Content-Type': 'application/json',
    ...(skipAuthHeader ? {} : getAuthHeaders()),
    ...customHeaders,
  };

  if (body instanceof FormData) {
    delete headers['Content-Type'];
  }

  const config = {
    method,
    headers,
    credentials: 'include',
  };

  if (body) {
    config.body = body instanceof FormData ? body : JSON.stringify(body);
  }

  if (cache) config.cache = cache;
  if (nextOptions) config.next = nextOptions;
  if (signal) config.signal = signal;

  const url = endpoint.startsWith('http')
    ? endpoint
    : `${getBaseUrl()}${endpoint}`;

  let response;
  try {
    response = await fetch(url, config);
  } catch (_networkError) {
    if (_networkError?.name === 'AbortError') {
      throw _networkError;
    }
    throw new ApiError(
      'Network error — please check your connection.',
      0,
      null
    );
  }

  // ─── Handle 401 with token refresh ───
  const isServer = typeof window === 'undefined';
  if (response.status === 401 && !isRetry && !isServer) {
    if (!isRefreshing) {
      isRefreshing = true;
      try {
        await refreshAccessToken();
        isRefreshing = false;
        processRefreshQueue(null);
        return request(endpoint, { ...options, isRetry: true });
      } catch (refreshError) {
        isRefreshing = false;
        processRefreshQueue(refreshError);
        throw new ApiError('Session expired. Please log in again.', 401, null);
      }
    }

    return new Promise((resolve, reject) => {
      refreshQueue.push({
        resolve: () => resolve(request(endpoint, { ...options, isRetry: true })),
        reject,
      });
    });
  }

  if (response.status === 204) {
    return null;
  }

  let data;
  const contentType = response.headers.get('content-type');
  if (contentType && contentType.includes('application/json')) {
    data = await response.json();
  } else {
    data = await response.text();
  }

  if (!response.ok) {
    // Extract error from backend envelope format
    let message = `Request failed with status ${response.status}`;
    let errors = null;

    if (typeof data === 'object' && data !== null) {
      if (data.errors && typeof data.errors === 'object') {
        errors = data.errors;
      }

      const isGeneric =
        !data.message ||
        data.message === 'Validation error.' ||
        data.message === 'An error occurred.' ||
        data.message === 'Bad request.';

      if (isGeneric && errors) {
        const firstKey = Object.keys(errors)[0];
        if (firstKey) {
          const val = errors[firstKey];
          const firstMsg = Array.isArray(val) ? val[0] : typeof val === 'string' ? val : null;
          if (firstMsg) {
            message = firstMsg;
          }
        }
      }

      if (message === `Request failed with status ${response.status}`) {
        if (data.message) message = data.message;
        else if (data.detail) message = data.detail;
        else message = JSON.stringify(data);
      }
    }

    throw new ApiError(message, response.status, { message, errors, raw: data });
  }

  // ─── Unwrap backend success envelope ───
  // Backend wraps ALL success responses: { status: 'success', data: <payload>, message: null }
  if (
    data &&
    typeof data === 'object' &&
    data.status === 'success' &&
    data.data !== undefined
  ) {
    return data.data;
  }

  return data;
}

// ─── Streaming / Raw Fetch Helper with Bearer Fallback & 401 Refresh ───
export async function authenticatedFetch(endpoint, options = {}, isRetry = false) {
  const url = endpoint.startsWith('http') ? endpoint : `${getBaseUrl()}${endpoint}`;
  const headers = {
    ...getAuthHeaders(),
    ...(options.headers || {}),
  };

  const response = await fetch(url, {
    ...options,
    headers,
    credentials: 'include',
  });

  const isServer = typeof window === 'undefined';
  if (response.status === 401 && !isRetry && !isServer) {
    try {
      await refreshAccessToken();
      return authenticatedFetch(endpoint, options, true);
    } catch {
      return response;
    }
  }
  return response;
}

// ─── Public API helpers ───
export function apiGet(endpoint, options = {}) {
  return request(endpoint, { ...options, method: 'GET' });
}

export function apiPost(endpoint, body, options = {}) {
  return request(endpoint, { ...options, method: 'POST', body });
}

export function apiPut(endpoint, body, options = {}) {
  return request(endpoint, { ...options, method: 'PUT', body });
}

export function apiPatch(endpoint, body, options = {}) {
  return request(endpoint, { ...options, method: 'PATCH', body });
}

export function apiDelete(endpoint, options = {}) {
  return request(endpoint, { ...options, method: 'DELETE' });
}
