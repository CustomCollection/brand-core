'use client';

import { createContext, useContext, useState, useCallback, useEffect } from 'react';
import { apiGet, apiPost, apiPut, clearAuthTokens, setAuthTokens } from '@/lib/api';
import { ENDPOINTS } from '@/lib/endpoints';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [isLoading, setIsLoading] = useState(true);

  // Fetch current user profile on mount
  const refreshUser = useCallback(async ({ throwOnError = false } = {}) => {
    try {
      const data = await apiGet(ENDPOINTS.AUTH.PROFILE);
      // Profile response: { user: {...}, phone: '...', avatar_url: '...' }
      if (data) {
        const baseUser = data.user || data;
        setUser({
          ...baseUser,
          phone: data.phone || baseUser.phone || '',
          avatar_url: data.avatar_url || baseUser.avatar_url || '',
        });
      } else {
        setUser(null);
      }
    } catch (err) {
      setUser(null);
      if (throwOnError) throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshUser();
  }, [refreshUser]);

  const login = useCallback(async (email, password) => {
    const data = await apiPost(ENDPOINTS.AUTH.LOGIN, { email, password });
    // Store Bearer tokens as fallback when cross-domain 3rd-party cookies are blocked
    if (data?.tokens) {
      setAuthTokens(data.tokens);
    }
    await refreshUser({ throwOnError: true });
    return data;
  }, [refreshUser]);

  const register = useCallback(async ({ email, first_name, last_name, password }) => {
    // Always send password_confirm as backend requires it for validation
    const data = await apiPost(ENDPOINTS.AUTH.REGISTER, {
      email,
      first_name,
      last_name,
      password,
      password_confirm: password,
    });
    return data;
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiPost(ENDPOINTS.AUTH.LOGOUT, {});
    } catch {
      // Ignore errors — clear state regardless
    } finally {
      clearAuthTokens();
      setUser(null);
    }
  }, []);

  const updateProfile = useCallback(async (updates) => {
    // Backend uses PUT for profile updates
    const data = await apiPut(ENDPOINTS.AUTH.PROFILE, updates);
    // Response: { message: '...', user: {...}, phone: '...', avatar_url: '...' }
    if (data) {
      const baseUser = data.user || data;
      setUser({
        ...baseUser,
        phone: data.phone || baseUser.phone || updates.phone || '',
        avatar_url: data.avatar_url || baseUser.avatar_url || '',
      });
    }
    return data;
  }, []);

  const changePassword = useCallback(async (old_password, new_password) => {
    return apiPost(ENDPOINTS.AUTH.CHANGE_PASSWORD, {
      old_password,
      new_password,
      new_password_confirm: new_password,
    });
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoading,
        isAuthenticated: !!user,
        login,
        register,
        logout,
        updateProfile,
        changePassword,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
