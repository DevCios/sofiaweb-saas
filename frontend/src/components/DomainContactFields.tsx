"use client";

import type { DomainContact, UserOut } from "@/types/api";

export const COUNTRIES: { code: string; name: string; dial: string }[] = [
  { code: "PE", name: "Perú", dial: "51" },
  { code: "AR", name: "Argentina", dial: "54" },
  { code: "BO", name: "Bolivia", dial: "591" },
  { code: "CL", name: "Chile", dial: "56" },
  { code: "CO", name: "Colombia", dial: "57" },
  { code: "EC", name: "Ecuador", dial: "593" },
  { code: "ES", name: "España", dial: "34" },
  { code: "MX", name: "México", dial: "52" },
  { code: "US", name: "Estados Unidos", dial: "1" },
];

/** Holder form state: the phone is typed without the country code. */
export type ContactForm = Omit<DomainContact, "phone"> & { phoneNumber: string };

export function emptyContact(user: UserOut | null): ContactForm {
  const [first = "", ...rest] = (user?.full_name || "").trim().split(/\s+/);
  return {
    first_name: first,
    last_name: rest.join(" "),
    organization: user?.customer?.business_name || "",
    address1: user?.customer?.address || "",
    address2: "",
    city: "",
    state_province: "",
    postal_code: "",
    country: "PE",
    phoneNumber: (user?.customer?.phone || "").replace(/\D/g, "").replace(/^51(?=9\d{8}$)/, ""),
    email: user?.email || "",
  };
}

/** Keeps only the fields the user already filled in (to merge over fresh profile data). */
export function nonEmpty(form: ContactForm): Partial<ContactForm> {
  return Object.fromEntries(
    Object.entries(form).filter(([, v]) => typeof v === "string" && v.trim() !== "")
  ) as Partial<ContactForm>;
}

/** Payload for the API, or an error message to show. */
export function toDomainContact(form: ContactForm): DomainContact | string {
  const digits = form.phoneNumber.replace(/\D/g, "");
  if (digits.length < 6) return "Ingresa un número de teléfono válido.";
  const country = COUNTRIES.find((c) => c.code === form.country) || COUNTRIES[0];
  return {
    first_name: form.first_name,
    last_name: form.last_name,
    organization: form.organization?.trim() || undefined,
    address1: form.address1,
    address2: form.address2?.trim() || undefined,
    city: form.city,
    state_province: form.state_province,
    postal_code: form.postal_code,
    country: form.country,
    phone: `+${country.dial}.${digits}`,
    email: form.email,
  };
}

const inputClass =
  "mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100";

function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <label className="block text-sm">
      <span className="font-medium text-slate-700">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export function DomainContactFields({
  value,
  onChange,
}: {
  value: ContactForm;
  onChange: (next: ContactForm) => void;
}) {
  const country = COUNTRIES.find((c) => c.code === value.country) || COUNTRIES[0];
  const set = (key: keyof ContactForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    onChange({ ...value, [key]: e.target.value });

  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Nombres">
        <input required value={value.first_name} onChange={set("first_name")} className={inputClass} />
      </Field>
      <Field label="Apellidos">
        <input required value={value.last_name} onChange={set("last_name")} className={inputClass} />
      </Field>
      <Field label="Empresa (opcional)">
        <input value={value.organization} onChange={set("organization")} className={inputClass} />
      </Field>
      <Field label="Correo electrónico" hint="Recibirás un correo para verificar al titular.">
        <input required type="email" value={value.email} onChange={set("email")} className={inputClass} />
      </Field>
      <Field label="Dirección">
        <input
          required
          minLength={3}
          value={value.address1}
          onChange={set("address1")}
          placeholder="Av. Arequipa 123"
          className={inputClass}
        />
      </Field>
      <Field label="Referencia / Dpto. (opcional)">
        <input value={value.address2} onChange={set("address2")} className={inputClass} />
      </Field>
      <Field label="Ciudad">
        <input required value={value.city} onChange={set("city")} placeholder="Lima" className={inputClass} />
      </Field>
      <Field label="Departamento / Región">
        <input
          required
          value={value.state_province}
          onChange={set("state_province")}
          placeholder="Lima"
          className={inputClass}
        />
      </Field>
      <Field label="Código postal">
        <input
          required
          value={value.postal_code}
          onChange={set("postal_code")}
          placeholder="15001"
          className={inputClass}
        />
      </Field>
      <Field label="País">
        <select value={value.country} onChange={set("country")} className={inputClass}>
          {COUNTRIES.map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Teléfono">
        <div className="mt-1 flex">
          <span className="inline-flex items-center rounded-l-xl border border-r-0 border-slate-300 bg-slate-50 px-3 text-sm text-slate-600">
            +{country.dial}
          </span>
          <input
            required
            inputMode="tel"
            value={value.phoneNumber}
            onChange={set("phoneNumber")}
            placeholder="987654321"
            className="w-full rounded-r-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
          />
        </div>
      </Field>
    </div>
  );
}
