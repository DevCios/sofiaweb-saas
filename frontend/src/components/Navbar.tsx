"use client";

import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LogOut, ShieldCheck, User as UserIcon } from "lucide-react";

import { useBranding } from "@/components/BrandingProvider";
import { clearSession, getStoredUser } from "@/lib/api";
import type { UserOut } from "@/types/api";

export function Navbar() {
  const { branding } = useBranding();
  const router = useRouter();
  const [user, setUser] = useState<UserOut | null>(null);

  useEffect(() => {
    setUser(getStoredUser());
  }, []);

  const handleLogout = () => {
    clearSession();
    setUser(null);
    router.push("/");
  };

  const isAdmin =
    user && (user.role === "SUPER_ADMIN" || user.role === "ADMIN" || user.role === "SUPPORT");

  return (
    <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6 lg:px-8">
        <Link href="/" className="shrink-0" aria-label="GON.PE, inicio">
          <Image
            src={branding.logo_url}
            alt={`${branding.brand_name} — ${branding.tagline}`}
            width={2180}
            height={730}
            priority
            unoptimized
            className="h-12 w-auto object-contain"
          />
        </Link>

        <nav className="hidden items-center gap-6 text-sm font-medium text-slate-600 md:flex">
          <Link href="/#planes" className="hover:text-indigo-600 transition">
            Planes
          </Link>
          <Link href="/#subdominio" className="hover:text-indigo-600 transition">
            Subdominio .gon.pe
          </Link>
          <Link href="/dominios" className="hover:text-indigo-600 transition">
            Dominios
          </Link>
          <Link href="/#como-funciona" className="hover:text-indigo-600 transition">
            Cómo funciona
          </Link>
        </nav>

        <div className="flex items-center gap-3">
          {user ? (
            <>
              {isAdmin && (
                <Link
                  href="/admin"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-sm font-medium text-indigo-700 hover:bg-indigo-100 transition"
                >
                  <ShieldCheck className="h-4 w-4" />
                  Admin
                </Link>
              )}
              <Link
                href="/dashboard"
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-sm font-medium text-white hover:bg-slate-800 transition"
              >
                <UserIcon className="h-4 w-4" />
                Mi Panel
              </Link>
              <button
                onClick={handleLogout}
                title="Cerrar sesión"
                className="rounded-lg border border-slate-200 p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-700 transition"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </>
          ) : (
            <>
              <Link
                href="/login"
                className="rounded-lg px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 transition"
              >
                Ingresar
              </Link>
              <Link
                href="/register"
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 transition"
              >
                Crear cuenta
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
