"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  CreditCard,
  ExternalLink,
  Globe,
  HelpCircle,
  Home,
  Layers,
  Link2,
  Mail,
  Receipt,
  RefreshCw,
  Server,
  Settings,
  XCircle,
} from "lucide-react";

import { useBranding } from "@/components/BrandingProvider";
import { Navbar } from "@/components/Navbar";
import { ProvisioningProgressCard } from "@/components/ProvisioningProgressCard";
import { SiteDomainsCard } from "@/components/SiteDomainsCard";
import { api, getStoredUser } from "@/lib/api";
import type {
  CustomerDomain,
  CustomerServicesOverview,
  DomainStatus,
  MySubdomainsResponse,
  Order,
  Payment,
  SiteDomain,
  UserOut,
} from "@/types/api";

type TabKey =
  | "inicio"
  | "servicios"
  | "web"
  | "correos"
  | "dominios"
  | "subdominios"
  | "pedidos"
  | "pagos"
  | "suscripciones"
  | "configuracion"
  | "soporte";

const MENU: { key: TabKey; label: string; icon: typeof Home }[] = [
  { key: "inicio", label: "Inicio", icon: Home },
  { key: "servicios", label: "Mis servicios", icon: Layers },
  { key: "web", label: "Mis páginas web", icon: Server },
  { key: "correos", label: "Mis correos", icon: Mail },
  { key: "dominios", label: "Mis dominios", icon: Link2 },
  { key: "subdominios", label: "Mis subdominios", icon: Globe },
  { key: "pedidos", label: "Mis pedidos", icon: Receipt },
  { key: "pagos", label: "Pagos", icon: CreditCard },
  { key: "suscripciones", label: "Suscripciones", icon: RefreshCw },
  { key: "configuracion", label: "Configuración", icon: Settings },
  { key: "soporte", label: "Soporte", icon: HelpCircle },
];

const DOMAIN_STATUS: Record<DomainStatus, { label: string; className: string; hint: string }> = {
  PENDING_PAYMENT: {
    label: "Pendiente de pago",
    className: "bg-amber-100 text-amber-800",
    hint: "Completa el pago desde Mis pedidos.",
  },
  PAID: {
    label: "Pagado",
    className: "bg-indigo-100 text-indigo-800",
    hint: "Pago confirmado; el registro empieza en unos minutos.",
  },
  REGISTERING: {
    label: "Registrando",
    className: "bg-indigo-100 text-indigo-800",
    hint: "Estamos registrando tu dominio.",
  },
  ACTIVE: { label: "Activo", className: "bg-emerald-100 text-emerald-800", hint: "" },
  FAILED: {
    label: "Requiere atención",
    className: "bg-rose-100 text-rose-800",
    hint: "No se pudo registrar; soporte te contactará para la devolución.",
  },
  CANCELLED: { label: "Cancelado", className: "bg-slate-100 text-slate-600", hint: "" },
  EXPIRED: { label: "Vencido", className: "bg-slate-100 text-slate-600", hint: "" },
};

export default function ClientDashboardPage() {
  const { branding } = useBranding();
  const router = useRouter();
  const [tab, setTab] = useState<TabKey>("inicio");
  const [user, setUser] = useState<UserOut | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [payments, setPayments] = useState<Payment[]>([]);
  const [domains, setDomains] = useState<CustomerDomain[]>([]);
  const [siteDomains, setSiteDomains] = useState<SiteDomain[]>([]);
  const [services, setServices] = useState<CustomerServicesOverview>({
    hosting_services: [],
    email_services: [],
    provisioning_jobs: [],
  });
  const [mailboxPasswords, setMailboxPasswords] = useState<Record<string, string>>({});
  const [subData, setSubData] = useState<MySubdomainsResponse>({
    subdomains: [],
    active_reservations: [],
  });
  const [loading, setLoading] = useState(true);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  // Profile form state
  const [businessName, setBusinessName] = useState("");
  const [phone, setPhone] = useState("");
  const [documentType, setDocumentType] = useState("RUC");
  const [documentNumber, setDocumentNumber] = useState("");
  const [address, setAddress] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);

  const loadData = async () => {
    try {
      const [me, myOrders, mySubs, myPays, mySvcs, myDomains, mySites] = await Promise.all([
        api.me(),
        api.myOrders().catch(() => [] as Order[]),
        api.mySubdomains().catch(() => ({ subdomains: [], active_reservations: [] })),
        api.myPayments().catch(() => [] as Payment[]),
        api.myServices().catch(() => ({
          hosting_services: [],
          email_services: [],
          provisioning_jobs: [],
        })),
        api.myDomains().catch(() => [] as CustomerDomain[]),
        api.mySiteDomains().catch(() => [] as SiteDomain[]),
      ]);
      setUser(me);
      setDomains(myDomains);
      setSiteDomains(mySites);
      setOrders(myOrders);
      setSubData(mySubs);
      setPayments(myPays);
      setServices(mySvcs);
      if (me.customer) {
        setBusinessName(me.customer.business_name || "");
        setPhone(me.customer.phone || "");
        setDocumentType(me.customer.document_type || "RUC");
        setDocumentNumber(me.customer.document_number || "");
        setAddress(me.customer.address || "");
      }
    } catch {
      router.replace("/login");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!getStoredUser()) {
      router.replace("/login");
      return;
    }
    loadData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Full domains (minegocio.com) are listed under Mis dominios.
  const gonpeSubdomains = subData.subdomains.filter(
    (s) => !s.domain_mode || s.domain_mode === "GONPE_SUBDOMAIN"
  );

  // Orders whose own domain does not point at our nameservers yet: their job waits (hours, not seconds).
  const ordersWaitingDns = new Set(
    siteDomains
      .filter((s) => !s.delegation_verified_at && s.order_id)
      .map((s) => s.order_id as string)
  );

  const hasActiveProvisioning =
    services.provisioning_jobs.some(
      (j) =>
        (j.status === "RUNNING" || j.status === "RETRYING" || j.status === "QUEUED") &&
        !(j.status === "QUEUED" && ordersWaitingDns.has(j.order_id))
    ) || domains.some((d) => d.status === "PAID" || d.status === "REGISTERING");

  useEffect(() => {
    if (!hasActiveProvisioning) return;
    const timer = setInterval(() => {
      loadData();
    }, 5000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasActiveProvisioning]);

  const handleCancelOrder = async (orderId: string) => {
    setStatusMessage(null);
    try {
      await api.cancelOrderPayment(orderId);
      setStatusMessage("Pedido cancelado y reserva de subdominio liberada.");
      await loadData();
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "No se pudo cancelar el pedido.");
    }
  };

  const handlePayOrder = async (orderId: string) => {
    setStatusMessage(null);
    try {
      const res = await api.payOrder(orderId);
      if (res.payment?.checkout_url) {
        window.location.href = res.payment.checkout_url;
      } else {
        setStatusMessage("No se obtuvo URL de pago de PAY SOFIA.");
      }
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Error al iniciar pago con PAY SOFIA.");
    }
  };

  const handleChangeMailboxPassword = async (mailboxId: string) => {
    const pw = (mailboxPasswords[mailboxId] || "").trim();
    if (pw.length < 10) {
      setStatusMessage("La nueva contraseña debe tener al menos 10 caracteres (Mayús, minús y número).");
      return;
    }
    setStatusMessage(null);
    try {
      const res = await api.changeMailboxPassword(mailboxId, pw);
      setMailboxPasswords((prev) => ({ ...prev, [mailboxId]: "" }));
      setStatusMessage(`Contraseña actualizada correctamente para ${res.email_address}.`);
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "No se pudo actualizar la contraseña.");
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingProfile(true);
    setStatusMessage(null);
    try {
      await api.updateProfile({
        business_name: businessName || undefined,
        phone: phone || undefined,
        document_type: documentType || undefined,
        document_number: documentNumber || undefined,
        address: address || undefined,
      });
      setStatusMessage("Datos de perfil actualizados correctamente.");
      await loadData();
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Error al actualizar perfil.");
    } finally {
      setSavingProfile(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50">
        <Navbar />
        <div className="mx-auto max-w-7xl px-4 py-16 text-center text-sm text-slate-500">
          Cargando panel del cliente...
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <Navbar />
      <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-8 sm:px-6 lg:flex-row lg:px-8">
        {/* Sidebar */}
        <aside className="w-full shrink-0 lg:w-64">
          <div className="rounded-2xl border border-slate-200 bg-white p-3 shadow-sm">
            <div className="px-3 py-2.5 border-b border-slate-100 mb-2">
              <p className="text-sm font-bold text-slate-900 truncate">{user?.full_name}</p>
              <p className="text-xs text-slate-500 truncate">{user?.email}</p>
              {user?.customer && (
                <span className="mt-1 inline-block rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-600">
                  {user.customer.customer_ref}
                </span>
              )}
            </div>
            <nav className="space-y-1">
              {MENU.map((item) => {
                const Icon = item.icon;
                const active = tab === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setTab(item.key)}
                    className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm font-medium transition ${
                      active
                        ? "bg-indigo-50 text-indigo-700"
                        : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    {item.label}
                  </button>
                );
              })}
            </nav>
          </div>
        </aside>

        {/* Main content */}
        <main className="flex-1 space-y-6">
          {statusMessage && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-900">
              {statusMessage}
            </div>
          )}

          {tab === "inicio" && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h1 className="text-2xl font-bold text-slate-900">Panel del Cliente</h1>
                  <p className="text-sm text-slate-500">
                    Administra tus subdominios gon.pe, sitios WordPress y correos desde un solo lugar.
                  </p>
                </div>
                <Link
                  href="/#subdominio"
                  className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 transition"
                >
                  + Contratar nuevo subdominio
                </Link>
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div className="rounded-2xl border border-slate-200 bg-white p-5">
                  <p className="text-xs font-semibold uppercase text-slate-500">Pedidos</p>
                  <p className="mt-2 text-3xl font-extrabold text-slate-900">{orders.length}</p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-5">
                  <p className="text-xs font-semibold uppercase text-slate-500">
                    Subdominios activos
                  </p>
                  <p className="mt-2 text-3xl font-extrabold text-slate-900">
                    {gonpeSubdomains.length}
                  </p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-5">
                  <p className="text-xs font-semibold uppercase text-slate-500">
                    Reservas temporales
                  </p>
                  <p className="mt-2 text-3xl font-extrabold text-indigo-600">
                    {subData.active_reservations.length}
                  </p>
                </div>
              </div>

              {services.provisioning_jobs
                .filter((j) => j.status !== "COMPLETED")
                .map((job) => {
                  const ord = orders.find((o) => o.id === job.order_id);
                  return (
                    <ProvisioningProgressCard
                      key={job.id}
                      job={job}
                      subdomainFqdn={ord?.subdomain_fqdn}
                      waitingForDns={ordersWaitingDns.has(job.order_id)}
                    />
                  );
                })}
            </div>
          )}

          {tab === "pedidos" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900 mb-4">Mis pedidos</h2>
              {orders.length === 0 ? (
                <p className="text-sm text-slate-500">Aún no tienes pedidos registrados.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-3 pr-4">Referencia</th>
                        <th className="py-3 pr-4">Dominio</th>
                        <th className="py-3 pr-4">Plan</th>
                        <th className="py-3 pr-4">Monto</th>
                        <th className="py-3 pr-4">Estado</th>
                        <th className="py-3">Acción</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {orders.map((ord) => (
                        <tr key={ord.id}>
                          <td className="py-3 pr-4 font-mono text-xs font-semibold">
                            {ord.order_ref}
                          </td>
                          <td className="py-3 pr-4 font-mono text-xs text-indigo-700">
                            {ord.subdomain_fqdn}
                          </td>
                          <td className="py-3 pr-4">{ord.items[0]?.plan_name || "-"}</td>
                          <td className="py-3 pr-4 font-semibold">
                            {ord.currency} {ord.total_amount}
                          </td>
                          <td className="py-3 pr-4">
                            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
                              {ord.status}
                            </span>
                          </td>
                          <td className="py-3">
                            {ord.status === "PENDING_PAYMENT" && (
                              <div className="flex flex-wrap gap-2">
                                <button
                                  type="button"
                                  onClick={() => handlePayOrder(ord.id)}
                                  className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-indigo-700"
                                >
                                  Pagar
                                </button>
                                <Link
                                  href={`/payment/result?order_id=${ord.id}`}
                                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                                >
                                  Verificar
                                </Link>
                                <button
                                  type="button"
                                  onClick={() => handleCancelOrder(ord.id)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                                >
                                  <XCircle className="h-3.5 w-3.5" />
                                  Cancelar
                                </button>
                              </div>
                            )}
                            {ord.order_type !== "DOMAIN" &&
                              (ord.status === "PAID" || ord.status === "CONFIGURING") && (
                              <Link
                                href={`/wizard/${ord.id}`}
                                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                              >
                                {ord.status === "CONFIGURING"
                                  ? "Retomar configuración"
                                  : "Configurar servicio"}
                              </Link>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {tab === "dominios" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-lg font-bold text-slate-900">Dominios registrados con nosotros</h2>
                <Link
                  href="/dominios"
                  className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 transition"
                >
                  + Comprar dominio
                </Link>
              </div>
              {domains.length === 0 ? (
                <p className="text-sm text-slate-500">
                  Aún no tienes dominios registrados con nosotros. Busca uno y regístralo a tu nombre.
                </p>
              ) : (
                <ul className="space-y-2">
                  {domains.map((d) => {
                    const st = DOMAIN_STATUS[d.status];
                    return (
                      <li
                        key={d.id}
                        className="flex flex-col gap-2 rounded-xl border border-slate-200 px-4 py-3 text-sm sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div>
                          <p className="font-mono font-semibold text-indigo-700">{d.domain_name}</p>
                          <p className="text-xs text-slate-500">
                            {d.expires_at
                              ? `Vence el ${new Date(d.expires_at).toLocaleDateString("es-PE", { timeZone: "UTC" })}`
                              : st.hint}
                          </p>
                        </div>
                        <span
                          className={`self-start rounded-full px-2.5 py-0.5 text-xs font-semibold sm:self-auto ${st.className}`}
                        >
                          {st.label}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}
              <SiteDomainsCard
                sites={siteDomains}
                onUpdated={(updated) =>
                  setSiteDomains((prev) => prev.map((s) => (s.id === updated.id ? updated : s)))
                }
              />
            </div>
          )}

          {tab === "subdominios" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-6">
              <div>
                <h2 className="text-lg font-bold text-slate-900 mb-2">Subdominios registrados</h2>
                {gonpeSubdomains.length === 0 ? (
                  <p className="text-sm text-slate-500">
                    Tus subdominios se activarán automáticamente tras confirmar el pago y completar
                    el wizard.
                  </p>
                ) : (
                  <ul className="space-y-2">
                    {gonpeSubdomains.map((s) => (
                      <li
                        key={s.id}
                        className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 text-sm"
                      >
                        <span className="font-mono font-semibold text-indigo-700">{s.fqdn}</span>
                        <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                          {s.status}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <h3 className="text-sm font-bold text-slate-800 mb-2">
                  Reservas temporales activas
                </h3>
                {subData.active_reservations.length === 0 ? (
                  <p className="text-xs text-slate-500">No tienes reservas temporales vigentes.</p>
                ) : (
                  <ul className="space-y-2">
                    {subData.active_reservations.map((r) => (
                      <li
                        key={r.id}
                        className="flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs"
                      >
                        <span className="font-mono font-semibold text-amber-900">{r.fqdn}</span>
                        <span className="text-amber-800">
                          Expira: {new Date(r.expires_at).toLocaleString("es-PE")}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {tab === "configuracion" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900 mb-4">Datos del cliente</h2>
              <form onSubmit={handleSaveProfile} className="grid gap-4 sm:grid-cols-2 max-w-2xl">
                <div className="sm:col-span-2">
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Nombre comercial / Razón social
                  </label>
                  <input
                    type="text"
                    value={businessName}
                    onChange={(e) => setBusinessName(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Tipo de documento
                  </label>
                  <select
                    value={documentType}
                    onChange={(e) => setDocumentType(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  >
                    <option value="RUC">RUC</option>
                    <option value="DNI">DNI</option>
                    <option value="CE">CE</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Número de documento
                  </label>
                  <input
                    type="text"
                    value={documentNumber}
                    onChange={(e) => setDocumentNumber(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Teléfono
                  </label>
                  <input
                    type="text"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Dirección
                  </label>
                  <input
                    type="text"
                    value={address}
                    onChange={(e) => setAddress(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <button
                    type="submit"
                    disabled={savingProfile}
                    className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    {savingProfile ? "Guardando..." : "Guardar cambios"}
                  </button>
                </div>
              </form>
            </div>
          )}

          {tab === "pagos" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900 mb-4">Historial de pagos (PAY SOFIA)</h2>
              {payments.length === 0 ? (
                <p className="text-sm text-slate-500">Aún no tienes órdenes de pago registradas.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-2 pr-4">Orden</th>
                        <th className="py-2 pr-4">ID PAY SOFIA</th>
                        <th className="py-2 pr-4">Monto</th>
                        <th className="py-2 pr-4">Reembolsado</th>
                        <th className="py-2 pr-4">Estado</th>
                        <th className="py-2">Acción</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {payments.map((p) => (
                        <tr key={p.id}>
                          <td className="py-3 pr-4 font-mono text-xs">{p.consumer_order_ref}</td>
                          <td className="py-3 pr-4 font-mono text-xs text-slate-600">
                            {p.pay_sofia_order_id || "-"}
                          </td>
                          <td className="py-3 pr-4 font-semibold">
                            {p.currency} {p.amount}
                          </td>
                          <td className="py-3 pr-4 text-slate-600">
                            {p.currency} {p.amount_refunded}
                          </td>
                          <td className="py-3 pr-4">
                            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold">
                              {p.provider_status}
                            </span>
                          </td>
                          <td className="py-3">
                            <Link
                              href={`/payment/result?order_id=${p.order_id}`}
                              className="text-xs font-semibold text-indigo-600 hover:underline"
                            >
                              Verificar estado
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {tab === "servicios" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">
                    Estado de Aprovisionamiento y Servicios
                  </h2>
                  <p className="text-xs text-slate-500">
                    Sigue paso a paso la instalación automática de tu subdominio, sitio web y correo empresarial.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => loadData()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Actualizar estado
                </button>
              </div>
              {services.provisioning_jobs.length === 0 ? (
                <p className="text-sm text-slate-500">
                  Aún no tienes trabajos de aprovisionamiento iniciados.
                </p>
              ) : (
                <div className="space-y-4">
                  {services.provisioning_jobs.map((job) => {
                    const ord = orders.find((o) => o.id === job.order_id);
                    return (
                      <ProvisioningProgressCard
                        key={job.id}
                        job={job}
                        subdomainFqdn={ord?.subdomain_fqdn}
                        waitingForDns={ordersWaitingDns.has(job.order_id)}
                      />
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {tab === "web" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
              <h2 className="text-lg font-bold text-slate-900">Mis sitios web</h2>
              {services.hosting_services.length === 0 ? (
                <p className="text-sm text-slate-500">Todavía no tienes sitios web aprovisionados.</p>
              ) : (
                <div className="grid gap-4 sm:grid-cols-2">
                  {services.hosting_services.map((hs) => (
                    <div key={hs.id} className="rounded-xl border border-slate-200 p-4 space-y-3 text-sm">
                      <div className="flex items-center justify-between">
                        <a
                          href={`https://${hs.subdomain_fqdn}`}
                          target="_blank"
                          rel="noreferrer"
                          className="font-mono font-bold text-indigo-700 hover:underline"
                        >
                          {hs.subdomain_fqdn}
                        </a>
                        <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                          {hs.status}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600">
                        Modalidad: <strong>{hs.site_mode === "STATIC" ? "Sitio estático propio" : "WordPress"}</strong>
                        {hs.site_mode !== "STATIC" && (
                          <>
                            {" "}• Sitio: <strong>{hs.wp_site_title || "-"}</strong> • Plantilla:{" "}
                            <code>{hs.wp_theme || "-"}</code>
                          </>
                        )}
                      </p>
                      {hs.site_mode !== "STATIC" && hs.wp_admin_user && (
                        <p className="text-xs text-slate-600">
                          Usuario administrador WordPress: <code className="font-mono font-semibold text-slate-900">{hs.wp_admin_user}</code>
                        </p>
                      )}
                      <p className="text-xs text-slate-600">
                        SSL: <strong>{hs.ssl_status}</strong> • Disco: {hs.disk_used_mb} /{" "}
                        {hs.disk_quota_mb} MB
                      </p>
                      <div className="flex flex-wrap gap-2 pt-1">
                        <a
                          href={`https://${hs.subdomain_fqdn}`}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                        >
                          Abrir sitio
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                        {hs.site_mode !== "STATIC" && (
                          <a
                            href={`https://${hs.subdomain_fqdn}/wp-admin`}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                          >
                            Ingresar a wp-admin
                            <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "correos" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">Mis correos empresariales</h2>
                  <p className="text-xs text-slate-500">
                    Accede desde Webmail o configura tus buzones en Outlook, Gmail o tu celular.
                  </p>
                </div>
                <a
                  href="https://mail.gon.pe/webmail"
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  Abrir Webmail (mail.gon.pe)
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>

              <div className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs sm:grid-cols-2">
                <div>
                  <p className="font-bold text-slate-800">Correo entrante (IMAP)</p>
                  <p className="mt-1 font-mono text-slate-600">
                    Servidor: <strong>mail.gon.pe</strong> • Puerto: <strong>993</strong> (SSL/TLS)
                  </p>
                </div>
                <div>
                  <p className="font-bold text-slate-800">Correo saliente (SMTP)</p>
                  <p className="mt-1 font-mono text-slate-600">
                    Servidor: <strong>mail.gon.pe</strong> • Puerto: <strong>587</strong> (STARTTLS)
                  </p>
                </div>
              </div>
              {services.email_services.length === 0 ? (
                <p className="text-sm text-slate-500">No tienes dominios de correo aprovisionados todavía.</p>
              ) : (
                services.email_services.map((es) => (
                  <div key={es.id} className="rounded-xl border border-slate-200 p-4 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="font-mono font-bold text-slate-900">@{es.domain_name}</p>
                        <p className="text-xs text-slate-500">
                          Límites: {es.hourly_send_limit}/h · {es.daily_send_limit}/día • Reputación:{" "}
                          {es.reputation_status}
                        </p>
                      </div>
                      <div className="flex gap-1.5 text-[11px] font-semibold">
                        <span className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-700">
                          SPF {es.spf_verified ? "✓" : "…"}
                        </span>
                        <span className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-700">
                          DKIM {es.dkim_verified ? "✓" : "…"}
                        </span>
                        <span className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-700">
                          DMARC {es.dmarc_verified ? "✓" : "…"}
                        </span>
                      </div>
                    </div>

                    <div className="space-y-2">
                      {es.mailboxes.map((mb) => (
                        <div
                          key={mb.id}
                          className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs"
                        >
                          <div>
                            <p className="font-mono font-semibold text-slate-900">
                              {mb.email_address}
                            </p>
                            <p className="text-slate-500">
                              {mb.used_mb} / {mb.quota_mb} MB • Estado: {mb.status}
                            </p>
                          </div>
                          <div className="flex gap-2">
                            <input
                              type="password"
                              placeholder="Nueva contraseña (mín. 10)"
                              value={mailboxPasswords[mb.id] || ""}
                              onChange={(e) =>
                                setMailboxPasswords((prev) => ({
                                  ...prev,
                                  [mb.id]: e.target.value,
                                }))
                              }
                              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs"
                            />
                            <button
                              type="button"
                              onClick={() => handleChangeMailboxPassword(mb.id)}
                              className="rounded-lg bg-slate-900 px-3 py-1 text-xs font-semibold text-white hover:bg-slate-800"
                            >
                              Cambiar clave
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "suscripciones" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Mis suscripciones</h2>
                <p className="text-xs text-slate-500">
                  Consulta la vigencia, ciclo de facturación y estado de cada plan contratado.
                </p>
              </div>
              {!services.subscriptions || services.subscriptions.length === 0 ? (
                <p className="text-sm text-slate-500">
                  Aún no tienes suscripciones activas. Se activan automáticamente al completar el aprovisionamiento de tu pedido.
                </p>
              ) : (
                <div className="space-y-3">
                  {services.subscriptions.map((sub) => (
                    <div
                      key={sub.id}
                      className="flex flex-col gap-2 rounded-xl border border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between text-sm"
                    >
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-bold text-slate-900">{sub.plan_name}</span>
                          <span className="font-mono text-xs text-indigo-700">{sub.subdomain_fqdn}</span>
                        </div>
                        <p className="text-xs text-slate-500">
                          PEN {sub.price_pen} • Ciclo: {sub.billing_cycle}
                          {sub.current_period_end && (
                            <>
                              {" "}• Vigente hasta:{" "}
                              <strong>
                                {new Date(sub.current_period_end).toLocaleDateString("es-PE")}
                              </strong>
                            </>
                          )}
                        </p>
                      </div>
                      <span
                        className={`self-start sm:self-center rounded-full px-3 py-1 text-xs font-semibold ${
                          sub.status === "ACTIVE"
                            ? "bg-emerald-100 text-emerald-800"
                            : sub.status === "PAST_DUE" || sub.status === "SUSPENDED"
                              ? "bg-amber-100 text-amber-800"
                              : "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {sub.status}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "soporte" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-6">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Centro de Soporte {branding.brand_name}</h2>
                <p className="text-xs text-slate-500">
                  ¿Necesitas ayuda con tu subdominio, WordPress o correos? Escríbenos directamente.
                </p>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="rounded-xl border border-slate-200 p-4 space-y-2">
                  <p className="text-sm font-bold text-slate-900">Correo de soporte técnico</p>
                  <p className="text-xs text-slate-600">
                    Indica tu subdominio y número de pedido para atenderte más rápido.
                  </p>
                  <a
                    href={`mailto:${branding.support_email || "soporte@gon.pe"}`}
                    className="inline-flex items-center gap-1.5 text-sm font-semibold text-indigo-600 hover:underline"
                  >
                    <Mail className="h-4 w-4" />
                    {branding.support_email || "soporte@gon.pe"}
                  </a>
                </div>

                {branding.support_url && (
                  <div className="rounded-xl border border-slate-200 p-4 space-y-2">
                    <p className="text-sm font-bold text-slate-900">Canal directo / Mesa de ayuda</p>
                    <p className="text-xs text-slate-600">
                      Atención en línea para consultas comerciales y técnicas.
                    </p>
                    <a
                      href={branding.support_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 text-sm font-semibold text-indigo-600 hover:underline"
                    >
                      Abrir canal de soporte
                      <ExternalLink className="h-4 w-4" />
                    </a>
                  </div>
                )}
              </div>

              <div className="space-y-3 border-t border-slate-100 pt-4 text-xs text-slate-600">
                <p className="text-sm font-bold text-slate-900">Preguntas frecuentes</p>
                <div className="rounded-xl bg-slate-50 p-3.5 space-y-1">
                  <p className="font-semibold text-slate-800">¿Cuánto demora en activarse mi sitio nuevo?</p>
                  <p>
                    Entre 2 y 5 minutos. La propagación DNS y la emisión automática del certificado SSL HTTPS pueden tomar unos minutos.
                  </p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3.5 space-y-1">
                  <p className="font-semibold text-slate-800">¿Cómo configuro mi correo corporativo en Outlook o el celular?</p>
                  <p>
                    Usa tu dirección completa como usuario, servidor <code>mail.gon.pe</code>, IMAP puerto <strong>993 (SSL/TLS)</strong> y SMTP puerto <strong>587 (STARTTLS)</strong>.
                  </p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3.5 space-y-1">
                  <p className="font-semibold text-slate-800">¿Puedo instalar mis propios plugins en WordPress?</p>
                  <p>
                    Sí. Los plugins base de caché y seguridad se actualizan automáticamente para tu tranquilidad, y puedes instalar o gestionar tus propios plugins desde <code>/wp-admin</code>.
                  </p>
                </div>
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
