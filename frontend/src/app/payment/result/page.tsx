"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  RefreshCw,
  XCircle,
} from "lucide-react";

import { Navbar } from "@/components/Navbar";
import { api } from "@/lib/api";
import type { OrderPaymentStatus } from "@/types/api";

function PaymentResultContent() {
  const searchParams = useSearchParams();
  const orderId = searchParams.get("order_id");

  const [statusData, setStatusData] = useState<OrderPaymentStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [retrying, setRetrying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const verifyStatus = useCallback(async () => {
    if (!orderId) {
      setError("No se proporcionó un identificador de pedido.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      // Server-to-server verification against GET /v1/payment-orders/{id}
      const res = await api.verifyOrderPaymentStatus(orderId);
      setStatusData(res);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo verificar el estado del pago con PAY SOFIA."
      );
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useEffect(() => {
    verifyStatus();
  }, [verifyStatus]);

  const handleRetryPayment = async () => {
    if (!orderId) return;
    setRetrying(true);
    setError(null);
    try {
      const res = await api.retryOrderPayment(orderId);
      const url = res.payment?.checkout_url;
      if (url) {
        window.location.href = url;
      } else {
        setStatusData(res);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo generar un nuevo intento.");
    } finally {
      setRetrying(false);
    }
  };

  const providerStatus = statusData?.payment?.provider_status;

  return (
    <main className="mx-auto w-full max-w-xl px-4 py-12">
      <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
          Verificación oficial vía PAY SOFIA
        </p>

        {loading ? (
          <div className="py-10 text-center">
            <RefreshCw className="mx-auto h-8 w-8 animate-spin text-indigo-600" />
            <p className="mt-3 text-sm font-medium text-slate-700">
              Consultando confirmación financiera en PAY SOFIA...
            </p>
            <p className="mt-1 text-xs text-slate-500">
              La redirección del navegador nunca activa servicios sin verificación en servidor.
            </p>
          </div>
        ) : error ? (
          <div className="mt-4 space-y-4">
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              {error}
            </div>
            <div className="flex gap-3">
              <button
                type="button"
                onClick={verifyStatus}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
              >
                Reintentar verificación
              </button>
              <Link
                href="/dashboard"
                className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700"
              >
                Ir a Mi Panel
              </Link>
            </div>
          </div>
        ) : statusData ? (
          <div className="mt-4 space-y-5">
            {providerStatus === "approved" && statusData.wizard_enabled ? (
              <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
                <CheckCircle2 className="h-6 w-6 text-emerald-600 shrink-0 mt-0.5" />
                <div>
                  <h1 className="text-lg font-bold text-emerald-950">
                    ¡Pago aprobado y confirmado!
                  </h1>
                  <p className="mt-1 text-sm text-emerald-800">
                    Tu subdominio <strong className="font-mono">{statusData.subdomain_fqdn}</strong>{" "}
                    ha sido asegurado. Ahora puedes configurar tu WordPress y buzones de correo en
                    el Wizard (Fase 3).
                  </p>
                </div>
              </div>
            ) : providerStatus === "approved" && statusData.order_type === "DOMAIN" ? (
              <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
                <CheckCircle2 className="h-6 w-6 text-emerald-600 shrink-0 mt-0.5" />
                <div>
                  <h1 className="text-lg font-bold text-emerald-950">¡Pago aprobado!</h1>
                  <p className="mt-1 text-sm text-emerald-800">
                    Estamos registrando tu dominio{" "}
                    <strong className="font-mono">{statusData.subdomain_fqdn}</strong> a tu nombre.
                    En unos minutos aparecerá como activo en Mi Panel → Mis dominios. Revisa tu
                    correo: el registrador puede pedirte verificar los datos del titular.
                  </p>
                </div>
              </div>
            ) : providerStatus === "pending" ? (
              <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4">
                <Clock className="h-6 w-6 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <h1 className="text-lg font-bold text-amber-950">Pago pendiente de confirmación</h1>
                  <p className="mt-1 text-sm text-amber-800">
                    Tu pago aún figura como <code>pending</code> en PAY SOFIA (por ejemplo,
                    PagoEfectivo o validación bancaria en curso). No habilitaremos la configuración
                    hasta recibir confirmación <code>approved</code>.
                  </p>
                </div>
              </div>
            ) : providerStatus === "rejected" ? (
              <div className="flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4">
                <XCircle className="h-6 w-6 text-rose-600 shrink-0 mt-0.5" />
                <div>
                  <h1 className="text-lg font-bold text-rose-950">Intento de pago rechazado</h1>
                  <p className="mt-1 text-sm text-rose-800">
                    Tu pedido <strong>{statusData.order_ref}</strong> sigue vigente. Puedes
                    reintentar el pago con otro medio sin duplicar tu pedido.
                  </p>
                </div>
              </div>
            ) : (
              <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                <AlertTriangle className="h-6 w-6 text-slate-600 shrink-0 mt-0.5" />
                <div>
                  <h1 className="text-lg font-bold text-slate-900">
                    Estado del pago: {providerStatus || statusData.order_status}
                  </h1>
                  <p className="mt-1 text-sm text-slate-600">
                    Pedido {statusData.order_ref} en estado {statusData.order_status}.
                  </p>
                </div>
              </div>
            )}

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs space-y-2">
              <div className="flex justify-between">
                <span className="text-slate-500">Referencia pedido</span>
                <span className="font-mono font-semibold">{statusData.order_ref}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Estado GON.PE</span>
                <span className="font-semibold">{statusData.order_status}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Estado PAY SOFIA</span>
                <span className="font-mono font-semibold">{providerStatus || "-"}</span>
              </div>
              {statusData.payment && (
                <div className="flex justify-between">
                  <span className="text-slate-500">Importe</span>
                  <span className="font-semibold">
                    {statusData.payment.currency} {statusData.payment.amount}
                  </span>
                </div>
              )}
            </div>

            <div className="flex flex-wrap gap-3">
              {statusData.wizard_enabled && (
                <Link
                  href={`/wizard/${statusData.order_id}`}
                  className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 transition"
                >
                  Configurar mi servicio ahora
                </Link>
              )}
              {statusData.can_retry && (
                <button
                  type="button"
                  onClick={handleRetryPayment}
                  disabled={retrying}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <ExternalLink className="h-4 w-4" />
                  {retrying ? "Generando nuevo intento..." : "Reintentar pago en PAY SOFIA"}
                </button>
              )}
              {providerStatus === "pending" && (
                <button
                  type="button"
                  onClick={verifyStatus}
                  className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
                >
                  <RefreshCw className="h-4 w-4" />
                  Volver a verificar
                </button>
              )}
              <Link
                href="/dashboard"
                className="inline-flex items-center rounded-xl border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Ir a Mi Panel
              </Link>
            </div>
          </div>
        ) : null}
      </div>
    </main>
  );
}

export default function PaymentResultPage() {
  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <Navbar />
      <Suspense
        fallback={
          <div className="mx-auto max-w-xl px-4 py-16 text-center text-sm text-slate-500">
            Verificando estado del pago...
          </div>
        }
      >
        <PaymentResultContent />
      </Suspense>
    </div>
  );
}
