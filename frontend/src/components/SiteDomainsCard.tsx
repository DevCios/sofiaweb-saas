"use client";

import { useState } from "react";
import { CheckCircle2, Clock, Copy, RefreshCw } from "lucide-react";

import { api } from "@/lib/api";
import type { SiteDomain } from "@/types/api";

function formatDate(value: string | null): string {
  if (!value) return "";
  return new Date(value).toLocaleString("es-PE", { dateStyle: "short", timeStyle: "short" });
}

/** Domains (bought here or elsewhere) that host the customer's plans, with DNS status. */
export function SiteDomainsCard({
  sites,
  onUpdated,
}: {
  sites: SiteDomain[];
  onUpdated: (site: SiteDomain) => void;
}) {
  const [checking, setChecking] = useState<string | null>(null);
  const [message, setMessage] = useState<Record<string, string>>({});

  if (sites.length === 0) return null;

  const handleCheck = async (site: SiteDomain) => {
    setChecking(site.id);
    setMessage((m) => ({ ...m, [site.id]: "" }));
    try {
      const updated = await api.checkSiteDomain(site.id);
      onUpdated(updated);
      setMessage((m) => ({
        ...m,
        [site.id]: updated.delegation_verified_at
          ? "¡Listo! Tu dominio ya apunta a nosotros; la instalación empieza en unos minutos."
          : "Todavía no vemos el cambio. Puede tardar unas horas; lo revisamos automáticamente cada 5 minutos.",
      }));
    } catch (err) {
      setMessage((m) => ({
        ...m,
        [site.id]: err instanceof Error ? err.message : "No se pudo verificar ahora.",
      }));
    } finally {
      setChecking(null);
    }
  };

  return (
    <div className="mt-6 border-t border-slate-100 pt-6">
      <h3 className="text-base font-bold text-slate-900">Dominios conectados a tus planes</h3>
      <p className="mt-1 text-sm text-slate-500">
        Aquí ves si cada dominio ya apunta a nuestros servidores DNS, que es lo que necesitamos
        para instalar tu web, tu correo y el certificado SSL.
      </p>
      <ul className="mt-4 space-y-3">
        {sites.map((site) => {
          const verified = Boolean(site.delegation_verified_at);
          const registering =
            site.domain_mode === "REGISTER_DOMAIN" && site.registration_status !== "ACTIVE";
          return (
            <li key={site.id} className="rounded-xl border border-slate-200 p-4 text-sm">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="font-mono font-semibold text-indigo-700">{site.fqdn}</p>
                  <p className="text-xs text-slate-500">
                    {site.domain_mode === "REGISTER_DOMAIN"
                      ? "Comprado con tu plan"
                      : "Dominio que ya tenías"}
                  </p>
                </div>
                {verified ? (
                  <span className="inline-flex items-center gap-1 self-start rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800 sm:self-auto">
                    <CheckCircle2 className="h-3.5 w-3.5" /> DNS conectado
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 self-start rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800 sm:self-auto">
                    <Clock className="h-3.5 w-3.5" />
                    {registering ? "Registrando dominio" : "Esperando DNS"}
                  </span>
                )}
              </div>

              {!verified && registering && (
                <p className="mt-3 text-xs text-slate-600">
                  Estamos registrando tu dominio. Ya queda apuntando a nuestros servidores, no
                  tienes que hacer nada.
                </p>
              )}

              {!verified && !registering && site.domain_mode === "EXTERNAL_DOMAIN" && (
                <div className="mt-3 rounded-xl bg-slate-50 p-3 text-xs text-slate-700">
                  <p className="font-semibold text-slate-900">Qué hacer (una sola vez):</p>
                  <ol className="mt-1.5 list-decimal space-y-1 pl-4">
                    <li>
                      Entra al panel donde compraste <strong>{site.fqdn}</strong> (Namecheap,
                      GoDaddy, Hostinger…).
                    </li>
                    <li>
                      Busca <strong>Nameservers</strong> / <strong>Servidores DNS</strong> y elige
                      la opción personalizada (Custom DNS).
                    </li>
                    <li>Borra los que haya y pon exactamente estos:</li>
                  </ol>
                  <ul className="mt-2 space-y-1">
                    {site.expected_nameservers.map((ns) => (
                      <li key={ns} className="flex items-center gap-2">
                        <code className="rounded bg-white px-2 py-0.5 font-mono text-slate-900 ring-1 ring-slate-200">
                          {ns}
                        </code>
                        <button
                          type="button"
                          onClick={() => navigator.clipboard?.writeText(ns)}
                          className="text-slate-400 hover:text-indigo-600"
                          aria-label={`Copiar ${ns}`}
                        >
                          <Copy className="h-3.5 w-3.5" />
                        </button>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-slate-500">
                    El cambio puede tardar desde minutos hasta 24 horas. Lo revisamos solos cada 5
                    minutos y la instalación empieza en cuanto lo veamos.
                  </p>
                  {site.delegation_last_result && site.delegation_last_result !== "OK" && (
                    <p className="mt-2 text-slate-500">
                      Última revisión ({formatDate(site.delegation_checked_at)}):{" "}
                      {site.delegation_last_result}
                    </p>
                  )}
                  <button
                    type="button"
                    onClick={() => handleCheck(site)}
                    disabled={checking === site.id}
                    className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${checking === site.id ? "animate-spin" : ""}`} />
                    {checking === site.id ? "Verificando..." : "Ya lo cambié, verificar ahora"}
                  </button>
                </div>
              )}

              {message[site.id] && <p className="mt-2 text-xs text-indigo-700">{message[site.id]}</p>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
