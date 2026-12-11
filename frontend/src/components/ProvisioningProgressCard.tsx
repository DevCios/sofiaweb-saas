"use client";

import { CheckCircle2, Clock, Info, Loader2, Play, ShieldAlert } from "lucide-react";

import type { ProvisioningJob, ProvisioningJobStep } from "@/types/api";

interface StepMetadata {
  label: string;
  description: string;
  estimate?: string;
  mayTakeMinutes?: boolean;
}

const STEP_CATALOG: Record<string, StepMetadata> = {
  validate_paid_order: {
    label: "Verificando pago y configuración",
    description: "Confirmamos tu pedido aprobado y los datos del asistente.",
  },
  confirm_subdomain_ownership: {
    label: "Asignando tu subdominio gon.pe",
    description: "Vinculamos el subdominio de forma exclusiva a tu cuenta.",
  },
  create_base_dns_records: {
    label: "Publicando registros DNS",
    description: "Configuramos el direccionamiento web y de correo en los servidores DNS.",
    estimate: "1–3 min de propagación",
    mayTakeMinutes: true,
  },
  create_cyberpanel_site: {
    label: "Creando espacio de hosting",
    description: "Preparamos tu servidor web aislado con PHP 8.2 en OpenLiteSpeed.",
    estimate: "~20 seg",
  },
  create_mariadb_database: {
    label: "Creando base de datos dedicada",
    description: "Aprovisionamos tu base de datos MariaDB exclusiva y segura.",
  },
  install_wordpress_wpcli: {
    label: "Instalando WordPress y plugins base",
    description: "Desplegamos WordPress optimizado con caché y protección gestionada.",
    estimate: "1–2 min",
    mayTakeMinutes: true,
  },
  configure_wordpress_site: {
    label: "Aplicando diseño y ajustes iniciales",
    description: "Configuramos el tema elegido, zona horaria, idioma y correo saliente.",
  },
  publish_static_site: {
    label: "Publicando tu sitio web estático",
    description: "Desplegamos los archivos validados de tu paquete ZIP.",
  },
  create_mailu_domain: {
    label: "Activando dominio de correo empresarial",
    description: "Registramos tu subdominio en el servidor de correo corporativo.",
  },
  create_mailu_mailboxes_and_aliases: {
    label: "Creando buzones y alias de correo",
    description: "Configuramos tus cuentas de correo y cuotas contratadas.",
  },
  publish_dkim_and_email_dns: {
    label: "Configurando seguridad SPF, DKIM y DMARC",
    description: "Publicamos las firmas criptográficas para proteger la entregabilidad.",
  },
  verify_dns_records: {
    label: "Verificando propagación DNS",
    description: "Comprobamos que todos los registros DNS estén publicados correctamente.",
    estimate: "1–3 min",
    mayTakeMinutes: true,
  },
  issue_ssl_certificate: {
    label: "Emitiendo certificado SSL HTTPS",
    description: "Validamos tu subdominio para activar el candado seguro HTTPS.",
    estimate: "1–5 min (espera DNS)",
    mayTakeMinutes: true,
  },
  verify_web_access: {
    label: "Verificando acceso seguro a tu web",
    description: "Probamos que tu sitio responda correctamente en HTTPS sin errores.",
  },
  verify_email_service: {
    label: "Verificando buzones de correo",
    description: "Comprobamos que todas tus cuentas corporativas estén activas.",
  },
  finalize_and_notify_customer: {
    label: "Activando tus servicios",
    description: "Marcamos tu subdominio, sitio web y correos como listos para usar.",
  },
};

function getStepMeta(stepName: string): StepMetadata {
  return (
    STEP_CATALOG[stepName] || {
      label: stepName.replace(/_/g, " "),
      description: "Ejecutando paso de configuración automática.",
    }
  );
}

function getJobStatusBadge(status: string): { label: string; className: string } {
  switch (status) {
    case "COMPLETED":
      return {
        label: "Completado",
        className: "bg-emerald-100 text-emerald-800 border border-emerald-200",
      };
    case "RUNNING":
      return {
        label: "Instalando ahora...",
        className: "bg-indigo-100 text-indigo-800 border border-indigo-200",
      };
    case "QUEUED":
    case "RETRYING":
      return {
        label: "En cola / Reintentando",
        className: "bg-amber-100 text-amber-800 border border-amber-200",
      };
    case "FAILED":
      return {
        label: "Requiere revisión",
        className: "bg-rose-100 text-rose-800 border border-rose-200",
      };
    default:
      return {
        label: status,
        className: "bg-slate-100 text-slate-700 border border-slate-200",
      };
  }
}

interface ProvisioningProgressCardProps {
  job: ProvisioningJob;
  subdomainFqdn?: string;
  isAdmin?: boolean;
  onRetry?: (jobId: string) => void;
  /** The customer's own domain does not point at our nameservers yet. */
  waitingForDns?: boolean;
}

export function ProvisioningProgressCard({
  job,
  subdomainFqdn,
  isAdmin = false,
  onRetry,
  waitingForDns = false,
}: ProvisioningProgressCardProps) {
  const totalSteps = job.steps.length || 1;
  const completedSteps = job.steps.filter((s) => s.status === "COMPLETED").length;
  const progressPct = Math.round((completedSteps / totalSteps) * 100);
  const currentStep: ProvisioningJobStep | undefined =
    job.steps.find((s) => s.status === "RUNNING") ||
    job.steps.find((s) => s.status === "FAILED") ||
    job.steps.find((s) => s.status === "QUEUED");
  const isInProgress =
    job.status === "QUEUED" || job.status === "RUNNING" || job.status === "RETRYING";
  const badge =
    waitingForDns && job.status === "QUEUED"
      ? { label: "Esperando tu DNS", className: "bg-amber-100 text-amber-800 border border-amber-200" }
      : getJobStatusBadge(job.status);

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-bold text-slate-900">
              {subdomainFqdn ? `Instalación de ${subdomainFqdn}` : `Trabajo ${job.id.slice(0, 8)}`}
            </h3>
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${badge.className}`}>
              {badge.label}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {completedSteps} de {totalSteps} pasos completados ({progressPct}%)
            {isAdmin && ` • Job ${job.id.slice(0, 8)} • Intentos: ${job.attempts}`}
          </p>
        </div>

        {isAdmin && job.status !== "COMPLETED" && onRetry && (
          <button
            type="button"
            onClick={() => onRetry(job.id)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <Play className="h-3.5 w-3.5" />
            Ejecutar / Reintentar
          </button>
        )}
      </div>

      {/* Progress bar */}
      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
        <div
          className={`h-full rounded-full transition-all duration-500 ${
            job.status === "COMPLETED"
              ? "bg-emerald-500"
              : job.status === "FAILED"
                ? "bg-amber-500"
                : "bg-indigo-600"
          }`}
          style={{ width: `${Math.max(progressPct, isInProgress ? 8 : 0)}%` }}
        />
      </div>

      {/* Reassuring timing banner while provisioning */}
      {isInProgress && (
        <div className="flex items-start gap-2.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2.5 text-xs text-indigo-900">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600" />
          <div className="space-y-0.5">
            <p className="font-semibold">
              Estamos configurando tu servicio automáticamente — no es un error.
            </p>
            <p className="text-indigo-800">
              El proceso completo suele tardar entre <strong>2 y 5 minutos</strong>. Pasos como la{" "}
              <strong>propagación DNS</strong>, la instalación de WordPress y la{" "}
              <strong>emisión del certificado SSL HTTPS</strong> pueden demorar unos minutos mientras
              se validan externamente. Esta pantalla se actualiza automáticamente.
            </p>
          </div>
        </div>
      )}

      {/* Calm customer notice vs full technical error for admin */}
      {job.status === "FAILED" && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div className="space-y-1">
            {isAdmin ? (
              <p className="font-medium text-rose-800">{job.error_summary}</p>
            ) : (
              <>
                <p className="font-semibold">
                  Un paso de verificación externa (como DNS o certificado SSL) está tomando más tiempo de lo habitual.
                </p>
                <p className="text-amber-900">
                  Tus datos y tu pago están completamente seguros. Nuestro sistema reintentará
                  automáticamente o el equipo técnico completará la activación en breve sin necesidad
                  de volver a comprar.
                </p>
              </>
            )}
          </div>
        </div>
      )}

      {/* Current active step highlight */}
      {currentStep && job.status !== "COMPLETED" && (
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
          <p className="font-semibold text-slate-800">
            Paso actual ({currentStep.step_order}/{totalSteps}): {getStepMeta(currentStep.step_name).label}
          </p>
          <p className="mt-0.5 text-slate-600">{getStepMeta(currentStep.step_name).description}</p>
        </div>
      )}

      {/* Detailed step-by-step list */}
      <div className="grid gap-1.5 sm:grid-cols-2">
        {job.steps.map((s) => {
          const meta = getStepMeta(s.step_name);
          const isDone = s.status === "COMPLETED";
          const isRunning = s.status === "RUNNING";
          const isFailed = s.status === "FAILED";
          return (
            <div
              key={s.id}
              className={`flex items-start gap-2 rounded-lg border px-2.5 py-2 text-xs ${
                isDone
                  ? "border-emerald-200 bg-emerald-50/70 text-emerald-900"
                  : isRunning
                    ? "border-indigo-300 bg-indigo-50 text-indigo-950"
                    : isFailed
                      ? "border-rose-200 bg-rose-50 text-rose-900"
                      : "border-slate-200 bg-slate-50/60 text-slate-600"
              }`}
            >
              {isDone ? (
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              ) : isRunning ? (
                <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-indigo-600" />
              ) : isFailed ? (
                <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
              ) : (
                <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
              )}
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <span className="font-semibold leading-tight">
                    {s.step_order}. {meta.label}
                  </span>
                  {meta.mayTakeMinutes && !isDone && (
                    <span className="rounded bg-white/80 px-1.5 py-0.5 text-[10px] font-medium text-slate-600 border border-slate-200">
                      {meta.estimate}
                    </span>
                  )}
                </div>
                {isAdmin && (
                  <span className="block font-mono text-[10px] opacity-70">{s.step_name}</span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
