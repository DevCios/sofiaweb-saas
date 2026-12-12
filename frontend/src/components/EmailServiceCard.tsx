"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, Clock, Copy, Plus, RefreshCw, Trash2 } from "lucide-react";

import { api } from "@/lib/api";
import type { EmailDns, EmailService, MailboxItem } from "@/types/api";

function formatDate(value: string | null): string {
  if (!value) return "";
  return new Date(value).toLocaleString("es-PE", { dateStyle: "short", timeStyle: "short" });
}

function StatusBadge({ label, ok }: { label: string; ok: boolean }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 ${
        ok ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"
      }`}
    >
      {ok ? <CheckCircle2 className="h-3 w-3" /> : <Clock className="h-3 w-3" />}
      {label}
    </span>
  );
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      aria-label={`Copiar ${label}`}
      onClick={() => {
        navigator.clipboard?.writeText(value).then(
          () => {
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          },
          () => undefined
        );
      }}
      className="inline-flex shrink-0 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
    >
      {copied ? <CheckCircle2 className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
      {copied ? "Copiado" : "Copiar"}
    </button>
  );
}

/** Records the customer must add at their own DNS provider (email-only domains). */
function CustomerDnsRecords({ service }: { service: EmailService }) {
  const [dns, setDns] = useState<EmailDns | null>(null);
  const [checking, setChecking] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    api
      .emailDns(service.id)
      .then(setDns)
      .catch((err) => setMessage(err instanceof Error ? err.message : "No se pudieron cargar los registros."));
  }, [service.id]);

  const handleCheck = async () => {
    setChecking(true);
    setMessage(null);
    try {
      const updated = await api.checkEmailDns(service.id);
      setDns(updated);
      setMessage(
        updated.all_verified
          ? "¡Todo listo! Tu dominio ya envía y recibe correo con nosotros."
          : "Aún faltan registros. Los cambios de DNS pueden tardar unas horas; lo revisamos solos cada 10 minutos."
      );
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "No se pudo verificar ahora.");
    } finally {
      setChecking(false);
    }
  };

  if (!dns) {
    return message ? <p className="text-xs text-rose-700">{message}</p> : null;
  }

  return (
    <div className="rounded-xl border border-sky-200 bg-sky-50/60 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm font-bold text-slate-900">
            {dns.all_verified ? "Registros DNS configurados" : "Agrega estos registros en tu proveedor de dominio"}
          </p>
          <p className="mt-0.5 text-xs text-slate-600">
            Entra al panel donde administras <strong>{dns.domain_name}</strong> (Namecheap, GoDaddy,
            Cloudflare…), sección DNS, y crea cada registro. Si ya existe un MX o un SPF, reemplázalo.
          </p>
        </div>
        <button
          type="button"
          onClick={handleCheck}
          disabled={checking}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${checking ? "animate-spin" : ""}`} />
          {checking ? "Verificando..." : "Verificar ahora"}
        </button>
      </div>

      <ul className="mt-3 space-y-2">
        {dns.records.map((r) => (
          <li key={r.key} className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-semibold text-slate-800">
                {r.key === "SPF" || r.key === "DMARC" || r.key === "DKIM" ? `${r.key} · ` : ""}
                Tipo <span className="font-mono">{r.record_type}</span>
                {r.priority !== null && (
                  <>
                    {" "}
                    · Prioridad <span className="font-mono">{r.priority}</span>
                  </>
                )}
              </p>
              <StatusBadge label={r.verified ? "Encontrado" : "Pendiente"} ok={r.verified} />
            </div>
            <div className="mt-2 grid gap-2 sm:grid-cols-[8rem_1fr]">
              <span className="text-slate-500">Host / Nombre</span>
              <div className="flex min-w-0 items-center gap-2">
                <code className="min-w-0 flex-1 truncate rounded bg-slate-100 px-2 py-1 font-mono">{r.host}</code>
                <CopyButton value={r.host} label={`host ${r.key}`} />
              </div>
              <span className="text-slate-500">Valor</span>
              <div className="flex min-w-0 items-start gap-2">
                <code className="min-w-0 flex-1 break-all rounded bg-slate-100 px-2 py-1 font-mono">{r.value}</code>
                <CopyButton value={r.value} label={`valor ${r.key}`} />
              </div>
            </div>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[11px] text-slate-500">
        Si tu proveedor pide el nombre completo, usa el host seguido de {dns.domain_name} (por ejemplo{" "}
        <span className="font-mono">_dmarc.{dns.domain_name}</span>). &quot;@&quot; significa el dominio
        mismo.
        {dns.dns_checked_at && ` Última revisión: ${formatDate(dns.dns_checked_at)}.`}
      </p>
      {message && <p className="mt-2 text-xs font-medium text-slate-700">{message}</p>}
    </div>
  );
}

function NewMailboxForm({
  service,
  usedQuota,
  onCreated,
}: {
  service: EmailService;
  usedQuota: number;
  onCreated: (mailbox: MailboxItem) => void;
}) {
  const free = Math.max(0, service.total_quota_mb - usedQuota);
  const maxQuota = Math.min(service.quota_per_mailbox_mb, free);
  const [localPart, setLocalPart] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [quota, setQuota] = useState(Math.min(1024, maxQuota));
  const [password, setPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setQuota((q) => Math.min(Math.max(q, 128), maxQuota));
  }, [maxQuota]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const mailbox = await api.createMailbox(service.id, {
        local_part: localPart.trim().toLowerCase(),
        display_name: displayName.trim() || undefined,
        quota_mb: quota,
        password,
      });
      setLocalPart("");
      setDisplayName("");
      setPassword("");
      onCreated(mailbox);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo crear el buzón.");
    } finally {
      setSaving(false);
    }
  };

  const input = "w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs";
  return (
    <form onSubmit={handleSubmit} className="rounded-lg border border-dashed border-slate-300 p-3 text-xs">
      <p className="font-semibold text-slate-800">Nuevo buzón</p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <label className="block">
          <span className="text-slate-500">Dirección</span>
          <div className="mt-0.5 flex items-center gap-1">
            <input
              required
              value={localPart}
              onChange={(e) => setLocalPart(e.target.value)}
              placeholder="ventas"
              pattern="[a-zA-Z0-9]([a-zA-Z0-9._\-]*[a-zA-Z0-9])?"
              maxLength={64}
              className={input}
            />
            <span className="shrink-0 font-mono text-slate-500">@{service.domain_name}</span>
          </div>
        </label>
        <label className="block">
          <span className="text-slate-500">Nombre visible (opcional)</span>
          <input
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder="Ventas"
            maxLength={120}
            className={`mt-0.5 ${input}`}
          />
        </label>
        <label className="block">
          <span className="text-slate-500">Espacio: {quota} MB (máx. {maxQuota} MB)</span>
          <input
            type="range"
            min={Math.min(128, maxQuota)}
            max={maxQuota}
            step={128}
            value={quota}
            onChange={(e) => setQuota(Number(e.target.value))}
            className="mt-2 w-full accent-indigo-600"
          />
        </label>
        <label className="block">
          <span className="text-slate-500">Contraseña (mín. 10, con mayúscula, minúscula y número)</span>
          <input
            required
            type="password"
            autoComplete="new-password"
            minLength={10}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={`mt-0.5 ${input}`}
          />
        </label>
      </div>
      {error && <p className="mt-2 text-rose-700">{error}</p>}
      <button
        type="submit"
        disabled={saving || maxQuota < 128}
        className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
      >
        <Plus className="h-3.5 w-3.5" />
        {saving ? "Creando..." : "Crear buzón"}
      </button>
    </form>
  );
}

/** One email domain: DNS status, mailboxes (create, delete, password, usage). */
export function EmailServiceCard({
  service,
  onChanged,
  onMessage,
}: {
  service: EmailService;
  onChanged: (service: EmailService) => void;
  onMessage: (message: string) => void;
}) {
  const [passwords, setPasswords] = useState<Record<string, string>>({});
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  const mailboxes = service.mailboxes;
  const usedQuota = mailboxes.reduce((sum, m) => sum + m.quota_mb, 0);
  const usedSpace = mailboxes.reduce((sum, m) => sum + m.used_mb, 0);
  const canAdd =
    service.status === "ACTIVE" && mailboxes.length < service.max_mailboxes && service.total_quota_mb - usedQuota >= 128;
  const dnsOk = service.mx_verified && service.spf_verified && service.dkim_verified && service.dmarc_verified;

  const handlePassword = async (mb: MailboxItem) => {
    const pw = (passwords[mb.id] || "").trim();
    if (pw.length < 10) {
      onMessage("La nueva contraseña debe tener al menos 10 caracteres (mayúscula, minúscula y número).");
      return;
    }
    setBusy(mb.id);
    try {
      const res = await api.changeMailboxPassword(mb.id, pw);
      setPasswords((prev) => ({ ...prev, [mb.id]: "" }));
      onMessage(`Contraseña actualizada para ${res.email_address}.`);
    } catch (err) {
      onMessage(err instanceof Error ? err.message : "No se pudo actualizar la contraseña.");
    } finally {
      setBusy(null);
    }
  };

  const handleDelete = async (mb: MailboxItem) => {
    setBusy(mb.id);
    try {
      await api.deleteMailbox(mb.id);
      onChanged({ ...service, mailboxes: mailboxes.filter((m) => m.id !== mb.id) });
      onMessage(`Se eliminó ${mb.email_address} y todos sus correos.`);
    } catch (err) {
      onMessage(err instanceof Error ? err.message : "No se pudo eliminar el buzón.");
    } finally {
      setBusy(null);
      setConfirmDelete(null);
    }
  };

  const handleUsage = async () => {
    setBusy("usage");
    try {
      const updated = await api.refreshMailboxUsage(service.id);
      onChanged({ ...service, mailboxes: updated });
    } catch (err) {
      onMessage(err instanceof Error ? err.message : "No se pudo leer el espacio usado.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="font-mono font-bold text-slate-900">@{service.domain_name}</p>
          <p className="text-xs text-slate-500">
            {mailboxes.length} de {service.max_mailboxes} buzones · {usedSpace} MB usados de{" "}
            {service.total_quota_mb} MB · Envío: {service.hourly_send_limit}/h, {service.daily_send_limit}/día
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5 text-[11px] font-semibold">
          <StatusBadge label="MX" ok={service.mx_verified} />
          <StatusBadge label="SPF" ok={service.spf_verified} />
          <StatusBadge label="DKIM" ok={service.dkim_verified} />
          <StatusBadge label="DMARC" ok={service.dmarc_verified} />
        </div>
      </div>

      {!service.dns_managed && service.status === "ACTIVE" && <CustomerDnsRecords service={service} />}
      {service.dns_managed && !dnsOk && service.status === "ACTIVE" && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
          Estamos terminando de configurar los registros de correo de tu dominio; no tienes que hacer nada.
        </p>
      )}

      <div className="space-y-2">
        {mailboxes.map((mb) => (
          <div
            key={mb.id}
            className="flex flex-col gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs lg:flex-row lg:items-center lg:justify-between"
          >
            <div className="min-w-0">
              <p className="truncate font-mono font-semibold text-slate-900">{mb.email_address}</p>
              <p className="text-slate-500">
                {mb.used_mb} / {mb.quota_mb} MB{mb.display_name ? ` · ${mb.display_name}` : ""}
              </p>
            </div>
            {confirmDelete === mb.id ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-rose-700">¿Eliminar este buzón y todos sus correos? No se puede deshacer.</span>
                <button
                  type="button"
                  disabled={busy === mb.id}
                  onClick={() => handleDelete(mb)}
                  className="rounded-lg bg-rose-600 px-3 py-1 font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                >
                  {busy === mb.id ? "Eliminando..." : "Sí, eliminar"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDelete(null)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1 font-semibold text-slate-700"
                >
                  Cancelar
                </button>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <input
                  type="password"
                  autoComplete="new-password"
                  aria-label={`Nueva contraseña para ${mb.email_address}`}
                  placeholder="Nueva contraseña (mín. 10)"
                  value={passwords[mb.id] || ""}
                  onChange={(e) => setPasswords((prev) => ({ ...prev, [mb.id]: e.target.value }))}
                  className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs"
                />
                <button
                  type="button"
                  disabled={busy === mb.id}
                  onClick={() => handlePassword(mb)}
                  className="rounded-lg bg-slate-900 px-3 py-1 font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  Cambiar clave
                </button>
                <button
                  type="button"
                  aria-label={`Eliminar ${mb.email_address}`}
                  onClick={() => setConfirmDelete(mb.id)}
                  className="rounded-lg border border-slate-300 bg-white p-1.5 text-slate-500 hover:border-rose-300 hover:text-rose-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {canAdd && !showForm && (
          <button
            type="button"
            onClick={() => setShowForm(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <Plus className="h-3.5 w-3.5" />
            Agregar buzón
          </button>
        )}
        {mailboxes.length > 0 && (
          <button
            type="button"
            onClick={handleUsage}
            disabled={busy === "usage"}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy === "usage" ? "animate-spin" : ""}`} />
            Actualizar espacio usado
          </button>
        )}
        {!canAdd && service.status === "ACTIVE" && mailboxes.length >= service.max_mailboxes && (
          <span className="text-xs text-slate-500">
            Llegaste al máximo de {service.max_mailboxes} buzones de tu plan.
          </span>
        )}
      </div>

      {showForm && canAdd && (
        <NewMailboxForm
          service={service}
          usedQuota={usedQuota}
          onCreated={(mailbox) => {
            setShowForm(false);
            onChanged({ ...service, mailboxes: [...mailboxes, mailbox] });
            onMessage(`Buzón ${mailbox.email_address} creado. Ya puedes entrar al Webmail.`);
          }}
        />
      )}
    </div>
  );
}
