import type { BillingCycle, SiteDomainMode } from "@/types/api";

const CYCLE: Record<BillingCycle, { first: string; every: string }> = {
  MONTHLY: { first: "1er mes", every: "cada mes" },
  QUARTERLY: { first: "1er trimestre", every: "cada 3 meses" },
  SEMIANNUAL: { first: "1er semestre", every: "cada 6 meses" },
  ANNUAL: { first: "1er año", every: "cada año" },
};

const PER: Record<BillingCycle, string> = {
  MONTHLY: "/mes",
  QUARTERLY: "/trimestre",
  SEMIANNUAL: "/semestre",
  ANNUAL: "/año",
};

/** Short price suffix for a billing cycle, e.g. "/mes". */
export function perCycle(cycle?: BillingCycle): string {
  return PER[cycle ?? "MONTHLY"] ?? "/mes";
}

function money(value: number): string {
  return value.toFixed(2);
}

/** Price breakdown: what is paid today vs. what repeats (plan per cycle, domain per year). */
export function OrderBreakdown({
  planName,
  planPrice,
  billingCycle = "MONTHLY",
  mode,
  siteName,
  domainPrice,
}: {
  planName: string;
  planPrice: string;
  billingCycle?: BillingCycle;
  mode: SiteDomainMode;
  siteName: string;
  domainPrice?: string;
}) {
  const cycle = CYCLE[billingCycle] ?? CYCLE.MONTHLY;
  const planLabel = /^plan\b/i.test(planName.trim()) ? planName : `Plan ${planName}`;
  const plan = Number(planPrice);
  const domain = mode === "REGISTER_DOMAIN" ? Number(domainPrice ?? 0) : 0;

  return (
    <div className="space-y-3 text-sm">
      <div className="flex justify-between gap-3">
        <span className="text-slate-600">
          {planLabel} <span className="text-slate-400">({cycle.first})</span>
        </span>
        <span className="font-semibold text-slate-900">S/ {money(plan)}</span>
      </div>

      <div className="flex justify-between gap-3">
        <span className="text-slate-600">
          <span className="font-mono text-indigo-700">{siteName}</span>{" "}
          <span className="text-slate-400">
            {mode === "REGISTER_DOMAIN"
              ? "(dominio, 1 año)"
              : mode === "GONPE_SUBDOMAIN"
                ? "(dominio .gon.pe incluido)"
                : mode === "EXTERNAL_EMAIL"
                  ? "(tu dominio, solo correo)"
                  : "(tu dominio)"}
          </span>
        </span>
        <span className="font-semibold text-slate-900">
          {mode === "REGISTER_DOMAIN" ? `S/ ${money(domain)}` : "S/ 0.00"}
        </span>
      </div>

      <div className="flex justify-between gap-3 border-t border-slate-200 pt-3 text-base">
        <span className="font-bold text-slate-900">Pagas hoy</span>
        <span className="font-extrabold text-indigo-600">S/ {money(plan + domain)}</span>
      </div>

      <div className="rounded-lg bg-white/70 px-3 py-2 text-xs text-slate-600 ring-1 ring-slate-200">
        <p className="font-semibold text-slate-700">Después:</p>
        <ul className="mt-1 space-y-0.5">
          <li>
            {planLabel}: S/ {money(plan)} {cycle.every}.
          </li>
          {mode === "REGISTER_DOMAIN" && (
            <li>Dominio {siteName}: se renueva una vez al año (no cada mes).</li>
          )}
          {(mode === "EXTERNAL_DOMAIN" || mode === "EXTERNAL_EMAIL") && (
            <li>Tu dominio lo sigues renovando donde lo compraste.</li>
          )}
          {mode === "GONPE_SUBDOMAIN" && <li>El dominio .gon.pe no tiene costo adicional.</li>}
        </ul>
      </div>
    </div>
  );
}
