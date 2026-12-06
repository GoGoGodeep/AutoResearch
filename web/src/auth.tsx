import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, post, setCsrf } from "./api";
import type { AuthState, User } from "./types";

interface AuthContextValue {
  loading: boolean;
  auth: AuthState | null;
  user: User | null;
  csrf: string;
  refresh: () => Promise<void>;
  login: (username: string, password: string) => Promise<void>;
  setup: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [auth, setAuth] = useState<AuthState | null>(null);

  const refresh = useCallback(async () => {
    try {
      const me = await api<AuthState>("/api/auth/me");
      if (me.csrf) setCsrf(me.csrf);
      setAuth(me);
    } catch {
      setAuth({ authenticated: false, needs_setup: false });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const onUnauthorized = () => {
      setCsrf("");
      setAuth((prev) => (prev?.authenticated ? { ...prev, authenticated: false } : prev));
    };
    window.addEventListener("arl:unauthorized", onUnauthorized);
    return () => window.removeEventListener("arl:unauthorized", onUnauthorized);
  }, [refresh]);

  const login = useCallback(async (username: string, password: string) => {
    const res = await post<{ csrf: string; user: User }>("/api/auth/login", { username, password });
    setCsrf(res.csrf);
    setAuth({ authenticated: true, user: res.user, csrf: res.csrf });
  }, []);

  const setup = useCallback(async (username: string, password: string) => {
    const res = await post<{ csrf: string; user: User }>("/api/setup", { username, password });
    setCsrf(res.csrf);
    setAuth({ authenticated: true, user: res.user, csrf: res.csrf, needs_setup: false });
  }, []);

  const logout = useCallback(async () => {
    try {
      await post("/api/auth/logout");
    } finally {
      setCsrf("");
      setAuth({ authenticated: false, needs_setup: false });
    }
  }, []);

  const value = useMemo(
    () => ({ loading, auth, user: auth?.user || null, csrf: auth?.csrf || "", refresh, login, setup, logout }),
    [loading, auth, refresh, login, setup, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside provider");
  return ctx;
}