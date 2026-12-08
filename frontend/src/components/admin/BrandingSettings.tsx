"use client";

import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { ImagePlus, RotateCcw, Save, UploadCloud } from "lucide-react";

import { useBranding } from "@/components/BrandingProvider";
import { api } from "@/lib/api";
import type { PlatformBranding } from "@/types/api";

type BrandingForm = Omit<PlatformBranding, "logo_url" | "updated_at" | "support_email" | "support_url"> & {
  support_email: string;
  support_url: string;
};

const DEFAULT_FORM: BrandingForm = {
  brand_name: "GON.PE",
  tagline: "Dominio y hosting",
  primary_color: "#4f39f6",
  accent_color: "#111827",
  support_email: "",
  support_url: "",
  footer_text: "Plataforma SaaS de dominios, hosting web y correo empresarial.",
};

export function BrandingSettings({ canEdit }: { canEdit: boolean }) {
  const { refreshBranding } = useBranding();
  const [form, setForm] = useState<BrandingForm>(DEFAULT_FORM);
  const [logoUrl, setLogoUrl] = useState("/gonpe-logo.png");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    api.adminGetBranding()
      .then((value) => {
        if (!active) return;
        setForm({
          brand_name: value.brand_name,
          tagline: value.tagline,
          primary_color: value.primary_color,
          accent_color: value.accent_color,
          support_email: value.support_email || "",
          support_url: value.support_url || "",
          footer_text: value.footer_text,
        });
        setLogoUrl(value.logo_url);
      })
      .catch((error: Error) => active && setNotice(error.message))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, []);

  const update = <K extends keyof BrandingForm>(key: K, value: BrandingForm[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const handleSave = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!canEdit) return;
    setSaving(true);
    setNotice(null);
    try {
      const value = await api.adminUpdateBranding({
        ...form,
        support_email: form.support_email.trim() || null,
        support_url: form.support_url.trim() || null,
      });
      setLogoUrl(value.logo_url);
      await refreshBranding();
      setNotice("La marca de esta instalación se actualizó correctamente.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "No se pudo guardar la marca.");
    } finally {
      setSaving(false);
    }
  };

  const handleLogoUpload = async (file?: File) => {
    if (!file || !canEdit) return;
    if (!/(image\/png|image\/jpeg)/.test(file.type)) {
      setNotice("El logo debe ser una imagen PNG o JPEG.");
      return;
    }
    setUploading(true);
    setNotice(null);
    try {
      const value = await api.adminUploadBrandingLogo(file);
      setLogoUrl(value.logo_url);
      await refreshBranding();
      setNotice("Logo actualizado correctamente.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "No se pudo subir el logo.");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const handleResetLogo = async () => {
    if (!canEdit) return;
    setNotice(null);
    try {
      const value = await api.adminResetBrandingLogo();
      setLogoUrl(value.logo_url);
      await refreshBranding();
      setNotice("Se restauró el logo incluido en la plataforma.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "No se pudo restaurar el logo.");
    }
  };

  const handleResetFields = () => {
    setForm(DEFAULT_FORM);
    setNotice("Valores iniciales cargados en el formulario; guarda para aplicarlos.");
  };

  if (loading) return <div className="rounded-2xl border border-slate-200 bg-white p-6">Cargando configuración de marca…</div>;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="mb-6">
        <h2 className="text-xl font-bold text-slate-900">Marca y apariencia</h2>
        <p className="mt-1 text-sm text-slate-600">
          Personaliza esta instalación. Cada copia vendida conserva su propia marca y configuración.
        </p>
      </div>

      {notice && <div role="status" className="mb-5 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-900">{notice}</div>}

      <div className="mb-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(260px,0.8fr)]">
        <div className="rounded-xl border border-slate-200 p-5">
          <p className="mb-3 text-sm font-semibold text-slate-800">Vista previa del logo</p>
          <div className="flex min-h-28 items-center justify-center rounded-lg bg-slate-50 p-4">
            <Image src={logoUrl} alt="Vista previa del logo" width={2180} height={730} unoptimized className="max-h-20 w-auto max-w-full object-contain" />
          </div>
          {canEdit && (
            <div className="mt-4 flex flex-wrap gap-2">
              <input ref={fileInput} type="file" accept="image/png,image/jpeg" className="hidden" onChange={(event) => void handleLogoUpload(event.target.files?.[0])} />
              <button type="button" disabled={uploading} onClick={() => fileInput.current?.click()} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">
                <UploadCloud className="h-4 w-4" /> {uploading ? "Subiendo…" : "Cambiar logo"}
              </button>
              <button type="button" onClick={() => void handleResetLogo()} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                <RotateCcw className="h-4 w-4" /> Restaurar logo inicial
              </button>
            </div>
          )}
          <p className="mt-2 text-xs text-slate-500">PNG o JPEG, máximo 2 MB. El archivo se guarda en el volumen persistente de esta plataforma.</p>
        </div>

        <div className="rounded-xl border border-slate-200 p-5">
          <p className="mb-3 text-sm font-semibold text-slate-800">Ejemplo en la plataforma</p>
          <div className="flex items-center gap-3 rounded-lg border border-slate-200 p-3">
            <ImagePlus className="h-5 w-5 shrink-0" style={{ color: form.primary_color }} />
            <div className="min-w-0">
              <p className="truncate font-bold text-slate-900">{form.brand_name || "Nombre de plataforma"}</p>
              <p className="truncate text-sm text-slate-500">{form.tagline || "Lema"}</p>
            </div>
          </div>
          <div className="mt-4 flex gap-2">
            <span className="h-8 flex-1 rounded-lg" style={{ backgroundColor: form.primary_color }} />
            <span className="h-8 flex-1 rounded-lg" style={{ backgroundColor: form.accent_color }} />
          </div>
        </div>
      </div>

      <form onSubmit={handleSave} className="space-y-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block text-sm font-medium text-slate-700">Nombre de la plataforma
            <input required maxLength={80} disabled={!canEdit} value={form.brand_name} onChange={(event) => update("brand_name", event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-100" />
          </label>
          <label className="block text-sm font-medium text-slate-700">Lema
            <input required maxLength={160} disabled={!canEdit} value={form.tagline} onChange={(event) => update("tagline", event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-100" />
          </label>
          <label className="block text-sm font-medium text-slate-700">Color principal
            <span className="mt-1.5 flex gap-2"><input type="color" disabled={!canEdit} value={form.primary_color} onChange={(event) => update("primary_color", event.target.value)} className="h-11 w-14 rounded border border-slate-300 p-1 disabled:opacity-50" /><input required pattern="^#[0-9a-fA-F]{6}$" disabled={!canEdit} value={form.primary_color} onChange={(event) => update("primary_color", event.target.value)} className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-slate-900 outline-none focus:border-indigo-500 disabled:bg-slate-100" /></span>
          </label>
          <label className="block text-sm font-medium text-slate-700">Color de contraste
            <span className="mt-1.5 flex gap-2"><input type="color" disabled={!canEdit} value={form.accent_color} onChange={(event) => update("accent_color", event.target.value)} className="h-11 w-14 rounded border border-slate-300 p-1 disabled:opacity-50" /><input required pattern="^#[0-9a-fA-F]{6}$" disabled={!canEdit} value={form.accent_color} onChange={(event) => update("accent_color", event.target.value)} className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-slate-900 outline-none focus:border-indigo-500 disabled:bg-slate-100" /></span>
            <span className="mt-1 block text-xs font-normal text-slate-500">Se usa en textos y controles oscuros; elige un tono oscuro para conservar contraste.</span>
          </label>
          <label className="block text-sm font-medium text-slate-700">Correo de soporte
            <input type="email" maxLength={254} disabled={!canEdit} value={form.support_email || ""} onChange={(event) => update("support_email", event.target.value)} placeholder="soporte@tu-dominio.com" className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-slate-900 outline-none focus:border-indigo-500 disabled:bg-slate-100" />
          </label>
          <label className="block text-sm font-medium text-slate-700">URL de soporte
            <input type="url" maxLength={500} disabled={!canEdit} value={form.support_url || ""} onChange={(event) => update("support_url", event.target.value)} placeholder="https://ayuda.tu-dominio.com" className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-slate-900 outline-none focus:border-indigo-500 disabled:bg-slate-100" />
          </label>
        </div>
        <label className="block text-sm font-medium text-slate-700">Texto del pie de página
          <textarea required rows={3} maxLength={500} disabled={!canEdit} value={form.footer_text} onChange={(event) => update("footer_text", event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-slate-900 outline-none focus:border-indigo-500 disabled:bg-slate-100" />
        </label>
        {canEdit && <div className="flex flex-wrap gap-3">
          <button type="submit" disabled={saving} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"><Save className="h-4 w-4" />{saving ? "Guardando…" : "Guardar personalización"}</button>
          <button type="button" onClick={handleResetFields} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><RotateCcw className="h-4 w-4" />Restaurar campos iniciales</button>
        </div>}
        {!canEdit && <p className="text-sm text-slate-500">Tu rol puede consultar estos ajustes, pero no modificarlos.</p>}
      </form>
    </section>
  );
}
