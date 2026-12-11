"use client";

import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { UserPlus } from "lucide-react";

import { useBranding } from "@/components/BrandingProvider";
import { api, getCheckoutDraft, getDomainDraft, saveSession } from "@/lib/api";

type TurnstileOptions = {
  sitekey: string;
  action: string;
  callback: (token: string) => void;
  "expired-callback": () => void;
  "error-callback": () => void;
};

declare global {
  interface Window {
    turnstile?: {
      render: (container: HTMLElement, options: TurnstileOptions) => string;
      reset: (widgetId?: string) => void;
      remove: (widgetId: string) => void;
    };
  }
}

export default function RegisterPage() {
  const { branding } = useBranding();
  const router = useRouter();
  const turnstileSiteKey = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY || "";
  const turnstileContainer = useRef<HTMLDivElement>(null);
  const turnstileWidgetId = useRef<string | null>(null);
  const [fullName, setFullName] = useState("");
  const [businessName, setBusinessName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [turnstileToken, setTurnstileToken] = useState("");
  const [turnstileMessage, setTurnstileMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!turnstileSiteKey || !turnstileContainer.current) return;

    const scriptSelector = "script[data-gonpe-turnstile]";
    let script = document.querySelector<HTMLScriptElement>(scriptSelector);
    const shouldAppendScript = !script;
    if (!script) {
      script = document.createElement("script");
      script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      script.async = true;
      script.defer = true;
      script.dataset.gonpeTurnstile = "true";
    }

    const renderWidget = () => {
      if (!window.turnstile || !turnstileContainer.current || turnstileWidgetId.current) return;
      turnstileWidgetId.current = window.turnstile.render(turnstileContainer.current, {
        sitekey: turnstileSiteKey,
        action: "register",
        callback: (token) => {
          setTurnstileToken(token);
          setTurnstileMessage(null);
        },
        "expired-callback": () => {
          setTurnstileToken("");
          setTurnstileMessage("La verificación expiró. Completa el desafío nuevamente.");
        },
        "error-callback": () => {
          setTurnstileToken("");
          setTurnstileMessage("No se pudo cargar la verificación. Revisa tu conexión e inténtalo otra vez.");
        },
      });
    };
    const handleScriptError = () => {
      setTurnstileMessage("No se pudo conectar con la verificación anti-bots. Inténtalo más tarde.");
    };

    script.addEventListener("load", renderWidget);
    script.addEventListener("error", handleScriptError);
    if (window.turnstile) renderWidget();
    else if (shouldAppendScript) document.head.appendChild(script);

    return () => {
      script?.removeEventListener("load", renderWidget);
      script?.removeEventListener("error", handleScriptError);
      if (turnstileWidgetId.current && window.turnstile) {
        window.turnstile.remove(turnstileWidgetId.current);
        turnstileWidgetId.current = null;
      }
    };
  }, [turnstileSiteKey]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!turnstileSiteKey) {
      setError("La verificación anti-bots no está configurada. Contacta al administrador.");
      return;
    }
    if (!turnstileToken) {
      setError("Completa la verificación anti-bots para crear tu cuenta.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await api.register({
        full_name: fullName,
        business_name: businessName || undefined,
        phone: phone || undefined,
        email,
        password,
        turnstile_token: turnstileToken,
      });
      saveSession(data);
      if (getCheckoutDraft()) {
        router.push("/checkout");
      } else if (getDomainDraft()) {
        router.push(`/dominios?d=${encodeURIComponent(getDomainDraft() || "")}`);
      } else {
        router.push("/dashboard");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo crear la cuenta.");
      setTurnstileToken("");
      if (turnstileWidgetId.current) window.turnstile?.reset(turnstileWidgetId.current);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col justify-center bg-slate-50 px-4 py-12">
      <div className="mx-auto w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <Link href="/" className="mb-6 flex justify-center" aria-label="GON.PE, inicio">
          <Image
            src={branding.logo_url}
            alt={`${branding.brand_name} — ${branding.tagline}`}
            width={2180}
            height={730}
            priority
            unoptimized
            className="h-16 w-auto object-contain"
          />
        </Link>

        <h1 className="text-center text-xl font-bold text-slate-900">Crea tu cuenta GON.PE</h1>
        <p className="mt-1 text-center text-sm text-slate-500">
          Solo te pedimos los datos mínimos para registrar tu pedido y gestionar tus servicios.
        </p>

        {error && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              Nombre completo *
            </label>
            <input
              type="text"
              required
              minLength={2}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="Ej. María Torres"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                Negocio / Empresa
              </label>
              <input
                type="text"
                value={businessName}
                onChange={(e) => setBusinessName(e.target.value)}
                placeholder="Ferretería Sol SAC"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">Teléfono</label>
              <input
                type="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+51 999 000 000"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              Correo electrónico *
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="contacto@empresa.pe"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              Contraseña (mín. 8 caracteres) *
            </label>
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div className="space-y-2" aria-live="polite">
            {turnstileSiteKey ? (
              <>
                <div className="flex justify-center">
                  <div ref={turnstileContainer} />
                </div>
                <p className="text-center text-xs text-slate-500">
                  Completa la verificación para proteger el registro contra bots.
                </p>
                {turnstileMessage && (
                  <p className="text-center text-xs text-rose-600">{turnstileMessage}</p>
                )}
              </>
            ) : (
              <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                La verificación anti-bots no está configurada; el registro está deshabilitado.
              </p>
            )}
          </div>

          <button
            type="submit"
            disabled={loading || !turnstileSiteKey || !turnstileToken}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition"
          >
            <UserPlus className="h-4 w-4" />
            {loading ? "Creando cuenta..." : "Crear cuenta y continuar"}
          </button>
        </form>

        <p className="mt-6 text-center text-sm text-slate-600">
          ¿Ya tienes cuenta?{" "}
          <Link href="/login" className="font-semibold text-indigo-600 hover:underline">
            Inicia sesión
          </Link>
        </p>
      </div>
    </div>
  );
}
