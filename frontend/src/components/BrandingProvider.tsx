"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { CSSProperties, ReactNode } from "react";

import { api } from "@/lib/api";
import type { PlatformBranding } from "@/types/api";

const DEFAULT_BRANDING: PlatformBranding = {
  brand_name: "GON.PE",
  tagline: "Dominio y hosting",
  primary_color: "#4f39f6",
  accent_color: "#111827",
  support_email: null,
  support_url: null,
  footer_text: "Plataforma SaaS de dominios, hosting web y correo empresarial.",
  logo_url: "/gonpe-logo.png",
  updated_at: "",
};

interface BrandingContextValue {
  branding: PlatformBranding;
  refreshBranding: () => Promise<void>;
}

const BrandingContext = createContext<BrandingContextValue>({
  branding: DEFAULT_BRANDING,
  refreshBranding: async () => undefined,
});

function blend(color: string, other: string, amount: number): string {
  return `color-mix(in srgb, ${color} ${amount}%, ${other})`;
}

export function BrandingProvider({ children }: { children: ReactNode }) {
  const [branding, setBranding] = useState(DEFAULT_BRANDING);

  const refreshBranding = useCallback(async () => {
    try {
      setBranding(await api.getPublicBranding());
    } catch {
      // Keep the bundled default brand available if the API is temporarily unreachable.
    }
  }, []);

  useEffect(() => {
    void refreshBranding();
  }, [refreshBranding]);

  useEffect(() => {
    document.title = `${branding.brand_name} — ${branding.tagline}`;
  }, [branding.brand_name, branding.tagline]);

  const style = useMemo(
    () =>
      ({
        "--brand-primary": branding.primary_color,
        "--brand-accent": branding.accent_color,
        "--color-slate-900": branding.accent_color,
        "--color-indigo-50": blend(branding.primary_color, "#ffffff", 5),
        "--color-indigo-100": blend(branding.primary_color, "#ffffff", 12),
        "--color-indigo-200": blend(branding.primary_color, "#ffffff", 25),
        "--color-indigo-300": blend(branding.primary_color, "#ffffff", 45),
        "--color-indigo-400": blend(branding.primary_color, "#ffffff", 70),
        "--color-indigo-500": branding.primary_color,
        "--color-indigo-600": branding.primary_color,
        "--color-indigo-700": blend(branding.primary_color, "#000000", 84),
        "--color-indigo-800": blend(branding.primary_color, "#000000", 68),
        "--color-indigo-900": blend(branding.primary_color, "#000000", 52),
        "--color-slate-800": blend(branding.accent_color, "#000000", 92),
      }) as CSSProperties,
    [branding.primary_color, branding.accent_color]
  );

  return (
    <BrandingContext.Provider value={{ branding, refreshBranding }}>
      <div style={style}>{children}</div>
    </BrandingContext.Provider>
  );
}

export function useBranding(): BrandingContextValue {
  return useContext(BrandingContext);
}
