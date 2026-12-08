"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Globe,
  Lock,
  Mail,
  Plus,
  Rocket,
  Save,
  ShieldCheck,
  Trash2,
} from "lucide-react";

import { Navbar } from "@/components/Navbar";
import { api, getStoredUser } from "@/lib/api";
import type { WizardCatalog, WizardState } from "@/types/api";

interface MailboxDraft {
  local_part: string;
  display_name: string;
  quota_mb: number;
  password: string;
  has_password: boolean;
}

interface AliasDraft {
  source_local_part: string;
  destinations_csv: string;
}

export default function ServiceWizardPage() {
  const params = useParams<{ orderId: string }>();
  const router = useRouter();
  const orderId = params.orderId;

  const [wizard, setWizard] = useState<WizardState | null>(null);
  const [catalog, setCatalog] = useState<WizardCatalog>({ templates: [], categories: [] });
  const [activeStep, setActiveStep] = useState<"WORDPRESS" | "EMAIL" | "CONFIRM">("WORDPRESS");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [siteMode, setSiteMode] = useState<"WORDPRESS" | "STATIC">("WORDPRESS");
  const [staticArchive, setStaticArchive] = useState<File | null>(null);

  // WordPress form state
  const [siteTitle, setSiteTitle] = useState("");
  const [businessName, setBusinessName] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("comercio");
  const [templateSlug, setTemplateSlug] = useState("astra-negocio");
  const [contactName, setContactName] = useState("");
  const [businessAddress, setBusinessAddress] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [facebook, setFacebook] = useState("");
  const [instagram, setInstagram] = useState("");
  const [whatsapp, setWhatsapp] = useState("");
  const [wpAdminUser, setWpAdminUser] = useState("gestorwp");
  const [wpAdminPassword, setWpAdminPassword] = useState("");

  // Email form state
  const [mailboxes, setMailboxes] = useState<MailboxDraft[]>([
    {
      local_part: "info",
      display_name: "Información",
      quota_mb: 1024,
      password: "",
      has_password: false,
    },
  ]);
  const [aliases, setAliases] = useState<AliasDraft[]>([]);

  // Confirmation checkbox
  const [confirmChecked, setConfirmChecked] = useState(false);

  const hydrateFromState = (st: WizardState) => {
    setWizard(st);
    setSiteMode(st.site_mode || "WORDPRESS");
    if (st.wp_config) {
      setSiteTitle(st.wp_config.site_title);
      setBusinessName(st.wp_config.business_name);
      setDescription(st.wp_config.description || "");
      setCategory(st.wp_config.business_category);
      setTemplateSlug(st.wp_config.template_slug);
      setContactName(st.wp_config.contact_name || "");
      setBusinessAddress(st.wp_config.business_address || "");
      setContactPhone(st.wp_config.contact_phone || "");
      setContactEmail(st.wp_config.contact_email);
      setFacebook(st.wp_config.social_links?.facebook || "");
      setInstagram(st.wp_config.social_links?.instagram || "");
      setWhatsapp(st.wp_config.social_links?.whatsapp || "");
      setWpAdminUser(st.wp_config.wp_admin_user);
      setWpAdminPassword("");
    }
    if (st.email_config && st.email_config.mailboxes.length > 0) {
      setMailboxes(
        st.email_config.mailboxes.map((m) => ({
          local_part: m.local_part,
          display_name: m.display_name || "",
          quota_mb: m.quota_mb,
          password: "",
          has_password: m.has_password,
        }))
      );
      setAliases(
        st.email_config.aliases.map((a) => ({
          source_local_part: a.source_local_part,
          destinations_csv: a.destinations.join(", "),
        }))
      );
    }

    if (st.current_step === "CONFIRMED" || st.current_step === "CONFIRM") {
      setActiveStep("CONFIRM");
    } else if (st.current_step === "EMAIL" && st.plan_limits.includes_email) {
      setActiveStep("EMAIL");
    } else if (st.plan_limits.includes_hosting) {
      setActiveStep("WORDPRESS");
    } else {
      setActiveStep("EMAIL");
    }
  };

  useEffect(() => {
    if (!getStoredUser()) {
      router.replace("/login");
      return;
    }
    Promise.all([api.wizardCatalog(), api.getWizard(orderId)])
      .then(([cat, st]) => {
        setCatalog(cat);
        hydrateFromState(st);
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orderId]);

  const handleSaveWordPress = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.saveWizardWordPress(orderId, {
        site_title: siteTitle,
        business_name: businessName,
        description,
        business_category: category,
        template_slug: templateSlug,
        contact_name: contactName || null,
        business_address: businessAddress || null,
        contact_phone: contactPhone || null,
        contact_email: contactEmail,
        social_links: {
          facebook: facebook || null,
          instagram: instagram || null,
          whatsapp: whatsapp || null,
        },
        wp_admin_user: wpAdminUser,
        wp_admin_password: wpAdminPassword || null,
      });
      hydrateFromState(updated);
      setNotice("Configuración de WordPress guardada de forma segura.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo guardar WordPress.");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveStaticSite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!staticArchive) {
      setError("Selecciona el ZIP de tu sitio para continuar.");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.uploadStaticSite(orderId, staticArchive);
      hydrateFromState(updated);
      setStaticArchive(null);
      setNotice("ZIP validado y guardado de forma segura en el VPS de hosting.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo guardar el sitio estático.");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.saveWizardEmail(orderId, {
        mailboxes: mailboxes.map((m) => ({
          local_part: m.local_part,
          display_name: m.display_name || null,
          quota_mb: Number(m.quota_mb),
          password: m.password || null,
        })),
        aliases: aliases
          .filter((a) => a.source_local_part.trim() && a.destinations_csv.trim())
          .map((a) => ({
            source_local_part: a.source_local_part,
            destinations: a.destinations_csv
              .split(",")
              .map((d) => d.trim())
              .filter(Boolean),
          })),
      });
      hydrateFromState(updated);
      setNotice("Configuración de correo empresarial guardada de forma segura.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo guardar la configuración de correo.");
    } finally {
      setSaving(false);
    }
  };

  const handleConfirm = async () => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.confirmWizard(orderId, confirmChecked);
      hydrateFromState(updated);
      setNotice("¡Configuración confirmada! Tu aprovisionamiento quedó en cola.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo confirmar la configuración.");
    } finally {
      setSaving(false);
    }
  };

  const addQuickMailbox = (localPart: string, label: string) => {
    if (!wizard) return;
    if (mailboxes.length >= wizard.plan_limits.max_mailboxes) return;
    if (mailboxes.some((m) => m.local_part === localPart)) return;
    setMailboxes((prev) => [
      ...prev,
      {
        local_part: localPart,
        display_name: label,
        quota_mb: Math.min(1024, wizard.plan_limits.quota_per_mailbox_mb),
        password: "",
        has_password: false,
      },
    ]);
  };

  const totalAllocatedMb = mailboxes.reduce((acc, m) => acc + (Number(m.quota_mb) || 0), 0);

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50">
        <Navbar />
        <div className="mx-auto max-w-4xl px-4 py-16 text-center text-sm text-slate-500">
          Cargando wizard de configuración...
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <Navbar />
      <main className="mx-auto w-full max-w-4xl px-4 py-10 space-y-6">
        {!wizard ? (
          <div className="rounded-2xl border border-rose-200 bg-white p-8 text-center">
            <h1 className="text-xl font-bold text-slate-900">Wizard no disponible</h1>
            <p className="mt-2 text-sm text-rose-700">
              {error || "El pedido no está habilitado para configuración."}
            </p>
            <Link
              href="/dashboard"
              className="mt-5 inline-flex rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white"
            >
              Volver a Mi Panel
            </Link>
          </div>
        ) : (
          <>
            {/* Header */}
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <span className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                    Wizard de configuración post-pago
                  </span>
                  <h1 className="mt-1 text-2xl font-bold text-slate-900">
                    {wizard.subdomain_fqdn}
                  </h1>
                  <p className="text-xs text-slate-500">
                    Pedido {wizard.order_ref} • Plan {wizard.plan_name} • Estado:{" "}
                    <strong>{wizard.order_status}</strong>
                  </p>
                </div>
                <Link
                  href="/dashboard"
                  className="rounded-xl border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Guardar y salir (retomar luego)
                </Link>
              </div>

              {/* Step tabs */}
              <div className="mt-5 flex flex-wrap gap-2 border-t border-slate-100 pt-4">
                {wizard.plan_limits.includes_hosting && (
                  <button
                    type="button"
                    onClick={() => setActiveStep("WORDPRESS")}
                    className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                      activeStep === "WORDPRESS"
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    <Globe className="h-3.5 w-3.5" />
                    1. Sitio web {wizard.is_wordpress_ready ? "✓" : ""}
                  </button>
                )}
                {wizard.plan_limits.includes_email && (
                  <button
                    type="button"
                    onClick={() => setActiveStep("EMAIL")}
                    className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                      activeStep === "EMAIL"
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    <Mail className="h-3.5 w-3.5" />
                    Correo Empresarial {wizard.is_email_ready ? "✓" : ""}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setActiveStep("CONFIRM")}
                  className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                    activeStep === "CONFIRM"
                      ? "bg-indigo-600 text-white"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  <Rocket className="h-3.5 w-3.5" />
                  Resumen y Confirmación
                </button>
              </div>
            </div>

            {error && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {error}
              </div>
            )}
            {notice && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
                {notice}
              </div>
            )}

            {/* Confirmed Banner */}
            {wizard.confirmed_at && (
              <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-6 space-y-3">
                <div className="flex items-center gap-2 text-emerald-800">
                  <CheckCircle2 className="h-6 w-6" />
                  <h2 className="text-lg font-bold">¡Configuración confirmada! Tu servicio se está instalando</h2>
                </div>
                <p className="text-sm text-emerald-900">
                  Iniciamos el aprovisionamiento automático para <strong>{wizard.subdomain_fqdn}</strong>.
                  El proceso completo suele tardar entre <strong>2 y 5 minutos</strong> (pasos como
                  la propagación DNS, la instalación de WordPress y la emisión del certificado SSL HTTPS
                  toman unos minutos y son completamente normales).
                </p>
                <div className="pt-1">
                  <Link
                    href="/dashboard"
                    className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800 transition"
                  >
                    Ver progreso paso a paso en mi panel →
                  </Link>
                </div>
              </div>
            )}

            {/* Step: WordPress or static website */}
            {activeStep === "WORDPRESS" && wizard.plan_limits.includes_hosting && (
              <div className="space-y-4">
              {!wizard.confirmed_at && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <button type="button" onClick={() => setSiteMode("WORDPRESS")} className={`rounded-2xl border p-4 text-left ${siteMode === "WORDPRESS" ? "border-indigo-600 bg-indigo-50 ring-2 ring-indigo-600/20" : "border-slate-200 bg-white"}`}>
                    <span className="block text-sm font-bold text-slate-900">WordPress administrado</span>
                    <span className="mt-1 block text-xs text-slate-600">Instalación lista para personalizar desde WordPress.</span>
                  </button>
                  <button type="button" onClick={() => setSiteMode("STATIC")} className={`rounded-2xl border p-4 text-left ${siteMode === "STATIC" ? "border-indigo-600 bg-indigo-50 ring-2 ring-indigo-600/20" : "border-slate-200 bg-white"}`}>
                    <span className="block text-sm font-bold text-slate-900">Subir mi sitio propio</span>
                    <span className="mt-1 block text-xs text-slate-600">Publica HTML, CSS, JavaScript e imágenes en un ZIP.</span>
                  </button>
                </div>
              )}
              {siteMode === "STATIC" ? (
                <form onSubmit={handleSaveStaticSite} className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">Subir sitio estático</h2>
                    <p className="text-xs text-slate-500">ZIP de hasta 25 MB, con index.html en la raíz. Se permiten archivos estáticos; no PHP ni scripts de servidor.</p>
                  </div>
                  <input type="file" accept=".zip,application/zip" required disabled={Boolean(wizard.confirmed_at)} onChange={(e) => setStaticArchive(e.target.files?.[0] || null)} className="block w-full rounded-xl border border-slate-300 p-3 text-sm" />
                  {wizard.static_site_ready && <p className="text-sm text-emerald-700">Sitio listo: {wizard.static_site_file_count} archivos validados. Puedes subir otro ZIP antes de confirmar.</p>}
                  {!wizard.confirmed_at && <button type="submit" disabled={saving || !staticArchive} className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50"><Save className="h-4 w-4" />{saving ? "Validando y subiendo..." : "Subir y continuar"}</button>}
                </form>
              ) : (
              <form
                onSubmit={handleSaveWordPress}
                className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-5"
              >
                <div>
                  <h2 className="text-lg font-bold text-slate-900">
                    Configuración de WordPress
                  </h2>
                  <p className="text-xs text-slate-500">
                    Estos datos personalizarán tu sitio inicial en {wizard.subdomain_fqdn}.
                  </p>
                </div>

                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Título del sitio *
                    </label>
                    <input
                      type="text"
                      required
                      disabled={Boolean(wizard.confirmed_at)}
                      value={siteTitle}
                      onChange={(e) => setSiteTitle(e.target.value)}
                      placeholder="Ej. Ferretería El Sol"
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Nombre del negocio *
                    </label>
                    <input
                      type="text"
                      required
                      disabled={Boolean(wizard.confirmed_at)}
                      value={businessName}
                      onChange={(e) => setBusinessName(e.target.value)}
                      placeholder="Ferretería El Sol SAC"
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Categoría comercial *
                    </label>
                    <select
                      value={category}
                      disabled={Boolean(wizard.confirmed_at)}
                      onChange={(e) => setCategory(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    >
                      {catalog.categories.map((c) => (
                        <option key={c.code} value={c.code}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Correo de contacto *
                    </label>
                    <input
                      type="email"
                      required
                      disabled={Boolean(wizard.confirmed_at)}
                      value={contactEmail}
                      onChange={(e) => setContactEmail(e.target.value)}
                      placeholder={`contacto@${wizard.subdomain_fqdn}`}
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Descripción del negocio
                    </label>
                    <textarea
                      rows={2}
                      disabled={Boolean(wizard.confirmed_at)}
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      placeholder="Breve descripción de productos o servicios..."
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                </div>

                {/* Authorized Templates */}
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-2">
                    Plantilla inicial autorizada *
                  </label>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {catalog.templates.map((tpl) => (
                      <button
                        key={tpl.slug}
                        type="button"
                        disabled={Boolean(wizard.confirmed_at)}
                        onClick={() => setTemplateSlug(tpl.slug)}
                        className={`rounded-xl border p-3.5 text-left transition ${
                          templateSlug === tpl.slug
                            ? "border-indigo-600 bg-indigo-50 ring-2 ring-indigo-600/20"
                            : "border-slate-200 hover:border-slate-300"
                        }`}
                      >
                        <p className="text-sm font-bold text-slate-900">{tpl.name}</p>
                        <p className="mt-1 text-xs text-slate-600">{tpl.description}</p>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Contact & Social */}
                <div className="grid gap-4 sm:grid-cols-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Teléfono
                    </label>
                    <input
                      type="text"
                      disabled={Boolean(wizard.confirmed_at)}
                      value={contactPhone}
                      onChange={(e) => setContactPhone(e.target.value)}
                      placeholder="+51 999 000 000"
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Dirección comercial
                    </label>
                    <input
                      type="text"
                      disabled={Boolean(wizard.confirmed_at)}
                      value={businessAddress}
                      onChange={(e) => setBusinessAddress(e.target.value)}
                      placeholder="Av. Principal 123, Lima"
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      WhatsApp / Redes
                    </label>
                    <input
                      type="text"
                      disabled={Boolean(wizard.confirmed_at)}
                      value={whatsapp}
                      onChange={(e) => setWhatsapp(e.target.value)}
                      placeholder="+51 999 000 000"
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                </div>

                {/* WP Admin Credentials */}
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
                  <div className="flex items-center gap-2 text-xs font-bold text-slate-800">
                    <Lock className="h-4 w-4 text-indigo-600" />
                    Credenciales de acceso administrador WordPress (cifradas en reposo)
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Usuario administrador * (evitar &quot;admin&quot; o &quot;root&quot;)
                      </label>
                      <input
                        type="text"
                        required
                        disabled={Boolean(wizard.confirmed_at)}
                        value={wpAdminUser}
                        onChange={(e) => setWpAdminUser(e.target.value)}
                        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Contraseña segura (mín. 10 chars, Mayús/minús/número){" "}
                        {wizard.wp_config?.has_admin_password && (
                          <span className="text-emerald-700">• Guardada cifrada ✓</span>
                        )}
                      </label>
                      <input
                        type="password"
                        required={!wizard.wp_config?.has_admin_password}
                        disabled={Boolean(wizard.confirmed_at)}
                        value={wpAdminPassword}
                        onChange={(e) => setWpAdminPassword(e.target.value)}
                        placeholder={
                          wizard.wp_config?.has_admin_password
                            ? "Dejar vacío para mantener contraseña guardada"
                            : "Ej. MiClaveSegura2026"
                        }
                        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
                      />
                    </div>
                  </div>
                </div>

                {!wizard.confirmed_at && (
                  <button
                    type="submit"
                    disabled={saving}
                    className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    <Save className="h-4 w-4" />
                    {saving ? "Guardando..." : "Guardar WordPress y continuar"}
                  </button>
                )}
              </form>
              )}
              </div>
            )}

            {/* Step: Email */}
            {activeStep === "EMAIL" && wizard.plan_limits.includes_email && (
              <form
                onSubmit={handleSaveEmail}
                className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-5"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">
                      Configuración de Correo Empresarial
                    </h2>
                    <p className="text-xs text-slate-500">
                      Se propone info@{wizard.subdomain_fqdn} como primer buzón. Puedes cambiarlo o añadir otros dentro del límite del plan.
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2 text-xs">
                    <span className="rounded-lg bg-slate-100 px-2.5 py-1 font-semibold">
                      Buzones: {mailboxes.length}/{wizard.plan_limits.max_mailboxes}
                    </span>
                    <span
                      className={`rounded-lg px-2.5 py-1 font-semibold ${
                        totalAllocatedMb > wizard.plan_limits.total_mail_quota_mb
                          ? "bg-rose-100 text-rose-800"
                          : "bg-indigo-50 text-indigo-800"
                      }`}
                    >
                      Cuota: {totalAllocatedMb}/{wizard.plan_limits.total_mail_quota_mb} MB
                    </span>
                    <span className="rounded-lg bg-slate-100 px-2.5 py-1 font-semibold">
                      Envío: {wizard.plan_limits.hourly_send_limit}/h ·{" "}
                      {wizard.plan_limits.daily_send_limit}/día
                    </span>
                  </div>
                </div>

                {!wizard.confirmed_at && (
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="text-slate-500">Sugeridos:</span>
                    {[
                      ["contacto", "Contacto"],
                      ["ventas", "Ventas"],
                      ["administracion", "Administración"],
                      ["soporte", "Soporte"],
                    ].map(([lp, label]) => (
                      <button
                        key={lp}
                        type="button"
                        onClick={() => addQuickMailbox(lp, label)}
                        className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-medium text-indigo-700 hover:bg-indigo-100"
                      >
                        + {lp}@{wizard.subdomain_fqdn}
                      </button>
                    ))}
                  </div>
                )}

                {/* Mailboxes list */}
                <div className="space-y-3">
                  {mailboxes.map((mb, idx) => (
                    <div
                      key={idx}
                      className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 sm:grid-cols-12 items-end"
                    >
                      <div className="sm:col-span-4">
                        <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                          Dirección de correo *
                        </label>
                        <div className="flex items-center rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs">
                          <input
                            type="text"
                            required
                            disabled={Boolean(wizard.confirmed_at)}
                            value={mb.local_part}
                            onChange={(e) => {
                              const next = [...mailboxes];
                              next[idx] = { ...next[idx], local_part: e.target.value };
                              setMailboxes(next);
                            }}
                            className="w-full outline-none font-mono"
                            placeholder="ventas"
                          />
                          <span className="text-slate-400 font-mono shrink-0">
                            @{wizard.subdomain_fqdn}
                          </span>
                        </div>
                      </div>

                      <div className="sm:col-span-2">
                        <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                          Cuota (MB)
                        </label>
                        <input
                          type="number"
                          min={128}
                          max={wizard.plan_limits.quota_per_mailbox_mb}
                          disabled={Boolean(wizard.confirmed_at)}
                          value={mb.quota_mb}
                          onChange={(e) => {
                            const next = [...mailboxes];
                            next[idx] = { ...next[idx], quota_mb: Number(e.target.value) };
                            setMailboxes(next);
                          }}
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                        />
                      </div>

                      <div className="sm:col-span-5">
                        <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                          Contraseña segura{" "}
                          {mb.has_password && (
                            <span className="text-emerald-700">• Cifrada ✓</span>
                          )}
                        </label>
                        <input
                          type="password"
                          required={!mb.has_password}
                          disabled={Boolean(wizard.confirmed_at)}
                          value={mb.password}
                          onChange={(e) => {
                            const next = [...mailboxes];
                            next[idx] = { ...next[idx], password: e.target.value };
                            setMailboxes(next);
                          }}
                          placeholder={
                            mb.has_password ? "Vacío = mantener actual" : "Mín. 10 chars, Mayús + núm"
                          }
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                        />
                      </div>

                      <div className="sm:col-span-1 flex justify-end">
                        {!wizard.confirmed_at && mailboxes.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setMailboxes((prev) => prev.filter((_, i) => i !== idx))}
                            className="rounded-lg p-1.5 text-rose-600 hover:bg-rose-50"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {!wizard.confirmed_at && mailboxes.length < wizard.plan_limits.max_mailboxes && (
                  <button
                    type="button"
                    onClick={() =>
                      setMailboxes((prev) => [
                        ...prev,
                        {
                          local_part: "",
                          display_name: "",
                          quota_mb: Math.min(1024, wizard.plan_limits.quota_per_mailbox_mb),
                          password: "",
                          has_password: false,
                        },
                      ])
                    }
                    className="inline-flex items-center gap-1.5 rounded-xl border border-dashed border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Agregar buzón
                  </button>
                )}

                {/* Aliases */}
                <div className="border-t border-slate-200 pt-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-bold text-slate-800">
                      Alias de correo (opcional, máx. {wizard.plan_limits.max_aliases})
                    </h3>
                    {!wizard.confirmed_at && aliases.length < wizard.plan_limits.max_aliases && (
                      <button
                        type="button"
                        onClick={() =>
                          setAliases((prev) => [
                            ...prev,
                            { source_local_part: "", destinations_csv: "" },
                          ])
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        <Plus className="h-3 w-3" /> Agregar alias
                      </button>
                    )}
                  </div>
                  {aliases.map((al, idx) => (
                    <div key={idx} className="grid gap-2 sm:grid-cols-12 items-center">
                      <div className="sm:col-span-5 flex items-center rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                        <input
                          type="text"
                          disabled={Boolean(wizard.confirmed_at)}
                          value={al.source_local_part}
                          onChange={(e) => {
                            const next = [...aliases];
                            next[idx] = { ...next[idx], source_local_part: e.target.value };
                            setAliases(next);
                          }}
                          placeholder="info"
                          className="w-full outline-none font-mono"
                        />
                        <span className="text-slate-400 font-mono">@{wizard.subdomain_fqdn}</span>
                      </div>
                      <div className="sm:col-span-6">
                        <input
                          type="text"
                          disabled={Boolean(wizard.confirmed_at)}
                          value={al.destinations_csv}
                          onChange={(e) => {
                            const next = [...aliases];
                            next[idx] = { ...next[idx], destinations_csv: e.target.value };
                            setAliases(next);
                          }}
                          placeholder={`contacto@${wizard.subdomain_fqdn}`}
                          className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                        />
                      </div>
                      <div className="sm:col-span-1 flex justify-end">
                        {!wizard.confirmed_at && (
                          <button
                            type="button"
                            onClick={() => setAliases((prev) => prev.filter((_, i) => i !== idx))}
                            className="rounded-lg p-1.5 text-rose-600 hover:bg-rose-50"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {!wizard.confirmed_at && (
                  <button
                    type="submit"
                    disabled={saving}
                    className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    <Save className="h-4 w-4" />
                    {saving ? "Guardando..." : "Guardar correos y revisar resumen"}
                  </button>
                )}
              </form>
            )}

            {/* Step: Summary & Confirm */}
            {activeStep === "CONFIRM" && (
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
                <h2 className="text-lg font-bold text-slate-900">
                  Paso 5 — Resumen y Confirmación de Instalación
                </h2>

                {wizard.plan_limits.includes_hosting && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm space-y-1.5">
                    <p className="font-bold text-slate-900">Sitio web ({wizard.site_mode === "STATIC" ? "estático propio" : "WordPress"})</p>
                    {wizard.site_mode === "STATIC" ? (wizard.static_site_ready ? <p className="text-xs text-slate-600">ZIP validado: {wizard.static_site_file_count} archivos estáticos.</p> : <p className="text-xs text-amber-700">Pendiente de subir el ZIP del sitio.</p>) : wizard.wp_config ? (
                      <>
                        <p className="text-xs text-slate-600">
                          Sitio: <strong>{wizard.wp_config.site_title}</strong> (
                          {wizard.wp_config.business_name})
                        </p>
                        <p className="text-xs text-slate-600">
                          Plantilla: <code>{wizard.wp_config.template_slug}</code> • Admin:{" "}
                          <code>{wizard.wp_config.wp_admin_user}</code>
                        </p>
                      </>
                    ) : (
                      <p className="text-xs text-amber-700">Pendiente de completar.</p>
                    )}
                  </div>
                )}

                {wizard.plan_limits.includes_email && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm space-y-1.5">
                    <p className="font-bold text-slate-900">Correo Empresarial</p>
                    {wizard.email_config ? (
                      <>
                        <p className="text-xs text-slate-600">
                          Buzones ({wizard.email_config.mailboxes.length}):{" "}
                          {wizard.email_config.mailboxes.map((m) => m.email_address).join(", ")}
                        </p>
                        <p className="text-xs text-slate-600">
                          Cuota asignada: {wizard.email_config.total_allocated_mb} MB /{" "}
                          {wizard.plan_limits.total_mail_quota_mb} MB
                        </p>
                      </>
                    ) : (
                      <p className="text-xs text-amber-700">Pendiente de completar.</p>
                    )}
                  </div>
                )}

                {!wizard.confirmed_at && (
                  <div className="space-y-4 border-t border-slate-200 pt-4">
                    <label className="flex items-start gap-2.5 text-xs text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={confirmChecked}
                        onChange={(e) => setConfirmChecked(e.target.checked)}
                        className="mt-0.5 rounded border-slate-300"
                      />
                      <span>
                        Confirmo que los datos ingresados son correctos y autorizo a GON.PE a
                        iniciar el aprovisionamiento automatizado de mi subdominio{" "}
                        <strong>{wizard.subdomain_fqdn}</strong>.
                      </span>
                    </label>

                    <button
                      type="button"
                      onClick={handleConfirm}
                      disabled={saving || !wizard.can_confirm || !confirmChecked}
                      className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-6 py-3 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50 transition"
                    >
                      <ShieldCheck className="h-4 w-4" />
                      {saving
                        ? "Confirmando..."
                        : "Confirmar e iniciar aprovisionamiento automático"}
                    </button>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}
