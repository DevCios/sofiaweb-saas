"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CheckCircle2, CreditCard, ExternalLink, Globe, ShieldCheck } from "lucide-react";

import {
  type ContactForm,
  DomainContactFields,
  emptyContact,
  nonEmpty,
  toDomainContact,
} from "@/components/DomainContactFields";
import { Navbar } from "@/components/Navbar";
import { api, clearCheckoutDraft, getCheckoutDraft, getStoredUser } from "@/lib/api";
import type { CheckoutDraft, CreateOrderPayload, Order, SiteDomainMode } from "@/types/api";

const SITE_LABEL: Record<SiteDomainMode, string> = {
  GONPE_SUBDOMAIN: "Subdominio reservado",
  REGISTER_DOMAIN: "Dominio nuevo (1 año)",
  EXTERNAL_DOMAIN: "Tu dominio",
};

function money(value: number): string {
  return value.toFixed(2);
}

export default function CheckoutPage() {
  const router = useRouter();
  const [draft, setDraft] = useState<CheckoutDraft | null>(null);
  const [contact, setContact] = useState<ContactForm>(emptyContact(null));
  const [order, setOrder] = useState<Order | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [paying, setPaying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const user = getStoredUser();
    if (!user) {
      router.replace("/login");
      return;
    }
    setDraft(getCheckoutDraft());
    setContact(emptyContact(user));
    // Latest profile data for the domain holder form.
    api
      .me()
      .then((me) => setContact((prev) => ({ ...emptyContact(me), ...nonEmpty(prev) })))
      .catch(() => undefined);
  }, [router]);

  const mode: SiteDomainMode = draft?.domainMode ?? "GONPE_SUBDOMAIN";
  const planPrice = Number(draft?.planPrice ?? 0);
  const domainPrice = mode === "REGISTER_DOMAIN" ? Number(draft?.domainPricePen ?? 0) : 0;

  const handleCreateOrder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft) return;
    const payload: CreateOrderPayload = { plan_id: draft.planId, domain_mode: mode };
    if (mode === "GONPE_SUBDOMAIN") {
      payload.reservation_token = draft.reservationToken;
    } else {
      payload.domain = draft.subdomainFqdn;
    }
    if (mode === "REGISTER_DOMAIN") {
      const holder = toDomainContact(contact);
      if (typeof holder === "string") {
        setError(holder);
        return;
      }
      payload.registrant_contact = holder;
    }
    setSubmitting(true);
    setError(null);
    try {
      const created = await api.createOrder(payload);
      setOrder(created);
      clearCheckoutDraft();
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo registrar el pedido.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleGoToPaySofia = async () => {
    if (!order) return;
    setPaying(true);
    setError(null);
    try {
      const statusRes = await api.payOrder(order.id);
      const checkoutUrl = statusRes.payment?.checkout_url;
      if (checkoutUrl) {
        window.location.href = checkoutUrl;
      } else {
        setError("PAY SOFIA no devolvió una URL de checkout activa.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al generar la orden en PAY SOFIA.");
    } finally {
      setPaying(false);
    }
  };

  const errorBox = error && (
    <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
      {error}
    </div>
  );

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <Navbar />
      <main className="mx-auto w-full max-w-2xl px-4 py-12">
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          {order ? (
            <div>
              <div className="flex items-center gap-3 text-emerald-700 mb-4">
                <CheckCircle2 className="h-7 w-7" />
                <h1 className="text-2xl font-bold text-slate-900">
                  Pedido registrado ({order.order_ref})
                </h1>
              </div>

              {errorBox}

              <div className="mt-4 rounded-xl bg-slate-50 border border-slate-200 p-4 space-y-2 text-sm">
                <div className="flex justify-between">
                  <span className="text-slate-500">Estado del pedido:</span>
                  <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-800">
                    {order.status}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">{SITE_LABEL[order.domain_mode]}:</span>
                  <span className="font-mono font-semibold">{order.subdomain_fqdn}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Total a pagar:</span>
                  <span className="font-bold text-slate-900">
                    {order.currency} {order.total_amount}
                  </span>
                </div>
              </div>

              <div className="mt-5 flex items-start gap-3 rounded-xl border border-indigo-200 bg-indigo-50 p-4 text-xs text-indigo-900">
                <ShieldCheck className="h-5 w-5 shrink-0 text-indigo-600" />
                <div>
                  <p className="font-semibold">Pago procesado oficialmente por PAY SOFIA</p>
                  <p className="mt-1">
                    Al hacer clic abajo serás redirigido al checkout seguro de PAY SOFIA. Una vez
                    confirmado el pago vía API, podrás elegir WordPress o subir tu sitio estático y configurar tu correo.
                  </p>
                  {order.domain_mode === "EXTERNAL_DOMAIN" && (
                    <p className="mt-2">
                      Después del pago verás en <strong>Mi Panel → Mis dominios</strong> los
                      servidores DNS que debes poner en el proveedor de tu dominio. La instalación
                      empieza en cuanto tu dominio apunte a ellos.
                    </p>
                  )}
                  {order.domain_mode === "REGISTER_DOMAIN" && (
                    <p className="mt-2">
                      Registramos el dominio a tu nombre en cuanto se confirme el pago y lo
                      configuramos solo; no tienes que tocar ningún DNS.
                    </p>
                  )}
                </div>
              </div>

              <div className="mt-6 flex flex-col sm:flex-row gap-3">
                <button
                  type="button"
                  onClick={handleGoToPaySofia}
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
                  Ir a Mis Pedidos
                </Link>
              </div>
            </div>
          ) : !draft ? (
            <div className="text-center py-6">
              <h1 className="text-xl font-bold text-slate-900">Aún no elegiste plan y dominio</h1>
              <p className="mt-2 text-sm text-slate-600">
                Elige un plan y dónde estará tu página: un subdominio .gon.pe, un dominio nuevo o
                el dominio que ya tienes.
              </p>
              <Link
                href="/"
                className="mt-5 inline-flex rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
              >
                Elegir plan y dominio
              </Link>
            </div>
          ) : (
            <form onSubmit={handleCreateOrder}>
              <h1 className="text-2xl font-bold text-slate-900">Resumen de tu pedido</h1>
              <p className="mt-1 text-sm text-slate-500">
                Confirma tu selección para generar el pedido y pasar al checkout de PAY SOFIA.
              </p>

              {errorBox}

              <div className="mt-6 rounded-xl border border-slate-200 bg-slate-50 p-5 space-y-3 text-sm">
                <div className="flex justify-between">
                  <span className="text-slate-500">Plan seleccionado</span>
                  <span className="font-semibold text-slate-900">
                    {draft.planName} · S/ {draft.planPrice}/mes
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">{SITE_LABEL[mode]}</span>
                  <span className="font-mono font-semibold text-indigo-700">
                    {draft.subdomainFqdn}
                    {mode === "REGISTER_DOMAIN" && (
                      <span className="ml-2 font-sans text-slate-900">S/ {draft.domainPricePen}</span>
                    )}
                  </span>
                </div>
                <div className="border-t border-slate-200 pt-3 flex justify-between text-base">
                  <span className="font-bold text-slate-900">
                    {mode === "REGISTER_DOMAIN" ? "Total hoy" : "Total mensual"}
                  </span>
                  <span className="font-extrabold text-indigo-600">
                    S/ {money(planPrice + domainPrice)} PEN
                  </span>
                </div>
              </div>

              {mode === "EXTERNAL_DOMAIN" && (
                <div className="mt-5 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
                  <Globe className="h-5 w-5 shrink-0 text-amber-600" />
                  <p>
                    Necesitas acceso al panel donde compraste <strong>{draft.subdomainFqdn}</strong>{" "}
                    (Namecheap, GoDaddy, Hostinger, etc.) para cambiar sus servidores DNS después
                    del pago. Si ese dominio ya tiene correo o una web funcionando, dejarán de
                    funcionar allá cuando hagas el cambio.
                  </p>
                </div>
              )}

              {mode === "REGISTER_DOMAIN" && (
                <div className="mt-6 space-y-4">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">Datos del titular del dominio</h2>
                    <p className="mt-1 text-sm text-slate-500">
                      El registro de dominios exige estos datos. Quedan ocultos al público con la
                      privacidad WHOIS incluida.
                    </p>
                  </div>
                  <DomainContactFields value={contact} onChange={setContact} />
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition"
              >
                <CreditCard className="h-4 w-4" />
                {submitting ? "Generando pedido..." : "Generar pedido y continuar al pago"}
              </button>
            </form>
          )}
        </div>
      </main>
    </div>
  );
}
