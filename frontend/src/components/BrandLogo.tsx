"use client";

import { useEffect, useState } from "react";

import { useBranding } from "@/components/BrandingProvider";

interface BrandLogoProps {
  className?: string;
}

export function BrandLogo({ className = "h-12 w-auto object-contain" }: BrandLogoProps) {
  const { branding } = useBranding();
  const [src, setSrc] = useState(branding.logo_url || "/gonpe-logo.png");

  useEffect(() => {
    setSrc(branding.logo_url || "/gonpe-logo.png");
  }, [branding.logo_url]);

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={`${branding.brand_name} — ${branding.tagline}`}
      onError={() => {
        if (src !== "/gonpe-logo.png") {
          setSrc("/gonpe-logo.png");
        }
      }}
      className={className}
    />
  );
}
