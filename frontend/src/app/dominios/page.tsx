"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  CheckCircle2,
  ExternalLink,
  Globe,
  Lock,
  Search,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import { Navbar } from "@/components/Navbar";
import { api, clearDomainDraft, getStoredUser, saveDomainDraft } from "@/lib/api";
import type { DomainContact, DomainOrderResponse, DomainQuote, UserOut } from "@/types/api";

const COUNTRIES: { code: string; name: string; dial: string }[] = [
  { code: "PE", name: "Perú", dial: "51" },
  { code: "AR", name: "Argentina", dial: "54" },
  { code: "BO", name: "Bolivia", dial: "591" },
  { code: "CL", name: "Chile", dial: "56" },
  { code: "CO", name: "Colombia", dial: "57" },
  { code: "EC", name: "Ecuador", dial: "593" },
  { code: "ES", name: "España", dial: "34" },
  { code: "MX", name: "México", dial: "52" },
  { code: "US", name: "Estados Unidos", dial: "1" },
];

const EXTENSIONS = [".com", ".net", ".org", ".info", ".store", ".online", ".site"];

type ContactForm = Omit<DomainContact, "phone"> & { phoneNumber: string };

function emptyContact(user: UserOut | null): ContactForm {
  const [first = "", ...rest] = (user?.full_name || "").trim().split(/\s+/);
  return {
    first_name: first,
    last_name: rest.join(" "),
    organization: user?.customer?.business_name || "",
    address1: user?.customer?.address || "",
    address2: "",
    city: "",
    state_province: "",
    postal_code: "",
    country: "PE",
    phoneNumber: (user?.customer?.phone || "").replace(/\D/g, "").replace(/^51(?=9\d{8}$)/, ""),
    email: user?.email || "",
  };
}

const inputClass =
  "mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100";

function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: React.ReactNode;
  hint?: string;
}) {
  return (
    <label className="block text-sm">
      <span className="font-medium text-slate-700">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

function DomainSearchContent() {
  const searchParams = useSearchParams();
  const [user, setUser] = useState<UserOut | null>(null);
  const [query, setQuery] = useState("");
  const [quote, setQuote] = useState<DomainQuote | null>(null);
  const [checking, setChecking] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [contact, setContact] = useState<ContactForm>(emptyContact(null));
  const [submitting, setSubmitting] = useState(false);
  const [created, setCreated] = useState<DomainOrderResponse | null>(null);
  const [paying, setPaying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runCheck = async (raw: string) => {
    const value = raw.trim().toLowerCase();
    if (!value) return;
    const domain = value.includes(".") ? value : `${value}.com`;
    setChecking(true);
    setError(null);
    setQuote(null);
    setShowForm(false);
    setCreated(null);
    try {
      setQuote(await api.checkDomain(domain));
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo consultar el dominio.");
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    const stored = getStoredUser();
    setUser(stored);
    setContact(emptyContact(stored));
    const initial = searchParams.get("d");
    if (initial) {
      setQuery(initial);
      clearDomainDraft();
      runCheck(initial).then(() => {
        if (stored) setShowForm(true);
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Refresh profile data so the contact form starts with the latest values.
  useEffect(() => {
    if (!user) return;
    api
      .me()
      .then((me) => {
        setUser(me);
        setContact((prev) => ({ ...emptyContact(me), ...nonEmpty(prev) }));
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  const country = COUNTRIES.find((c) => c.code === contact.country) || COUNTRIES[0];

  const handleBuy = () => {
    if (!quote) return;
    if (!user) {
      saveDomainDraft(quote.domain);
      return;
    }
    setShowForm(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!quote) return;
    const digits = contact.phoneNumber.replace(/\D/g, "");
    if (digits.length < 6) {
      setError("Ingresa un número de teléfono válido.");
      return;
    }
    const payload: DomainContact = {
      first_name: contact.first_name,
      last_name: contact.last_name,
      organization: contact.organization?.trim() || undefined,
      address1: contact.address1,
      address2: contact.address2?.trim() || undefined,
      city: contact.city,
      state_province: contact.state_province,
      postal_code: contact.postal_code,
      country: contact.country,
      phone: `+${country.dial}.${digits}`,
      email: contact.email,
    };
    setSubmitting(true);
    setError(null);
    try {
      setCreated(await api.orderDomain(quote.domain, payload));
      setShowForm(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo registrar el pedido.");
    } finally {
      setSubmitting(false);
    }
  };

  const handlePay = async () => {
    if (!created) return;
    setPaying(true);
    setError(null);
    try {
      const res = await api.payOrder(created.order.id);
      if (res.payment?.checkout_url) {
        window.location.href = res.payment.checkout_url;
      } else {
        setError("PAY SOFIA no devolvió una URL de pago activa.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al iniciar el pago con PAY SOFIA.");
    } finally {
      setPaying(false);
    }
  };

  const set = (key: keyof ContactForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setContact((prev) => ({ ...prev, [key]: e.target.value }));

  return (
    <main className="mx-auto w-full max-w-3xl px-4 py-12">
      <div className="text-center">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700">
          <Globe className="h-3.5 w-3.5" />
          Dominios propios
        </span>
        <h1 className="mt-4 text-3xl font-extrabold tracking-tight text-slate-900 sm:text-4xl">
          Encuentra el dominio para tu negocio
        </h1>
        <p className="mt-3 text-slate-600">
          Registra tu propio dominio y págalo en soles. Incluye privacidad WHOIS gratuita.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          runCheck(query);
        }}
        className="mt-8 flex gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-sm"
      >
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="miempresa.com"
            aria-label="Dominio a buscar"
            autoComplete="off"
            className="w-full rounded-xl py-3 pl-9 pr-3 text-base focus:outline-none"
          />
        </div>
        <button
          type="submit"
          disabled={checking || !query.trim()}
          className="rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition"
        >
          {checking ? "Buscando..." : "Buscar"}
        </button>
      </form>
      <p className="mt-2 text-center text-xs text-slate-500">
        Extensiones disponibles: {EXTENSIONS.join(", ")}
      </p>

      {error && (
        <div className="mt-6 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {quote && !created && (
        <div className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          {quote.available ? (
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-3">
                <CheckCircle2 className="mt-0.5 h-6 w-6 shrink-0 text-emerald-600" />
                <div>
                  <p className="font-mono text-lg font-bold text-slate-900">{quote.domain}</p>
                  <p className="text-sm text-emerald-700">¡Está disponible!</p>
                </div>
              </div>
              <div className="flex items-center gap-4">
                <div className="text-right">
                  <p className="text-2xl font-extrabold text-slate-900">S/ {quote.price_pen}</p>
                  <p className="text-xs text-slate-500">
                    por {quote.years} año{quote.years > 1 ? "s" : ""}
                  </p>
                </div>
                {user ? (
                  !showForm && (
                    <button
                      type="button"
                      onClick={handleBuy}
                      className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 transition"
                    >
                      Comprar
                    </button>
                  )
                ) : (
                  <div className="flex flex-col gap-2">
                    <Link
                      href="/register"
                      onClick={handleBuy}
                      className="rounded-xl bg-indigo-600 px-5 py-2.5 text-center text-sm font-semibold text-white hover:bg-indigo-700 transition"
                    >
                      Crear cuenta y comprar
                    </Link>
                    <Link
                      href="/login"
                      onClick={handleBuy}
                      className="text-center text-xs font-semibold text-indigo-600 hover:underline"
                    >
                      Ya tengo cuenta
                    </Link>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="flex items-start gap-3">
              <XCircle className="mt-0.5 h-6 w-6 shrink-0 text-rose-500" />
              <div>
                <p className="font-mono text-lg font-bold text-slate-900">{quote.domain}</p>
                <p className="text-sm text-slate-600">
                  {quote.reason || "No está disponible."} Prueba con otro nombre u otra extensión.
                </p>
              </div>
            </div>
          )}
        </div>
      )}

      {quote?.available && showForm && user && !created && (
        <form
          onSubmit={handleSubmit}
          className="mt-6 space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
        >
          <div>
            <h2 className="text-lg font-bold text-slate-900">Datos del titular del dominio</h2>
            <p className="mt-1 text-sm text-slate-500">
              El registro de dominios exige estos datos. Quedan ocultos al público con la
              privacidad WHOIS incluida.
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Nombres">
              <input required value={contact.first_name} onChange={set("first_name")} className={inputClass} />
            </Field>
            <Field label="Apellidos">
              <input required value={contact.last_name} onChange={set("last_name")} className={inputClass} />
            </Field>
            <Field label="Empresa (opcional)">
              <input value={contact.organization} onChange={set("organization")} className={inputClass} />
            </Field>
            <Field label="Correo electrónico" hint="Recibirás un correo para verificar al titular.">
              <input
                required
                type="email"
                value={contact.email}
                onChange={set("email")}
                className={inputClass}
              />
            </Field>
            <Field label="Dirección">
              <input
                required
                minLength={3}
                value={contact.address1}
                onChange={set("address1")}
                placeholder="Av. Arequipa 123"
                className={inputClass}
              />
            </Field>
            <Field label="Referencia / Dpto. (opcional)">
              <input value={contact.address2} onChange={set("address2")} className={inputClass} />
            </Field>
            <Field label="Ciudad">
              <input required value={contact.city} onChange={set("city")} placeholder="Lima" className={inputClass} />
            </Field>
            <Field label="Departamento / Región">
              <input
                required
                value={contact.state_province}
                onChange={set("state_province")}
                placeholder="Lima"
                className={inputClass}
              />
            </Field>
            <Field label="Código postal">
              <input
                required
                value={contact.postal_code}
                onChange={set("postal_code")}
                placeholder="15001"
                className={inputClass}
              />
            </Field>
            <Field label="País">
              <select value={contact.country} onChange={set("country")} className={inputClass}>
                {COUNTRIES.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Teléfono">
              <div className="mt-1 flex">
                <span className="inline-flex items-center rounded-l-xl border border-r-0 border-slate-300 bg-slate-50 px-3 text-sm text-slate-600">
                  +{country.dial}
                </span>
                <input
                  required
                  inputMode="tel"
                  value={contact.phoneNumber}
                  onChange={set("phoneNumber")}
                  placeholder="987654321"
                  className="w-full rounded-r-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
                />
              </div>
            </Field>
          </div>

          <div className="flex items-center justify-between border-t border-slate-100 pt-4">
            <div>
              <p className="font-mono text-sm font-semibold text-slate-900">{quote.domain}</p>
              <p className="text-xs text-slate-500">Registro por 1 año</p>
            </div>
            <p className="text-xl font-extrabold text-indigo-600">S/ {quote.price_pen}</p>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition"
          >
            <Lock className="h-4 w-4" />
            {submitting ? "Generando pedido..." : "Generar pedido y continuar al pago"}
          </button>
        </form>
      )}

      {created && (
        <div className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-3 text-emerald-700">
            <CheckCircle2 className="h-7 w-7" />
            <h2 className="text-xl font-bold text-slate-900">
              Pedido registrado ({created.order.order_ref})
            </h2>
          </div>
          <div className="mt-4 space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
            <div className="flex justify-between">
              <span className="text-slate-500">Dominio</span>
              <span className="font-mono font-semibold">{created.domain.domain_name}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Total a pagar</span>
              <span className="font-bold text-slate-900">S/ {created.order.total_amount}</span>
            </div>
          </div>
          <div className="mt-4 flex items-start gap-3 rounded-xl border border-indigo-200 bg-indigo-50 p-4 text-xs text-indigo-900">
            <ShieldCheck className="h-5 w-5 shrink-0 text-indigo-600" />
            <p>
              El dominio se registra a tu nombre en cuanto PAY SOFIA confirme el pago. Podrás verlo
              en <strong>Mi Panel → Mis dominios</strong>.
            </p>
          </div>
          <div className="mt-5 flex flex-col gap-3 sm:flex-row">
            <button
              type="button"
              onClick={handlePay}
              disabled={paying}
              className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition"
            >
              <ExternalLink className="h-4 w-4" />
              {paying ? "Conectando con PAY SOFIA..." : "Pagar ahora con PAY SOFIA"}
            </button>
            <Link
              href="/dashboard"
              className="inline-flex items-center justify-center rounded-xl border border-slate-300 px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 transition"
            >
              Ir a Mi Panel
            </Link>
          </div>
        </div>
      )}
    </main>
  );
}

function nonEmpty(form: ContactForm): Partial<ContactForm> {
  return Object.fromEntries(
    Object.entries(form).filter(([, v]) => typeof v === "string" && v.trim() !== "")
  ) as Partial<ContactForm>;
}

export default function DominiosPage() {
  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <Navbar />
      <Suspense
        fallback={<div className="py-16 text-center text-sm text-slate-500">Cargando...</div>}
      >
        <DomainSearchContent />
      </Suspense>
    </div>
  );
}
