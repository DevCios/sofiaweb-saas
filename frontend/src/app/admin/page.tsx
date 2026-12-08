"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Activity,
  Blocks,
  CreditCard,
  Database,
  LockKeyhole,
  FileText,
  LayoutDashboard,
  Package,
  Palette,
  Play,
  Receipt,
  RefreshCw,
  RotateCcw,
  Save,
  Server,
  Trash2,
  UploadCloud,
  Users,
  Wrench,
} from "lucide-react";

import { Navbar } from "@/components/Navbar";
import { useBranding } from "@/components/BrandingProvider";
import { BrandingSettings } from "@/components/admin/BrandingSettings";
import { api, getStoredUser } from "@/lib/api";
import type {
  AdminCustomer,
  AdminDashboard,
  AuditLogItem,
  BackupItem,
  Order,
  Payment,
  Plan,
  PlanFeature,
  ProvisioningJob,
  ServerItem,
  WpComponentType,
  WpReleaseChannel,
  WpReleasesOverview,
  WpTenantItem,
} from "@/types/api";

type AdminTab =
  | "resumen"
  | "planes"
  | "clientes"
  | "pedidos"
  | "pagos"
  | "aprovisionamiento"
  | "wordpress"
  | "infra"
  | "backups"
  | "auditoria"
  | "marca";

export default function AdminPanelPage() {
  const { branding } = useBranding();
  const router = useRouter();
  const [tab, setTab] = useState<AdminTab>("resumen");
  const [dashboard, setDashboard] = useState<AdminDashboard | null>(null);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [customers, setCustomers] = useState<AdminCustomer[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [payments, setPayments] = useState<Payment[]>([]);
  const [jobs, setJobs] = useState<ProvisioningJob[]>([]);
  const [servers, setServers] = useState<ServerItem[]>([]);
  const [backups, setBackups] = useState<BackupItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [wpOverview, setWpOverview] = useState<WpReleasesOverview | null>(null);
  const [wpTenants, setWpTenants] = useState<WpTenantItem[]>([]);
  const [newCoreVersion, setNewCoreVersion] = useState("");
  const [newCoreNotes, setNewCoreNotes] = useState("");
  const [newPluginSlug, setNewPluginSlug] = useState("");
  const [newPluginName, setNewPluginName] = useState("");
  const [newPluginVersion, setNewPluginVersion] = useState("");
  const [newPluginMandatory, setNewPluginMandatory] = useState(false);
  const [selectedVersions, setSelectedVersions] = useState<Record<string, string>>({});
  const [refundReason, setRefundReason] = useState<Record<string, string>>({});
  const [refundAmount, setRefundAmount] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [priceEdits, setPriceEdits] = useState<Record<string, string>>({});
  const [nameEdits, setNameEdits] = useState<Record<string, string>>({});
  const [planFeatureEdits, setPlanFeatureEdits] = useState<Record<string, PlanFeature[]>>({});
  const [planServiceEdits, setPlanServiceEdits] = useState<Record<string, { hosting: boolean; email: boolean }>>({});
  const [customerStatusBusy, setCustomerStatusBusy] = useState<string | null>(null);
  const [canManageCustomerStatus, setCanManageCustomerStatus] = useState(false);

  const loadAdminData = async () => {
    try {
      const [dash, p, c, o, pays, provJobs, srvs, bks, logs, wpOv, wpT] = await Promise.all([
        api.adminDashboard(),
        api.adminPlans(),
        api.adminCustomers(),
        api.adminOrders(),
        api.adminPayments(),
        api.adminProvisioningJobs(),
        api.adminServers(),
        api.adminBackups(),
        api.adminAuditLogs(),
        api.adminWpOverview(),
        api.adminWpTenants(),
      ]);
      setDashboard(dash);
      setPlans(p);
      setCustomers(c);
      setOrders(o);
      setPayments(pays);
      setJobs(provJobs);
      setServers(srvs);
      setBackups(bks);
      setAuditLogs(logs);
      setWpOverview(wpOv);
      setWpTenants(wpT);
      const vers: Record<string, string> = {};
      if (wpOv.core && wpOv.core.available_versions.length > 0) {
        vers["CORE:wordpress"] = wpOv.core.available_versions[0];
      }
      wpOv.plugins.forEach((pl) => {
        if (pl.available_versions.length > 0) {
          vers[`PLUGIN:${pl.slug}`] = pl.available_versions[0];
        }
      });
      setSelectedVersions((prev) => ({ ...vers, ...prev }));
      const prices: Record<string, string> = {};
      const names: Record<string, string> = {};
      const features: Record<string, PlanFeature[]> = {};
      const services: Record<string, { hosting: boolean; email: boolean }> = {};
      p.forEach((pl) => {
        prices[pl.id] = pl.price_pen;
        names[pl.id] = pl.name;
        features[pl.id] = pl.features.map((feature) => ({ ...feature }));
        services[pl.id] = { hosting: pl.includes_hosting, email: pl.includes_email };
      });
      setPriceEdits(prices);
      setNameEdits(names);
      setPlanFeatureEdits(features);
      setPlanServiceEdits(services);
    } catch {
      router.replace("/login");
    } finally {
      setLoading(false);
    }
  };

  const changeCustomerStatus = async (customer: AdminCustomer) => {
    const nextStatus = customer.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE";
    const action = nextStatus === "SUSPENDED" ? "suspender" : "reactivar";
    const message = nextStatus === "SUSPENDED"
      ? `¿Suspender el acceso de ${customer.full_name}? Sus sitios y correo seguirán funcionando.`
      : `¿Reactivar el acceso de ${customer.full_name}?`;
    if (!window.confirm(message)) return;

    setCustomerStatusBusy(customer.id);
    setNotice(null);
    try {
      const updated = await api.adminUpdateCustomerStatus(customer.id, nextStatus);
      setCustomers((current) => current.map((item) => item.id === customer.id
        ? { ...item, status: updated.status }
        : item));
      setNotice(`Cliente ${action === "suspender" ? "suspendido" : "reactivado"} correctamente.`);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "No se pudo actualizar el estado del cliente.");
    } finally {
      setCustomerStatusBusy(null);
    }
  };

  useEffect(() => {
    const user = getStoredUser();
    if (!user || !["SUPER_ADMIN", "ADMIN", "SUPPORT"].includes(user.role)) {
      router.replace("/login");
      return;
    }
    setCanManageCustomerStatus(["SUPER_ADMIN", "ADMIN"].includes(user.role));
    loadAdminData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSavePlan = async (plan: Plan) => {
    setNotice(null);
    try {
      await api.adminUpdatePlan(plan.id, {
        name: nameEdits[plan.id],
        price_pen: priceEdits[plan.id],
        includes_hosting: planServiceEdits[plan.id]?.hosting ?? plan.includes_hosting,
        includes_email: planServiceEdits[plan.id]?.email ?? plan.includes_email,
        features: (planFeatureEdits[plan.id] ?? plan.features).map((feature, index) => ({
          feature_key: feature.feature_key,
          label: feature.label.trim(),
          value_int: feature.value_int,
          value_str: feature.value_str,
          value_bool: feature.value_bool,
          sort_order: index,
        })),
      });
      setNotice(`Plan ${plan.code} actualizado correctamente.`);
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "No se pudo actualizar el plan.");
    }
  };

  const handleTogglePlanActive = async (plan: Plan) => {
    setNotice(null);
    try {
      await api.adminUpdatePlan(plan.id, { is_active: !plan.is_active });
      setNotice(`Estado del plan ${plan.code} actualizado.`);
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error al cambiar estado del plan.");
    }
  };

  const handleAdminSyncPayment = async (paymentId: string) => {
    setNotice(null);
    try {
      const res = await api.adminSyncPayment(paymentId);
      setNotice(
        `Pago sincronizado con PAY SOFIA: ${res.payment?.provider_status} (Pedido: ${res.order_status}).`
      );
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error sincronizando pago.");
    }
  };

  const handleAdminRefund = async (payment: Payment) => {
    const reason = (refundReason[payment.id] || "").trim();
    if (reason.length < 3) {
      setNotice("Ingresa un motivo de reembolso (mínimo 3 caracteres).");
      return;
    }
    const amt = (refundAmount[payment.id] || "").trim();
    setNotice(null);
    try {
      const res = await api.adminRefundPayment(payment.id, {
        amount: amt || undefined,
        reason,
      });
      setNotice(
        `Reembolso ${res.refund_id} (${res.status}) procesado por PEN ${res.amount}. Pedido: ${res.order_status}.`
      );
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error al procesar reembolso.");
    }
  };

  const handleRunProvisioningJob = async (jobId: string) => {
    setNotice(null);
    try {
      const res = await api.adminRunProvisioningJob(jobId);
      setNotice(`Trabajo ${res.id.slice(0, 8)} finalizado con estado: ${res.status}.`);
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error ejecutando aprovisionamiento.");
    }
  };

  const handleStageCore = async () => {
    if (!newCoreVersion.trim()) {
      setNotice("Ingresa la versión de WordPress Core (ej. 6.8.0).");
      return;
    }
    setNotice(null);
    try {
      await api.adminWpStageCore({
        version: newCoreVersion.trim(),
        notes: newCoreNotes.trim() || undefined,
      });
      setNotice(`WordPress Core ${newCoreVersion.trim()} preparado en VPS 2.`);
      setNewCoreVersion("");
      setNewCoreNotes("");
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error preparando versión de WordPress Core.");
    }
  };

  const handleStagePlugin = async () => {
    if (!newPluginSlug.trim() || !newPluginName.trim() || !newPluginVersion.trim()) {
      setNotice("Completa slug, nombre y versión del plugin base.");
      return;
    }
    setNotice(null);
    try {
      await api.adminWpStagePlugin({
        slug: newPluginSlug.trim().toLowerCase(),
        display_name: newPluginName.trim(),
        version: newPluginVersion.trim(),
        is_mandatory: newPluginMandatory,
      });
      setNotice(`Plugin base ${newPluginSlug.trim()}@${newPluginVersion.trim()} preparado en VPS 2.`);
      setNewPluginSlug("");
      setNewPluginName("");
      setNewPluginVersion("");
      setNewPluginMandatory(false);
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error preparando plugin base.");
    }
  };

  const handlePromoteRelease = async (
    componentType: WpComponentType,
    slug: string,
    channel: WpReleaseChannel,
    activateOnTenants = false
  ) => {
    const version = selectedVersions[`${componentType}:${slug}`];
    if (!version) {
      setNotice("Selecciona una versión para desplegar.");
      return;
    }
    setNotice(null);
    try {
      const job = await api.adminWpTriggerRollout({
        component_type: componentType,
        slug,
        target_version: version,
        channel,
        activate_on_tenants: activateOnTenants,
      });
      setNotice(
        `Rollout ${slug}@${version} en canal ${channel}: ${job.status} (${job.succeeded_tenants}/${job.total_tenants} tenants OK).`
      );
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error ejecutando rollout.");
    }
  };

  const handleRollback = async (rolloutId: string) => {
    setNotice(null);
    try {
      const job = await api.adminWpRollback(rolloutId);
      setNotice(
        `Rollback completado: ${job.slug} restaurado a ${job.target_version} en canal ${job.channel}.`
      );
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error ejecutando rollback.");
    }
  };

  const handleToggleTenantChannel = async (tenant: WpTenantItem) => {
    const nextChannel: WpReleaseChannel =
      tenant.wp_release_channel === "canary" ? "stable" : "canary";
    setNotice(null);
    try {
      await api.adminWpUpdateTenantChannel(tenant.hosting_id, {
        channel: nextChannel,
        sync_now: true,
      });
      setNotice(`Tenant ${tenant.subdomain_fqdn} movido al canal ${nextChannel}.`);
      await loadAdminData();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Error cambiando canal del tenant.");
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50">
        <Navbar />
        <div className="mx-auto max-w-7xl px-4 py-16 text-center text-sm text-slate-500">
          Cargando panel administrativo...
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <Navbar />
      <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-8 sm:px-6 lg:flex-row lg:px-8">
        <aside className="w-full shrink-0 lg:w-64">
          <div className="rounded-2xl border border-slate-200 bg-white p-3 shadow-sm space-y-1">
            <p className="px-3 py-2 text-xs font-bold uppercase tracking-wider text-indigo-600">
              Administración {branding.brand_name}
            </p>
            {[
              { key: "resumen" as const, label: "Resumen & KPIs", icon: LayoutDashboard },
              { key: "planes" as const, label: "Planes (4 iniciales)", icon: Package },
              { key: "clientes" as const, label: "Clientes", icon: Users },
              { key: "pedidos" as const, label: "Pedidos", icon: Receipt },
              { key: "pagos" as const, label: "Pagos & Reembolsos", icon: CreditCard },
              { key: "aprovisionamiento" as const, label: "Aprovisionamiento", icon: Wrench },
              { key: "wordpress" as const, label: "WordPress & Plugins", icon: Blocks },
              { key: "infra" as const, label: "Servidores VPS 1 / 2", icon: Server },
              { key: "backups" as const, label: "Backups cifrados", icon: Database },
              { key: "auditoria" as const, label: "Auditoría y logs", icon: FileText },
              { key: "marca" as const, label: "Marca y apariencia", icon: Palette },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => setTab(item.key)}
                  className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm font-medium transition ${
                    tab === item.key
                      ? "bg-indigo-50 text-indigo-700"
                      : "text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {item.label}
                </button>
              );
            })}
          </div>
        </aside>

        <main className="flex-1 space-y-6">
          {notice && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-900">
              {notice}
            </div>
          )}

          {tab === "resumen" && dashboard && (
            <div className="space-y-6">
              <h1 className="text-2xl font-bold text-slate-900">Panel Central Administrativo</h1>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                {[
                  { label: "Clientes", val: dashboard.total_customers },
                  { label: "Planes activos", val: dashboard.active_plans },
                  { label: "Pedidos totales", val: dashboard.total_orders },
                  { label: "Pendientes de pago", val: dashboard.pending_payment_orders },
                  { label: "Subdominios activos", val: dashboard.active_subdomains },
                  { label: "Reservas temporales", val: dashboard.active_reservations },
                  { label: "Eventos auditoría", val: dashboard.recent_audit_count },
                ].map((kpi) => (
                  <div
                    key={kpi.label}
                    className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
                  >
                    <p className="text-xs font-semibold uppercase text-slate-500">{kpi.label}</p>
                    <p className="mt-2 text-3xl font-extrabold text-slate-900">{kpi.val}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "planes" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <div className="mb-4">
                <h2 className="text-lg font-bold text-slate-900">Gestión de Planes Comerciales</h2>
                <p className="text-xs text-slate-500">
                  Edita nombre, precio, servicios incluidos, características y límites de cada plan.
                </p>
              </div>
              <div className="space-y-4">
                {plans.map((plan) => (
                  <div
                    key={plan.id}
                    className="space-y-4 rounded-xl border border-slate-200 p-4"
                  >
                    <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto]">
                      <div>
                        <span className="text-[11px] font-mono text-slate-400">{plan.code}</span>
                        <input
                          type="text"
                          value={nameEdits[plan.id] || ""}
                          onChange={(e) =>
                            setNameEdits((prev) => ({ ...prev, [plan.id]: e.target.value }))
                          }
                          className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm font-semibold"
                        />
                      </div>
                      <div>
                        <span className="text-[11px] text-slate-500">Precio mensual (PEN)</span>
                        <input
                          type="text"
                          value={priceEdits[plan.id] || ""}
                          onChange={(e) =>
                            setPriceEdits((prev) => ({ ...prev, [plan.id]: e.target.value }))
                          }
                          className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm font-mono"
                        />
                      </div>
                      <div className="flex items-end gap-2">
                        <button
                          type="button"
                          onClick={() => handleSavePlan(plan)}
                          className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                        >
                          <Save className="h-3.5 w-3.5" />
                          Guardar
                        </button>
                        <button
                          type="button"
                          onClick={() => handleTogglePlanActive(plan)}
                          className={`rounded-lg px-3 py-2 text-xs font-semibold ${
                            plan.is_active
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-slate-100 text-slate-600 border border-slate-200"
                          }`}
                        >
                          {plan.is_active ? "Activo" : "Inactivo"}
                        </button>
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-4 border-t border-slate-100 pt-3 text-sm">
                      <label className="inline-flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={planServiceEdits[plan.id]?.hosting ?? plan.includes_hosting}
                          onChange={(event) => setPlanServiceEdits((current) => ({
                            ...current,
                            [plan.id]: {
                              hosting: event.target.checked,
                              email: current[plan.id]?.email ?? plan.includes_email,
                            },
                          }))}
                          className="h-4 w-4 accent-indigo-600"
                        />
                        WordPress / hosting incluido
                      </label>
                      <label className="inline-flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={planServiceEdits[plan.id]?.email ?? plan.includes_email}
                          onChange={(event) => setPlanServiceEdits((current) => ({
                            ...current,
                            [plan.id]: {
                              hosting: current[plan.id]?.hosting ?? plan.includes_hosting,
                              email: event.target.checked,
                            },
                          }))}
                          className="h-4 w-4 accent-indigo-600"
                        />
                        Correo empresarial incluido
                      </label>
                    </div>
                    <div className="border-t border-slate-100 pt-3">
                      <div className="mb-2 flex items-center justify-between gap-3">
                        <h3 className="text-sm font-semibold text-slate-800">Servicios y características</h3>
                        <button
                          type="button"
                          onClick={() => setPlanFeatureEdits((current) => ({
                            ...current,
                            [plan.id]: [
                              ...(current[plan.id] ?? plan.features),
                              {
                                id: `draft-${Date.now()}`,
                                feature_key: `custom_${Date.now().toString(36)}`,
                                label: "",
                                value_int: null,
                                value_str: null,
                                value_bool: null,
                                sort_order: (current[plan.id] ?? plan.features).length,
                              },
                            ],
                          }))}
                          className="rounded-lg border border-indigo-200 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50"
                        >
                          + Agregar característica
                        </button>
                      </div>
                      <p className="mb-3 text-xs text-slate-500">
                        Se conservan las claves internas. Los límites usan la unidad indicada por su clave; por ejemplo, max_disk_mb se expresa en MB.
                      </p>
                      <div className="space-y-2">
                        {(planFeatureEdits[plan.id] ?? plan.features).map((feature, index) => (
                          <div key={feature.id} className="grid gap-2 rounded-lg bg-slate-50 p-2 sm:grid-cols-[minmax(0,1fr)_150px_auto]">
                            <div>
                              <input
                                type="text"
                                value={feature.label}
                                aria-label="Descripción de la característica"
                                onChange={(event) => setPlanFeatureEdits((current) => ({
                                  ...current,
                                  [plan.id]: (current[plan.id] ?? plan.features).map((item, itemIndex) =>
                                    itemIndex === index ? { ...item, label: event.target.value } : item
                                  ),
                                }))}
                                placeholder="Ej.: Hasta 10 buzones empresariales"
                                className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm"
                              />
                              <span className="mt-1 block font-mono text-[10px] text-slate-400">{feature.feature_key}</span>
                            </div>
                            <input
                              type="number"
                              min="0"
                              value={feature.value_int ?? ""}
                              aria-label="Límite numérico interno"
                              onChange={(event) => setPlanFeatureEdits((current) => ({
                                ...current,
                                [plan.id]: (current[plan.id] ?? plan.features).map((item, itemIndex) =>
                                  itemIndex === index
                                    ? { ...item, value_int: event.target.value === "" ? null : Number(event.target.value) }
                                    : item
                                ),
                              }))}
                              placeholder="Límite numérico"
                              className="rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm"
                            />
                            <button
                              type="button"
                              onClick={() => setPlanFeatureEdits((current) => ({
                                ...current,
                                [plan.id]: (current[plan.id] ?? plan.features).filter((_, itemIndex) => itemIndex !== index),
                              }))}
                              aria-label="Quitar característica"
                              className="rounded-md border border-rose-200 px-3 py-2 text-rose-700 hover:bg-rose-50"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        ))}
                        {(planFeatureEdits[plan.id] ?? plan.features).length === 0 && (
                          <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-500">Este plan no tiene características publicadas.</p>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "clientes" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900 mb-4">Clientes registrados</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Ref</th>
                      <th className="py-2 pr-4">Nombre</th>
                      <th className="py-2 pr-4">Correo</th>
                      <th className="py-2 pr-4">Negocio</th>
                      <th className="py-2">Estado</th>
                      <th className="py-2 text-right">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {customers.map((c) => (
                      <tr key={c.id}>
                        <td className="py-3 pr-4 font-mono text-xs">{c.customer_ref}</td>
                        <td className="py-3 pr-4 font-medium">{c.full_name}</td>
                        <td className="py-3 pr-4 text-slate-600">{c.email}</td>
                        <td className="py-3 pr-4 text-slate-600">{c.business_name || "-"}</td>
                        <td className="py-3">
                          <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                            c.status === "ACTIVE"
                              ? "bg-emerald-100 text-emerald-800"
                              : c.status === "SUSPENDED"
                                ? "bg-amber-100 text-amber-800"
                                : "bg-slate-100 text-slate-700"
                          }`}>
                            {c.status === "ACTIVE" ? "Activo" : c.status === "SUSPENDED" ? "Suspendido" : "Cerrado"}
                          </span>
                        </td>
                        <td className="py-3 text-right">
                          {canManageCustomerStatus && c.status !== "CLOSED" && (
                            <button
                              type="button"
                              onClick={() => void changeCustomerStatus(c)}
                              disabled={customerStatusBusy === c.id}
                              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition disabled:cursor-wait disabled:opacity-50 ${
                                c.status === "ACTIVE"
                                  ? "border-amber-200 text-amber-800 hover:bg-amber-50"
                                  : "border-emerald-200 text-emerald-800 hover:bg-emerald-50"
                              }`}
                            >
                              <LockKeyhole className="h-3.5 w-3.5" />
                              {customerStatusBusy === c.id ? "Guardando…" : c.status === "ACTIVE" ? "Suspender" : "Reactivar"}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "pedidos" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900 mb-4">Todos los pedidos</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Referencia</th>
                      <th className="py-2 pr-4">Subdominio</th>
                      <th className="py-2 pr-4">Monto</th>
                      <th className="py-2">Estado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {orders.map((o) => (
                      <tr key={o.id}>
                        <td className="py-3 pr-4 font-mono text-xs font-semibold">{o.order_ref}</td>
                        <td className="py-3 pr-4 font-mono text-xs text-indigo-700">
                          {o.subdomain_fqdn}
                        </td>
                        <td className="py-3 pr-4 font-semibold">
                          {o.currency} {o.total_amount}
                        </td>
                        <td className="py-3">
                          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold">
                            {o.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "pagos" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Pagos y Reembolsos (PAY SOFIA)</h2>
                <p className="text-xs text-slate-500">
                  Sincroniza contra GET /v1/payment-orders/&#123;id&#125; o solicita reembolsos
                  autorizados (parciales o totales) sin eliminar datos del cliente.
                </p>
              </div>
              {payments.length === 0 ? (
                <p className="text-sm text-slate-500">No hay pagos registrados todavía.</p>
              ) : (
                <div className="space-y-4">
                  {payments.map((p) => (
                    <div
                      key={p.id}
                      className="rounded-xl border border-slate-200 p-4 space-y-3 text-sm"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <span className="font-mono text-xs font-bold text-slate-900">
                            {p.consumer_order_ref}
                          </span>
                          <span className="ml-2 font-mono text-xs text-slate-500">
                            PAY SOFIA: {p.pay_sofia_order_id}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold">
                            {p.provider_status}
                          </span>
                          <button
                            type="button"
                            onClick={() => handleAdminSyncPayment(p.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold hover:bg-slate-50"
                          >
                            <RefreshCw className="h-3 w-3" />
                            Sincronizar
                          </button>
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-6 text-xs text-slate-600">
                        <span>
                          Monto: <strong>{p.currency} {p.amount}</strong>
                        </span>
                        <span>
                          Reembolsado: <strong>{p.currency} {p.amount_refunded}</strong>
                        </span>
                        <span>Transacciones: {p.transactions.length}</span>
                      </div>
                      {p.provider_status === "approved" && (
                        <div className="flex flex-col sm:flex-row gap-2 pt-2 border-t border-slate-100">
                          <input
                            type="text"
                            placeholder="Monto opcional (vacío = total)"
                            value={refundAmount[p.id] || ""}
                            onChange={(e) =>
                              setRefundAmount((prev) => ({ ...prev, [p.id]: e.target.value }))
                            }
                            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs sm:w-48"
                          />
                          <input
                            type="text"
                            placeholder="Motivo obligatorio (3-200 caracteres)"
                            value={refundReason[p.id] || ""}
                            onChange={(e) =>
                              setRefundReason((prev) => ({ ...prev, [p.id]: e.target.value }))
                            }
                            className="flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                          />
                          <button
                            type="button"
                            onClick={() => handleAdminRefund(p)}
                            className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
                          >
                            Reembolsar
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "aprovisionamiento" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
              <h2 className="text-lg font-bold text-slate-900">Trabajos de Aprovisionamiento (VPS 2)</h2>
              {jobs.length === 0 ? (
                <p className="text-sm text-slate-500">No hay trabajos de aprovisionamiento en cola.</p>
              ) : (
                <div className="space-y-4">
                  {jobs.map((job) => (
                    <div key={job.id} className="rounded-xl border border-slate-200 p-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs font-bold">
                          Job {job.id.slice(0, 8)} • Estado: {job.status} • Intentos: {job.attempts}
                        </span>
                        {job.status !== "COMPLETED" && (
                          <button
                            type="button"
                            onClick={() => handleRunProvisioningJob(job.id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                          >
                            <Play className="h-3.5 w-3.5" />
                            Ejecutar / Reintentar
                          </button>
                        )}
                      </div>
                      {job.error_summary && (
                        <p className="text-xs text-rose-700">{job.error_summary}</p>
                      )}
                      <div className="flex flex-wrap gap-1.5">
                        {job.steps.map((s) => (
                          <span
                            key={s.id}
                            className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
                              s.status === "COMPLETED"
                                ? "bg-emerald-50 text-emerald-700"
                                : s.status === "FAILED"
                                  ? "bg-rose-50 text-rose-700"
                                  : "bg-slate-100 text-slate-600"
                            }`}
                          >
                            {s.step_order}. {s.step_name} ({s.status})
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "wordpress" && wpOverview && (
            <div className="space-y-6">
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">
                      WordPress Core Compartido (Read-Only)
                    </h2>
                    <p className="text-xs text-slate-500">
                      Actualiza WordPress Core de forma independiente a los plugins base. Canales:{" "}
                      <strong>{wpOverview.canary_tenants_count} canary</strong> /{" "}
                      <strong>{wpOverview.stable_tenants_count} stable</strong>.
                    </p>
                  </div>
                  {wpOverview.core && (
                    <div className="flex gap-2 text-xs font-mono">
                      <span className="rounded-full bg-amber-50 border border-amber-200 px-2.5 py-1 text-amber-800">
                        Canary: {wpOverview.core.canary_version || "-"}
                      </span>
                      <span className="rounded-full bg-emerald-50 border border-emerald-200 px-2.5 py-1 text-emerald-800">
                        Stable: {wpOverview.core.stable_version || "-"}
                      </span>
                    </div>
                  )}
                </div>

                <div className="grid gap-2 sm:grid-cols-3 pt-2 border-t border-slate-100">
                  <input
                    type="text"
                    placeholder="Nueva versión Core (ej. 6.8.0)"
                    value={newCoreVersion}
                    onChange={(e) => setNewCoreVersion(e.target.value)}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-mono"
                  />
                  <input
                    type="text"
                    placeholder="Notas opcionales (ej. Parche seguridad)"
                    value={newCoreNotes}
                    onChange={(e) => setNewCoreNotes(e.target.value)}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    onClick={handleStageCore}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    <UploadCloud className="h-3.5 w-3.5" />
                    Preparar Core en VPS 2
                  </button>
                </div>

                {wpOverview.core && wpOverview.core.available_versions.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
                    <select
                      value={selectedVersions["CORE:wordpress"] || ""}
                      onChange={(e) =>
                        setSelectedVersions((prev) => ({
                          ...prev,
                          "CORE:wordpress": e.target.value,
                        }))
                      }
                      className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono"
                    >
                      {wpOverview.core.available_versions.map((v) => (
                        <option key={v} value={v}>
                          WordPress {v}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      onClick={() => handlePromoteRelease("CORE", "wordpress", "canary")}
                      className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100"
                    >
                      Promover a Canary
                    </button>
                    <button
                      type="button"
                      onClick={() => handlePromoteRelease("CORE", "wordpress", "stable")}
                      className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                    >
                      Promover a Stable (Todos)
                    </button>
                  </div>
                )}
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">
                    Plugins Base Gestionados (Clientes conservan plugins propios)
                  </h2>
                  <p className="text-xs text-slate-500">
                    Instala o actualiza cada plugin base de forma independiente. Se enlazan en solo-lectura
                    dentro de wp-content/plugins/ sin afectar los plugins instalados por cada cliente.
                  </p>
                </div>

                <div className="grid gap-2 sm:grid-cols-5 pt-2 border-t border-slate-100">
                  <input
                    type="text"
                    placeholder="Slug (ej. wordpress-seo)"
                    value={newPluginSlug}
                    onChange={(e) => setNewPluginSlug(e.target.value)}
                    className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono"
                  />
                  <input
                    type="text"
                    placeholder="Nombre visible (ej. Yoast SEO)"
                    value={newPluginName}
                    onChange={(e) => setNewPluginName(e.target.value)}
                    className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                  />
                  <input
                    type="text"
                    placeholder="Versión (ej. 24.1.0)"
                    value={newPluginVersion}
                    onChange={(e) => setNewPluginVersion(e.target.value)}
                    className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono"
                  />
                  <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 px-2">
                    <input
                      type="checkbox"
                      checked={newPluginMandatory}
                      onChange={(e) => setNewPluginMandatory(e.target.checked)}
                    />
                    Obligatorio
                  </label>
                  <button
                    type="button"
                    onClick={handleStagePlugin}
                    className="inline-flex items-center justify-center gap-1 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    <UploadCloud className="h-3.5 w-3.5" />
                    Preparar Plugin
                  </button>
                </div>

                <div className="space-y-3">
                  {wpOverview.plugins.map((pl) => {
                    const key = `PLUGIN:${pl.slug}`;
                    return (
                      <div
                        key={pl.slug}
                        className="flex flex-col gap-3 rounded-xl border border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-sm text-slate-900">
                              {pl.display_name}
                            </span>
                            <span className="font-mono text-[11px] text-slate-400">{pl.slug}</span>
                            {pl.is_mandatory && (
                              <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
                                Obligatorio
                              </span>
                            )}
                          </div>
                          <p className="mt-1 text-xs font-mono text-slate-500">
                            Canary: {pl.canary_version || "-"} • Stable: {pl.stable_version || "-"}
                          </p>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <select
                            value={selectedVersions[key] || ""}
                            onChange={(e) =>
                              setSelectedVersions((prev) => ({ ...prev, [key]: e.target.value }))
                            }
                            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono"
                          >
                            {pl.available_versions.map((v) => (
                              <option key={v} value={v}>
                                v{v}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            onClick={() => handlePromoteRelease("PLUGIN", pl.slug, "canary", true)}
                            className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100"
                          >
                            Canary
                          </button>
                          <button
                            type="button"
                            onClick={() => handlePromoteRelease("PLUGIN", pl.slug, "stable", true)}
                            className="rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                          >
                            Stable
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="grid gap-6 lg:grid-cols-2">
                <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-3">
                  <h3 className="text-base font-bold text-slate-900">Tenants WordPress por Canal</h3>
                  {wpTenants.length === 0 ? (
                    <p className="text-xs text-slate-500">No hay sitios WordPress aprovisionados aún.</p>
                  ) : (
                    <div className="space-y-2">
                      {wpTenants.map((t) => (
                        <div
                          key={t.hosting_id}
                          className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-xs"
                        >
                          <div>
                            <p className="font-mono font-semibold text-slate-900">
                              {t.subdomain_fqdn}
                            </p>
                            <p className="text-slate-500">
                              Core: {t.wp_core_version || "-"} • Estado: {t.status}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() => handleToggleTenantChannel(t)}
                            className={`rounded-lg px-2.5 py-1 font-semibold ${
                              t.wp_release_channel === "canary"
                                ? "bg-amber-100 text-amber-800"
                                : "bg-emerald-100 text-emerald-800"
                            }`}
                          >
                            {t.wp_release_channel} (cambiar)
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-3">
                  <h3 className="text-base font-bold text-slate-900">Historial de Rollouts</h3>
                  {wpOverview.recent_rollouts.length === 0 ? (
                    <p className="text-xs text-slate-500">Sin despliegues registrados todavía.</p>
                  ) : (
                    <div className="space-y-2">
                      {wpOverview.recent_rollouts.map((r) => (
                        <div
                          key={r.id}
                          className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-xs"
                        >
                          <div>
                            <p className="font-mono font-semibold text-slate-900">
                              [{r.component_type}] {r.slug} → v{r.target_version} ({r.channel})
                            </p>
                            <p className="text-slate-500">
                              {r.status} • {r.succeeded_tenants}/{r.total_tenants} tenants OK
                            </p>
                          </div>
                          {r.previous_version && r.status !== "ROLLED_BACK" && (
                            <button
                              type="button"
                              onClick={() => handleRollback(r.id)}
                              className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-100"
                            >
                              <RotateCcw className="h-3 w-3" />
                              Rollback a {r.previous_version}
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {tab === "infra" && (
            <div className="grid gap-4 sm:grid-cols-2">
              {servers.map((srv) => (
                <div
                  key={srv.id}
                  className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-3"
                >
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="font-bold text-slate-900">{srv.name}</h3>
                      <p className="font-mono text-[11px] text-slate-500">
                        {srv.code} • {srv.hostname}
                      </p>
                    </div>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-bold ${
                        srv.health_status === "HEALTHY"
                          ? "bg-emerald-100 text-emerald-800"
                          : srv.health_status === "CRITICAL"
                            ? "bg-rose-100 text-rose-800"
                            : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      <Activity className="h-3.5 w-3.5" />
                      {srv.health_status}
                    </span>
                  </div>

                  <div className="text-xs text-slate-600 space-y-1 font-mono">
                    <p>IP Pública: {srv.public_ipv4}</p>
                    <p>IP Salida Correo: {srv.mail_outbound_ipv4 || "Compartida (MVP)"}</p>
                    <p>WireGuard Privada: {srv.wg_ipv4 || "-"}</p>
                  </div>

                  {srv.capacity_meta && (
                    <div className="grid grid-cols-3 gap-2 pt-2 border-t border-slate-100 text-center text-xs">
                      <div className="rounded-lg bg-slate-50 p-2">
                        <p className="text-slate-500">CPU</p>
                        <p className="font-bold">{srv.capacity_meta.cpu_pct ?? "-"}%</p>
                      </div>
                      <div className="rounded-lg bg-slate-50 p-2">
                        <p className="text-slate-500">RAM</p>
                        <p className="font-bold">{srv.capacity_meta.ram_pct ?? "-"}%</p>
                      </div>
                      <div className="rounded-lg bg-slate-50 p-2">
                        <p className="text-slate-500">Disco</p>
                        <p className="font-bold">{srv.capacity_meta.disk_pct ?? "-"}%</p>
                      </div>
                    </div>
                  )}

                  {srv.alerts.length > 0 && (
                    <div className="space-y-1.5 pt-2">
                      {srv.alerts.map((al, i) => (
                        <div
                          key={i}
                          className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                            al.severity === "CRITICAL"
                              ? "bg-rose-50 text-rose-800 border border-rose-200"
                              : "bg-amber-50 text-amber-800 border border-amber-200"
                          }`}
                        >
                          [{al.severity}] {al.message}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {tab === "backups" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900 mb-4">Historial de Backups Cifrados</h2>
              {backups.length === 0 ? (
                <p className="text-sm text-slate-500">
                  Aún no hay backups registrados. Usa infrastructure/backups/backup_vps1.sh y
                  backup_vps2.sh en producción.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 uppercase text-slate-500">
                      <tr>
                        <th className="py-2 pr-4">Tipo</th>
                        <th className="py-2 pr-4">Ruta</th>
                        <th className="py-2 pr-4">Tamaño</th>
                        <th className="py-2 pr-4">SHA-256</th>
                        <th className="py-2">Estado</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {backups.map((b) => (
                        <tr key={b.id}>
                          <td className="py-2.5 pr-4 font-semibold">{b.target_type}</td>
                          <td className="py-2.5 pr-4 font-mono">{b.storage_path}</td>
                          <td className="py-2.5 pr-4">{b.size_bytes} B</td>
                          <td className="py-2.5 pr-4 font-mono">
                            {b.checksum_sha256 ? `${b.checksum_sha256.slice(0, 12)}…` : "-"}
                          </td>
                          <td className="py-2.5">{b.status}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {tab === "auditoria" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900 mb-4">Bitácora de Auditoría</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 uppercase text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Fecha</th>
                      <th className="py-2 pr-4">Acción</th>
                      <th className="py-2 pr-4">Recurso</th>
                      <th className="py-2 pr-4">Rol</th>
                      <th className="py-2">IP</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {auditLogs.map((l) => (
                      <tr key={l.id}>
                        <td className="py-2 pr-4 text-slate-500">
                          {new Date(l.created_at).toLocaleString("es-PE")}
                        </td>
                        <td className="py-2 pr-4 font-mono font-semibold text-indigo-700">
                          {l.action}
                        </td>
                        <td className="py-2 pr-4">{l.resource_type}</td>
                        <td className="py-2 pr-4">{l.actor_role || "SYSTEM"}</td>
                        <td className="py-2 font-mono text-slate-500">{l.actor_ip || "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "marca" && <BrandingSettings canEdit={canManageCustomerStatus} />}
        </main>
      </div>
    </div>
  );
}
