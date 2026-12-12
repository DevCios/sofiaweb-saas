"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Clock,
  Globe,
  Lock,
  Mail,
  Search,
  Server,
  XCircle,
} from "lucide-react";

import { Navbar } from "@/components/Navbar";
import { useBranding } from "@/components/BrandingProvider";
import { OrderBreakdown, perCycle } from "@/components/OrderBreakdown";
import { api, getStoredUser, saveCheckoutDraft } from "@/lib/api";
import type {
  DomainQuote,
  Plan,
  SiteDomainMode,
  SubdomainCheckResponse,
  SubdomainReservation,
} from "@/types/api";

type ServiceKind = "web" | "correo";

const MODE_TABS: { mode: SiteDomainMode; title: string; hint: string; emailHint?: string }[] = [
  { mode: "GONPE_SUBDOMAIN", title: "Dominio .gon.pe", hint: "Incluido en tu plan" },
  { mode: "REGISTER_DOMAIN", title: "Comprar dominio", hint: "minegocio.com + plan" },
  {
    mode: "EXTERNAL_DOMAIN",
    title: "Ya tengo dominio",
    hint: "Namecheap, GoDaddy, Hostinger…",
    emailHint: "Tus DNS se quedan donde están",
  },
];

const PREVIEW_EXAMPLES: Record<SiteDomainMode, [string, string][]> = {
  GONPE_SUBDOMAIN: [["ferreteria", ".gon.pe"], ["restaurante", ".gon.pe"], ["consultorio", ".gon.pe"]],
  REGISTER_DOMAIN: [["mibodega", ".com"], ["dentalsonrisa", ".pe"], ["tallerruiz", ".com"]],
  EXTERNAL_DOMAIN: [["estudiocontable", ".pe"], ["panaderialuz", ".com"], ["mibodega", ".pe"]],
  EXTERNAL_EMAIL: [["estudiocontable", ".pe"]],
};

/** Splits what the customer typed into [name, suffix] for the hero; null when empty. */
function previewParts(mode: SiteDomainMode, raw: string): [string, string] | null {
  const value = raw.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").split("/")[0];
  if (!value) return null;
  if (mode === "GONPE_SUBDOMAIN") {
    const label = value.replace(/\.gon\.pe$/, "").replace(/[^a-z0-9-]/g, "");
    return label ? [label, ".gon.pe"] : null;
  }
  const dot = value.indexOf(".");
  if (dot <= 0) return [value, mode === "REGISTER_DOMAIN" ? ".com" : ""];
  return [value.slice(0, dot), value.slice(dot)];
}

/** Plans that include email but no website. */
function isEmailOnly(plan: Plan): boolean {
  return plan.includes_email && !plan.includes_hosting;
}

/** Light client-side check; the backend validates for real. */
function normalizeOwnDomain(raw: string): string | null {
  let d = raw.trim().toLowerCase().replace(/^https?:\/\//, "").split("/")[0].replace(/\.$/, "");
  if (d.startsWith("www.")) d = d.slice(4);
  const labels = d.split(".");
  if (labels.length < 2 || d.length > 253) return null;
  if (!labels.every((l) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(l))) return null;
  if (!/^[a-z]{2,24}$/.test(labels[labels.length - 1])) return null;
  if (d === "gon.pe" || d.endsWith(".gon.pe")) return null;
  return d;
}

export default function HomePage() {
  return (
    <Suspense fallback={null}>
      <HomeContent />
    </Suspense>
  );
}

function HomeContent() {
  const { branding } = useBranding();
  const router = useRouter();
  const searchParams = useSearchParams();
  // "Solo correo" (from the menu or ?servicio=correo) shows email-only plans and lets
  // a domain bought elsewhere keep its DNS.
  const [service, setService] = useState<ServiceKind>("web");
  const [plans, setPlans] = useState<Plan[]>([]);
  const [loadingPlans, setLoadingPlans] = useState(true);
  const [plansError, setPlansError] = useState<string | null>(null);

  const [selectedPlan, setSelectedPlan] = useState<Plan | null>(null);
  const [subdomainInput, setSubdomainInput] = useState("");
  const [checking, setChecking] = useState(false);
  const [checkResult, setCheckResult] = useState<SubdomainCheckResponse | null>(null);
  const [reserving, setReserving] = useState(false);
  const [reservation, setReservation] = useState<SubdomainReservation | null>(null);
  const [subError, setSubError] = useState<string | null>(null);

  // Where the site will live (the 3 ways to have a website).
  const [mode, setMode] = useState<SiteDomainMode>("GONPE_SUBDOMAIN");
  const [domainInput, setDomainInput] = useState("");
  const [domainQuote, setDomainQuote] = useState<DomainQuote | null>(null);
  const [checkingDomain, setCheckingDomain] = useState(false);
  const [ownDomainInput, setOwnDomainInput] = useState("");
  const [ownDomain, setOwnDomain] = useState<string | null>(null);

  // Own domain + email only: the customer keeps their DNS and adds our mail records.
  const orderMode: SiteDomainMode =
    mode === "EXTERNAL_DOMAIN" && service === "correo" ? "EXTERNAL_EMAIL" : mode;
  const visiblePlans = useMemo(() => {
    if (service !== "correo") return plans;
    const emailPlans = plans.filter(isEmailOnly);
    return emailPlans.length > 0 ? emailPlans : plans;
  }, [plans, service]);

  // Hero headline: what the customer typed, or a cycling example while the field is empty.
  const examples = PREVIEW_EXAMPLES[mode];
  const [exampleIndex, setExampleIndex] = useState(0);
  const typedPreview = previewParts(
    mode,
    mode === "GONPE_SUBDOMAIN" ? subdomainInput : mode === "REGISTER_DOMAIN" ? domainInput : ownDomainInput,
  );
  const previewIsExample = typedPreview === null;
  const [previewName, previewSuffix] = typedPreview ?? examples[exampleIndex % examples.length];
  const previewKey = `${mode}-${exampleIndex}`;
  useEffect(() => {
    if (!previewIsExample) return;
    const id = window.setInterval(() => setExampleIndex((i) => i + 1), 2600);
    return () => window.clearInterval(id);
  }, [previewIsExample]);

  const siteName =
    mode === "GONPE_SUBDOMAIN"
      ? reservation?.fqdn ?? null
      : mode === "REGISTER_DOMAIN"
        ? (domainQuote?.available ? domainQuote.domain : null)
        : ownDomain;

  const loadPlans = useCallback(() => {
    setLoadingPlans(true);
    setPlansError(null);
    api
      .listPlans()
      .then((data) => {
        setPlans(data);
        const featured = data.find((p) => p.is_featured) || data[0] || null;
        setSelectedPlan(featured);
      })
      .catch((err: Error) => setPlansError(err.message))
      .finally(() => setLoadingPlans(false));
  }, []);

  useEffect(() => {
    loadPlans();
  }, [loadPlans]);

  // ?servicio=correo&dominio=minegocio.com (menu link, "Agregar correo" in the panel).
  useEffect(() => {
    const wanted: ServiceKind = searchParams.get("servicio") === "correo" ? "correo" : "web";
    setService(wanted);
    const domain = searchParams.get("dominio");
    if (domain) {
      const normalized = normalizeOwnDomain(domain);
      setMode("EXTERNAL_DOMAIN");
      setOwnDomainInput(domain);
      setOwnDomain(normalized);
    }
  }, [searchParams]);

  // Keep the chosen plan within the plans shown for the current service.
  useEffect(() => {
    if (visiblePlans.length === 0) return;
    if (!selectedPlan || !visiblePlans.some((p) => p.id === selectedPlan.id)) {
      setSelectedPlan(visiblePlans.find((p) => p.is_featured) || visiblePlans[0]);
    }
  }, [visiblePlans, selectedPlan]);

  // The sticky bar only shows while the in-card "Continuar al pago" button is off screen,
  // so the customer never sees two payment buttons at once.
  const payButtonRef = useRef<HTMLButtonElement | null>(null);
  const [payButtonVisible, setPayButtonVisible] = useState(true);
  useEffect(() => {
    const el = payButtonRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => setPayButtonVisible(entry.isIntersecting));
    observer.observe(el);
    return () => observer.disconnect();
  }, [siteName, selectedPlan]);

  const handleCheckSubdomain = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!subdomainInput.trim()) return;
    setChecking(true);
    setSubError(null);
    setReservation(null);
    try {
      const res = await api.checkSubdomain(subdomainInput);
      setCheckResult(res);
    } catch (err) {
      setSubError(err instanceof Error ? err.message : "No se pudo verificar el subdominio.");
    } finally {
      setChecking(false);
    }
  };

  const handleReserveSubdomain = async () => {
    if (!checkResult?.available) return;
    setReserving(true);
    setSubError(null);
    try {
      const res = await api.reserveSubdomain(checkResult.label);
      setReservation(res);
    } catch (err) {
      setSubError(err instanceof Error ? err.message : "No se pudo reservar el subdominio.");
    } finally {
      setReserving(false);
    }
  };

  const handleCheckDomain = async (e: React.FormEvent) => {
    e.preventDefault();
    const value = domainInput.trim().toLowerCase();
    if (!value) return;
    setCheckingDomain(true);
    setSubError(null);
    setDomainQuote(null);
    try {
      setDomainQuote(await api.checkDomain(value.includes(".") ? value : `${value}.com`));
    } catch (err) {
      setSubError(err instanceof Error ? err.message : "No se pudo consultar el dominio.");
    } finally {
      setCheckingDomain(false);
    }
  };

  const handleUseOwnDomain = (e: React.FormEvent) => {
    e.preventDefault();
    const domain = normalizeOwnDomain(ownDomainInput);
    setOwnDomain(domain);
    setSubError(domain ? null : "Escribe tu dominio así: minegocio.com (sin .gon.pe).");
  };

  const handleContinueCheckout = () => {
    if (!selectedPlan || !siteName) return;
    const base = {
      planId: selectedPlan.id,
      planName: selectedPlan.name,
      planPrice: selectedPlan.price_pen,
      planBillingCycle: selectedPlan.billing_cycle,
    };
    if (mode === "GONPE_SUBDOMAIN" && reservation) {
      saveCheckoutDraft({
        ...base,
        domainMode: mode,
        reservationToken: reservation.reservation_token,
        subdomainFqdn: reservation.fqdn,
        expiresAt: reservation.expires_at,
      });
    } else if (mode === "REGISTER_DOMAIN" && domainQuote?.price_pen) {
      saveCheckoutDraft({
        ...base,
        domainMode: mode,
        subdomainFqdn: domainQuote.domain,
        domainPricePen: domainQuote.price_pen,
      });
    } else {
      saveCheckoutDraft({ ...base, domainMode: orderMode, subdomainFqdn: siteName });
    }
    const user = getStoredUser();
    if (user) {
      router.push("/checkout");
    } else {
      router.push("/register?next=/checkout");
    }
  };

  return (
    <div className="min-h-screen flex flex-col">
      <Navbar />

      {/* Hero: the headline is the customer's own address, live from the search field. */}
      <section className="border-b border-slate-200 bg-white">
        <div className="mx-auto grid max-w-7xl gap-10 px-4 pb-14 pt-10 sm:px-6 lg:grid-cols-12 lg:gap-14 lg:px-8 lg:pb-20 lg:pt-16">
          <div className="lg:col-span-6 lg:pt-6">
            <h1 className="@container">
              <span className="sr-only">
                Página web y correo empresarial con la dirección de tu negocio
              </span>
              <span aria-hidden="true" className="block text-xl font-medium text-slate-600 sm:text-2xl">
                {service === "correo" ? "Tu correo empresarial en" : "Tu negocio en internet, en"}
              </span>
              <span
                aria-hidden="true"
                key={previewIsExample ? previewKey : "typed"}
                // Sized so the whole address fits on one line of the column; very long
                // names fall back to a readable minimum and wrap.
                style={{
                  fontSize: `clamp(1.75rem, calc(100cqw / ${Math.max(previewName.length + previewSuffix.length, 8) * 0.56}), 4.75rem)`,
                }}
                className={`mt-2 block font-bold leading-[1.05] tracking-[-0.035em] text-ink [overflow-wrap:anywhere] ${
                  previewIsExample ? "address-swap" : ""
                }`}
              >
                <span className="underline decoration-marigold decoration-[0.14em] underline-offset-[0.16em] [text-decoration-skip-ink:none]">
                  {previewName}
                </span>
                <span className="text-slate-400">{previewSuffix}</span>
              </span>
            </h1>
            <p aria-hidden="true" className="mt-6 flex items-center gap-2.5 text-base text-slate-700 sm:text-lg">
              <Mail className="h-5 w-5 shrink-0 text-indigo-600" />
              <span className="[overflow-wrap:anywhere]">
                {service === "correo" ? "Escribe desde " : "y tus correos llegan a "}
                <strong className="font-semibold text-ink">
                  ventas@{previewName}
                  {previewSuffix}
                </strong>
              </span>
            </p>
            <p className="mt-6 hidden max-w-xl text-base leading-relaxed text-slate-600 sm:block">
              {service === "correo"
                ? "Buzones con tu dominio, listos para Gmail, Outlook o el celular. Tu web se queda donde está."
                : "Escribe el nombre de tu negocio. Nosotros instalamos la web, el correo y el candado de seguridad; tú solo pagas en soles."}
            </p>
            <dl className="mt-8 hidden max-w-lg grid-cols-3 sm:grid gap-4 border-t border-slate-200 pt-5 text-sm">
              <div>
                <dt className="text-slate-500">Listo en</dt>
                <dd className="mt-0.5 font-semibold text-ink">minutos</dd>
              </div>
              <div>
                <dt className="text-slate-500">Pagas en</dt>
                <dd className="mt-0.5 font-semibold text-ink">soles</dd>
              </div>
              <div>
                <dt className="text-slate-500">SSL</dt>
                <dd className="mt-0.5 font-semibold text-ink">incluido</dd>
              </div>
            </dl>
          </div>

          <div className="lg:col-span-6">
          {/* Search, temporary reservation and plan choice */}
          <div
            id="subdominio"
            className="scroll-mt-24 rounded-2xl border border-slate-300/80 bg-white p-5 sm:p-6 lg:shadow-[0_24px_48px_-32px_rgba(22,22,58,0.35)]"
          >
            <div
              role="radiogroup"
              aria-label="Qué quieres contratar"
              className="mb-4 grid grid-cols-2 gap-1 rounded-xl bg-slate-100 p-1 text-sm font-semibold"
            >
              {(
                [
                  { kind: "web", label: "Página web + correo", icon: Globe },
                  { kind: "correo", label: "Solo correo", icon: Mail },
                ] as const
              ).map(({ kind, label, icon: Icon }) => (
                <button
                  key={kind}
                  type="button"
                  role="radio"
                  aria-checked={service === kind}
                  onClick={() => {
                    setService(kind);
                    setSubError(null);
                  }}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-2 py-2 transition ${
                    service === kind ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  {label}
                </button>
              ))}
            </div>
            <p className="mb-2 text-left text-sm font-semibold text-ink">
              {service === "correo" ? "¿Con qué dominio usarás tu correo?" : "¿Dónde estará tu página web?"}
            </p>
            <div role="tablist" aria-label="Tipo de dominio" className="mb-4 grid grid-cols-3 gap-2">
              {MODE_TABS.map((tab) => (
                <button
                  key={tab.mode}
                  type="button"
                  role="tab"
                  aria-selected={mode === tab.mode}
                  onClick={() => {
                    setMode(tab.mode);
                    setSubError(null);
                  }}
                  className={`rounded-xl border px-2 py-2.5 text-center transition ${
                    mode === tab.mode
                      ? "border-indigo-600 bg-indigo-50 ring-2 ring-indigo-600/15"
                      : "border-slate-200 hover:border-slate-300"
                  }`}
                >
                  <span className="block text-xs font-semibold leading-tight text-slate-900 sm:text-sm">
                    {tab.title}
                  </span>
                  <span className="hidden text-[11px] text-slate-500 sm:block">
                    {service === "correo" && tab.emailHint ? tab.emailHint : tab.hint}
                  </span>
                </button>
              ))}
            </div>

            {mode === "GONPE_SUBDOMAIN" && (
            <>
            <form onSubmit={handleCheckSubdomain} className="flex flex-col gap-3 sm:flex-row">
              <div className="relative flex flex-1 items-center rounded-xl border border-slate-300 bg-slate-50 focus-within:border-indigo-500 focus-within:bg-white focus-within:ring-2 focus-within:ring-indigo-100">
                <Search className="ml-3.5 h-4 w-4 text-slate-400" />
                <input
                  type="text"
                  value={subdomainInput}
                  onChange={(e) => {
                    setSubdomainInput(e.target.value);
                    setCheckResult(null);
                    setReservation(null);
                  }}
                  placeholder="minegocio"
                  className="w-full bg-transparent px-3 py-3 text-sm font-medium text-slate-900 outline-none placeholder:text-slate-400"
                />
                <span className="pr-3.5 text-sm font-semibold text-indigo-600 select-none">
                  .gon.pe
                </span>
              </div>
              <button
                type="submit"
                disabled={checking || !subdomainInput.trim()}
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-6 py-3 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 transition"
              >
                {checking ? "Verificando..." : "Verificar"}
              </button>
            </form>

            <div className="mt-2.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span>Ejemplos:</span>
              {["ferreteria", "restaurante", "consultorio", "minegocio"].map((ex) => (
                <button
                  key={ex}
                  type="button"
                  onClick={() => setSubdomainInput(ex)}
                  className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700 hover:bg-indigo-50 hover:text-indigo-700 transition"
                >
                  {ex}.gon.pe
                </button>
              ))}
            </div>
            </>
            )}

            {mode === "REGISTER_DOMAIN" && (
              <>
                <form onSubmit={handleCheckDomain} className="flex flex-col gap-3 sm:flex-row">
                  <div className="relative flex flex-1 items-center rounded-xl border border-slate-300 bg-slate-50 focus-within:border-indigo-500 focus-within:bg-white focus-within:ring-2 focus-within:ring-indigo-100">
                    <Search className="ml-3.5 h-4 w-4 text-slate-400" />
                    <input
                      type="text"
                      value={domainInput}
                      onChange={(e) => {
                        setDomainInput(e.target.value);
                        setDomainQuote(null);
                      }}
                      placeholder="minegocio.com"
                      aria-label="Dominio a comprar"
                      className="w-full bg-transparent px-3 py-3 text-sm font-medium text-slate-900 outline-none placeholder:text-slate-400"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={checkingDomain || !domainInput.trim()}
                    className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-6 py-3 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 transition"
                  >
                    {checkingDomain ? "Buscando..." : "Buscar"}
                  </button>
                </form>
                <p className="mt-2.5 text-left text-xs text-slate-500">
                  El dominio se paga junto con el plan (1 año) y queda configurado automáticamente.
                </p>
                {domainQuote && (
                  <div
                    className={`mt-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border px-4 py-3 text-left text-sm ${
                      domainQuote.available
                        ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                        : "border-amber-200 bg-amber-50 text-amber-900"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      {domainQuote.available ? (
                        <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0" />
                      ) : (
                        <XCircle className="h-5 w-5 text-amber-600 shrink-0" />
                      )}
                      <div>
                        <p className="font-semibold">
                          {domainQuote.domain}{" "}
                          {domainQuote.available ? "está disponible" : "no está disponible"}
                        </p>
                        <p className="text-xs opacity-85">
                          {domainQuote.available
                            ? `S/ ${domainQuote.price_pen} por 1 año, además del plan`
                            : domainQuote.reason || "Prueba con otro nombre u otra extensión."}
                        </p>
                      </div>
                    </div>

                  </div>
                )}
              </>
            )}

            {mode === "EXTERNAL_DOMAIN" && (
              <>
                <form onSubmit={handleUseOwnDomain} className="flex flex-col gap-3 sm:flex-row">
                  <div className="relative flex flex-1 items-center rounded-xl border border-slate-300 bg-slate-50 focus-within:border-indigo-500 focus-within:bg-white focus-within:ring-2 focus-within:ring-indigo-100">
                    <Globe className="ml-3.5 h-4 w-4 text-slate-400" />
                    <input
                      type="text"
                      value={ownDomainInput}
                      onChange={(e) => {
                        setOwnDomainInput(e.target.value);
                        setOwnDomain(null);
                      }}
                      placeholder="minegocio.com"
                      aria-label="Tu dominio"
                      className="w-full bg-transparent px-3 py-3 text-sm font-medium text-slate-900 outline-none placeholder:text-slate-400"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={!ownDomainInput.trim()}
                    className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-6 py-3 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 transition"
                  >
                    Usar este dominio
                  </button>
                </form>
                <p className="mt-2.5 text-left text-xs text-slate-500">
                  {service === "correo"
                    ? "Tu dominio y tu web se quedan donde están. Después del pago te daremos 4 registros DNS para copiar en tu proveedor y tu correo quedará funcionando aquí."
                    : "Sigues pagando el dominio donde lo compraste. Después del pago te diremos qué servidores DNS poner en tu proveedor; un solo cambio y nosotros configuramos web, correo y SSL."}
                </p>
                {ownDomain && (
                  <div className="mt-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-left text-sm text-indigo-950">
                    <div className="flex items-center gap-2.5">
                      <CheckCircle2 className="h-5 w-5 text-indigo-600 shrink-0" />
                      <p className="font-semibold">
                        {service === "correo"
                          ? `Tu correo será @${ownDomain}`
                          : `Tu sitio estará en ${ownDomain}`}
                      </p>
                    </div>

                  </div>
                )}
              </>
            )}

            {subError && (
              <div className="mt-4 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                <XCircle className="h-4 w-4 shrink-0" />
                <span>{subError}</span>
              </div>
            )}

            {mode === "GONPE_SUBDOMAIN" && checkResult && !reservation && (
              <div
                className={`mt-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border px-4 py-3 text-sm ${
                  checkResult.available
                    ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                    : "border-amber-200 bg-amber-50 text-amber-900"
                }`}
              >
                <div className="flex items-center gap-2.5 text-left">
                  {checkResult.available ? (
                    <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0" />
                  ) : (
                    <XCircle className="h-5 w-5 text-amber-600 shrink-0" />
                  )}
                  <div>
                    <p className="font-semibold">
                      {checkResult.fqdn}{" "}
                      {checkResult.available ? "está disponible" : "no está disponible"}
                    </p>
                    {checkResult.reason && (
                      <p className="text-xs opacity-85">{checkResult.reason}</p>
                    )}
                  </div>
                </div>
                {checkResult.available && (
                  <button
                    type="button"
                    onClick={handleReserveSubdomain}
                    disabled={reserving}
                    className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50 transition shrink-0"
                  >
                    {reserving ? "Reservando..." : "Reservar por 30 min"}
                  </button>
                )}
              </div>
            )}

            {mode === "GONPE_SUBDOMAIN" && reservation && (
              <div className="mt-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-left text-sm text-indigo-950">
                <div className="flex items-center gap-2.5">
                  <Clock className="h-5 w-5 text-indigo-600 shrink-0" />
                  <div>
                    <p className="font-semibold">
                      Dominio reservado temporalmente: {reservation.fqdn}
                    </p>
                    <p className="text-xs text-indigo-700">
                      Reserva activa hasta{" "}
                      {new Date(reservation.expires_at).toLocaleTimeString("es-PE", {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                      . El hosting y correo se crearán únicamente tras confirmar el pago.
                    </p>
                  </div>
                </div>
              </div>
            )}

            {siteName && (
              <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4 text-left">
                <p className="text-sm font-semibold text-ink">
                  Elige tu plan
                </p>
                {visiblePlans.length === 0 ? (
                  <p className="mt-2 text-sm text-slate-500">Cargando planes...</p>
                ) : (
                  <div role="radiogroup" aria-label="Plan" className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {visiblePlans.map((plan) => {
                      const active = selectedPlan?.id === plan.id;
                      return (
                        <button
                          key={plan.id}
                          type="button"
                          role="radio"
                          aria-checked={active}
                          onClick={() => setSelectedPlan(plan)}
                          className={`rounded-lg border px-3 py-2 text-left transition ${
                            active
                              ? "border-indigo-600 bg-white ring-2 ring-indigo-600/15"
                              : "border-slate-200 bg-white hover:border-slate-300"
                          }`}
                        >
                          <span className="block text-sm font-semibold text-slate-900">{plan.name}</span>
                          <span className="block text-xs text-slate-500">
                            S/ {plan.price_pen}
                            {perCycle(plan.billing_cycle)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {selectedPlan && (
                  <>
                    <div className="mt-4">
                      <OrderBreakdown
                        planName={selectedPlan.name}
                        planPrice={selectedPlan.price_pen}
                        billingCycle={selectedPlan.billing_cycle}
                        mode={orderMode}
                        siteName={siteName}
                        domainPrice={domainQuote?.price_pen ?? undefined}
                      />
                    </div>
                    <button
                      ref={payButtonRef}
                      type="button"
                      onClick={handleContinueCheckout}
                      className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 transition"
                    >
                      Continuar al pago
                      <ArrowRight className="h-4 w-4" />
                    </button>
                  </>
                )}
              </div>
            )}
          </div>

          <p className="mt-4 text-sm text-slate-600">
            ¿Solo quieres comprar un dominio, sin plan?{" "}
            <Link href="/dominios" className="font-semibold text-indigo-600 hover:underline">
              Busca y compra tu dominio
            </Link>
          </p>
          </div>
        </div>
      </section>

      {/* Step 1: 4 Commercial Plans */}
      <section id="planes" className="mx-auto w-full max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="mb-10 max-w-2xl">
          <h2 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Planes claros, en soles
          </h2>
          <p className="mt-2 text-slate-600">
            Todos los planes funcionan con un dominio .gon.pe incluido, un dominio nuevo o el que
            ya tienes. Sin costos ocultos.
          </p>
        </div>

        {loadingPlans ? (
          <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="h-96 animate-pulse rounded-2xl bg-slate-200/70" />
            ))}
          </div>
        ) : plansError ? (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-sm text-rose-700">
            <p>No pudimos cargar los planes en este momento.</p>
            <button
              type="button"
              onClick={loadPlans}
              className="mt-3 rounded-lg bg-white px-4 py-2 text-sm font-semibold text-rose-700 ring-1 ring-rose-200 hover:bg-rose-100 transition"
            >
              Intentar de nuevo
            </button>
          </div>
        ) : (
          <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
            {visiblePlans.map((plan) => {
              const isSelected = selectedPlan?.id === plan.id;
              return (
                <div
                  key={plan.id}
                  className={`relative flex flex-col rounded-2xl border bg-white p-6 transition ${
                    isSelected
                      ? "border-indigo-600 ring-2 ring-indigo-600/20"
                      : plan.is_featured
                        ? "border-ink"
                        : "border-slate-200 hover:border-slate-300"
                  }`}
                >
                  {plan.is_featured && (
                    <span className="absolute -top-3 left-6 rounded-full bg-indigo-600 px-3 py-0.5 text-xs font-semibold text-white">
                      Más elegido
                    </span>
                  )}

                  <div className="flex items-center gap-2 mb-3">
                    {plan.includes_hosting && (
                      <span className="inline-flex items-center gap-1 rounded-md bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-700">
                        <Server className="h-3 w-3" /> Hosting web
                      </span>
                    )}
                    {plan.includes_email && (
                      <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                        <Mail className="h-3 w-3" /> Correo
                      </span>
                    )}
                  </div>

                  <h3 className="text-lg font-bold text-slate-900">{plan.name}</h3>
                  {plan.tagline && (
                    <p className="mt-1 text-xs text-slate-500 min-h-[32px]">{plan.tagline}</p>
                  )}

                  <div className="mt-5 flex items-baseline gap-1">
                    <span className="text-sm font-semibold text-slate-500">S/</span>
                    <span className="text-4xl font-extrabold tracking-tight text-slate-900">
                      {plan.price_pen}
                    </span>
                    <span className="text-xs font-medium text-slate-500">
                      {perCycle(plan.billing_cycle)}
                    </span>
                  </div>

                  <ul className="mt-6 flex-1 space-y-2.5 text-sm text-slate-600">
                    {plan.features.map((feat) => (
                      <li key={feat.id} className="flex items-start gap-2">
                        <Check className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600" />
                        <span className="text-xs leading-5">{feat.label}</span>
                      </li>
                    ))}
                  </ul>

                  <button
                    type="button"
                    onClick={() => {
                      setSelectedPlan(plan);
                      if (!siteName) {
                        document.getElementById("subdominio")?.scrollIntoView({ behavior: "smooth" });
                      }
                    }}
                    className={`mt-6 w-full rounded-xl px-4 py-2.5 text-sm font-semibold transition ${
                      isSelected
                        ? "bg-indigo-600 text-white hover:bg-indigo-700"
                        : "bg-slate-900 text-white hover:bg-slate-800"
                    }`}
                  >
                    {isSelected ? "Plan seleccionado" : "Elegir este plan"}
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* How it works */}
      <section id="como-funciona" className="border-t border-slate-200 bg-white py-16">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <h2 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            De la idea a tu web, en cuatro pasos
          </h2>
          <ol className="mt-10 grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                step: "01",
                title: "Elige tu dominio y plan",
                desc: "Usa un dominio .gon.pe incluido, compra uno nuevo o conecta el que ya tienes.",
                icon: Globe,
              },
              {
                step: "02",
                title: "Paga seguro en soles",
                desc: "Crea tu cuenta y paga con PAY SOFIA. Solo pagas lo que ves en el resumen.",
                icon: Lock,
              },
              {
                step: "03",
                title: "Configura tu sitio",
                desc: "Elige WordPress o sube tu propio sitio y crea los correos de tu empresa.",
                icon: Mail,
              },
              {
                step: "04",
                title: "Instalamos todo por ti",
                desc: "Tu web, correo y candado SSL quedan listos en minutos, sin tocar nada técnico.",
                icon: Server,
              },
            ].map((item) => (
              <li key={item.step} className="border-t-2 border-ink pt-4">
                <span className="text-4xl font-bold tracking-tight text-indigo-600">{item.step}</span>
                <h3 className="mt-3 text-base font-bold text-ink">{item.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{item.desc}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Sticky summary bar when both plan & reservation are ready */}
      {selectedPlan && siteName && !payButtonVisible && (
        <div className="sticky bottom-0 z-30 border-t border-indigo-200 bg-indigo-950 text-white px-4 py-3.5 shadow-xl">
          <div className="mx-auto flex max-w-7xl flex-col sm:flex-row items-center justify-between gap-3">
            <div className="text-sm">
              <span className="font-semibold text-indigo-200">Tu selección:</span>{" "}
              <strong>{selectedPlan.name}</strong> (S/ {selectedPlan.price_pen}
              {perCycle(selectedPlan.billing_cycle)}) +{" "}
              <span className="rounded bg-indigo-800 px-2 py-0.5 font-mono text-xs">
                {siteName}
              </span>
              {mode === "REGISTER_DOMAIN" && domainQuote?.price_pen && (
                <span className="ml-1 text-indigo-200">(dominio S/ {domainQuote.price_pen}/año)</span>
              )}
            </div>
            <button
              type="button"
              onClick={handleContinueCheckout}
              className="inline-flex items-center gap-2 rounded-xl bg-white px-5 py-2 text-sm font-bold text-indigo-950 hover:bg-indigo-50 transition"
            >
              Continuar al pago
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      <footer className="mt-auto border-t border-slate-200 bg-slate-50 py-8 text-center text-xs text-slate-500">
        <p>© {new Date().getFullYear()} {branding.brand_name} — {branding.footer_text}</p>
        {branding.support_email && <a className="mt-2 inline-block hover:text-indigo-600" href={`mailto:${branding.support_email}`}>{branding.support_email}</a>}
        {branding.support_url && <a className="ml-3 inline-block hover:text-indigo-600" href={branding.support_url} target="_blank" rel="noreferrer">Centro de soporte</a>}
      </footer>
    </div>
  );
}
