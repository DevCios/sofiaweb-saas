import type {
  AdminCustomer,
  CustomerStatus,
  AdminDashboard,
  AdminRefundResponse,
  AuditLogItem,
  BackupItem,
  CheckoutDraft,
  CreateOrderPayload,
  CustomerServicesOverview,
  CustomerDomain,
  CustomerSummary,
  DomainContact,
  DomainOrderResponse,
  DomainQuote,
  EmailDns,
  MailboxCreatePayload,
  MailboxItem,
  MySubdomainsResponse,
  Order,
  OrderPaymentStatus,
  Payment,
  Plan,
  PlanFeature,
  PlatformBranding,
  ProvisioningJob,
  ServerItem,
  SiteDomain,
  SubdomainCheckResponse,
  SubdomainReservation,
  TokenResponse,
  UserOut,
  WizardCatalog,
  WizardState,
  WpComponentType,
  WpReleaseChannel,
  WpReleasesOverview,
  WpRolloutJob,
  WpTenantItem,
} from "@/types/api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

const ACCESS_TOKEN_KEY = "gonpe_access_token";
const REFRESH_TOKEN_KEY = "gonpe_refresh_token";
const USER_KEY = "gonpe_user";
const CHECKOUT_DRAFT_KEY = "gonpe_checkout_draft";

export function saveSession(data: TokenResponse): void {
  if (typeof window === "undefined") return;
  localStorage.setItem(ACCESS_TOKEN_KEY, data.access_token);
  localStorage.setItem(REFRESH_TOKEN_KEY, data.refresh_token);
  localStorage.setItem(USER_KEY, JSON.stringify(data.user));
}

export function clearSession(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(ACCESS_TOKEN_KEY);
}

export function getStoredUser(): UserOut | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as UserOut;
  } catch {
    return null;
  }
}

export function saveCheckoutDraft(draft: CheckoutDraft): void {
  if (typeof window === "undefined") return;
  localStorage.setItem(CHECKOUT_DRAFT_KEY, JSON.stringify(draft));
}

export function getCheckoutDraft(): CheckoutDraft | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem(CHECKOUT_DRAFT_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as CheckoutDraft;
  } catch {
    return null;
  }
}

// Domain chosen before signing in, so login/register can send the user back.
const DOMAIN_DRAFT_KEY = "gonpe_domain_draft";

export function saveDomainDraft(domain: string): void {
  if (typeof window === "undefined") return;
  localStorage.setItem(DOMAIN_DRAFT_KEY, domain);
}

export function getDomainDraft(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(DOMAIN_DRAFT_KEY);
}

export function clearDomainDraft(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem(DOMAIN_DRAFT_KEY);
}

export function clearCheckoutDraft(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem(CHECKOUT_DRAFT_KEY);
}

// One refresh at a time, shared by requests that hit 401 together.
let refreshInFlight: Promise<boolean> | null = null;

/** Swap the refresh token for a new access token (the access token lives 30 minutes). */
function refreshSession(): Promise<boolean> {
  if (typeof window === "undefined") return Promise.resolve(false);
  const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
  if (!refreshToken) return Promise.resolve(false);
  refreshInFlight ??= fetch(`${API_BASE}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
    cache: "no-store",
  })
    .then(async (res) => {
      if (!res.ok) return false;
      saveSession((await res.json()) as TokenResponse);
      return true;
    })
    .catch(() => false)
    .finally(() => {
      refreshInFlight = null;
    });
  return refreshInFlight;
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  auth = false,
  retried = false
): Promise<T> {
  const headers: Record<string, string> = { ...(options.headers as Record<string, string> | undefined) };
  if (!(typeof FormData !== "undefined" && options.body instanceof FormData)) {
    headers["Content-Type"] = headers["Content-Type"] || "application/json";
  }

  if (auth) {
    const token = getAccessToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
    cache: "no-store",
  });

  if (res.status === 401 && auth && getAccessToken()) {
    if (!retried && (await refreshSession())) {
      return apiRequest<T>(path, options, auth, true);
    }
    // Session is over: go to login; checkout/domain drafts stay saved for the way back.
    clearSession();
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.href = "/login";
    }
    throw new Error("Tu sesión expiró. Inicia sesión de nuevo.");
  }

  if (!res.ok) {
    let message = `Error ${res.status}`;
    try {
      const errBody = await res.json();
      if (typeof errBody?.detail === "string") {
        message = errBody.detail;
      } else if (Array.isArray(errBody?.detail) && errBody.detail[0]?.msg) {
        message = errBody.detail[0].msg;
      }
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(message);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const api = {
  getPublicBranding: () => apiRequest<PlatformBranding>("/branding"),
  // Public
  listPlans: () => apiRequest<Plan[]>("/plans"),
  checkSubdomain: (subdomain: string) =>
    apiRequest<SubdomainCheckResponse>("/subdomains/check", {
      method: "POST",
      body: JSON.stringify({ subdomain }),
    }),
  reserveSubdomain: (subdomain: string) =>
    apiRequest<SubdomainReservation>(
      "/subdomains/reserve",
      {
        method: "POST",
        body: JSON.stringify({ subdomain }),
      },
      Boolean(getAccessToken())
    ),

  // Auth
  register: (payload: {
    email: string;
    password: string;
    full_name: string;
    turnstile_token: string;
    business_name?: string;
    phone?: string;
  }) =>
    apiRequest<TokenResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  login: (payload: { email: string; password: string }) =>
    apiRequest<TokenResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  forgotPassword: (email: string) =>
    apiRequest<{ message: string }>("/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  resetPassword: (payload: { token: string; new_password: string }) =>
    apiRequest<{ message: string }>("/auth/reset-password", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  me: () => apiRequest<UserOut>("/auth/me", {}, true),

  // Customer
  updateProfile: (payload: {
    business_name?: string;
    phone?: string;
    document_type?: string;
    document_number?: string;
    address?: string;
  }) =>
    apiRequest<CustomerSummary>(
      "/customers/me",
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
      true
    ),
  mySubdomains: () => apiRequest<MySubdomainsResponse>("/subdomains/me", {}, true),

  // Domains (Namecheap)
  checkDomain: (domain: string) =>
    apiRequest<DomainQuote>("/domains/check", {
      method: "POST",
      body: JSON.stringify({ domain }),
    }),
  orderDomain: (domain: string, contact: DomainContact) =>
    apiRequest<DomainOrderResponse>(
      "/domains/orders",
      { method: "POST", body: JSON.stringify({ domain, contact }) },
      true
    ),
  myDomains: () => apiRequest<CustomerDomain[]>("/domains/me", {}, true),
  mySiteDomains: () => apiRequest<SiteDomain[]>("/site-domains/me", {}, true),
  checkSiteDomain: (id: string) =>
    apiRequest<SiteDomain>(`/site-domains/${id}/check`, { method: "POST" }, true),
  createOrder: (payload: CreateOrderPayload) =>
    apiRequest<Order>(
      "/orders",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      true
    ),
  myOrders: () => apiRequest<Order[]>("/orders", {}, true),
  cancelOrder: (orderId: string) =>
    apiRequest<Order>(`/orders/${orderId}/cancel`, { method: "POST" }, true),

  // Payments (PAY SOFIA)
  payOrder: (orderId: string) =>
    apiRequest<OrderPaymentStatus>(`/orders/${orderId}/pay`, { method: "POST" }, true),
  verifyOrderPaymentStatus: (orderId: string) =>
    apiRequest<OrderPaymentStatus>(`/orders/${orderId}/payment-status`, {}, true),
  retryOrderPayment: (orderId: string) =>
    apiRequest<OrderPaymentStatus>(`/orders/${orderId}/payment-attempts`, { method: "POST" }, true),
  cancelOrderPayment: (orderId: string) =>
    apiRequest<OrderPaymentStatus>(`/orders/${orderId}/payment-cancel`, { method: "POST" }, true),
  myPayments: () => apiRequest<Payment[]>("/payments/me", {}, true),

  // Wizard (Post-Payment)
  wizardCatalog: () => apiRequest<WizardCatalog>("/wizard/catalog"),
  getWizard: (orderId: string) => apiRequest<WizardState>(`/orders/${orderId}/wizard`, {}, true),
  saveWizardWordPress: (orderId: string, payload: Record<string, unknown>) =>
    apiRequest<WizardState>(
      `/orders/${orderId}/wizard/wordpress`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
      true
    ),
  uploadStaticSite: (orderId: string, archive: File) => {
    const body = new FormData();
    body.append("archive", archive);
    return apiRequest<WizardState>(`/orders/${orderId}/wizard/static-site`, { method: "POST", body }, true);
  },
  saveWizardEmail: (orderId: string, payload: Record<string, unknown>) =>
    apiRequest<WizardState>(
      `/orders/${orderId}/wizard/email`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
      true
    ),
  confirmWizard: (orderId: string, confirmInstallation: boolean) =>
    apiRequest<WizardState>(
      `/orders/${orderId}/wizard/confirm`,
      {
        method: "POST",
        body: JSON.stringify({ confirm_installation: confirmInstallation }),
      },
      true
    ),

  // Services & Provisioning
  myServices: () => apiRequest<CustomerServicesOverview>("/services/me", {}, true),
  changeMailboxPassword: (mailboxId: string, newPassword: string) =>
    apiRequest<{ status: string; email_address: string }>(
      `/mailboxes/${mailboxId}/password`,
      {
        method: "POST",
        body: JSON.stringify({ new_password: newPassword }),
      },
      true
    ),
  emailDns: (emailServiceId: string) =>
    apiRequest<EmailDns>(`/email-services/${emailServiceId}/dns`, {}, true),
  checkEmailDns: (emailServiceId: string) =>
    apiRequest<EmailDns>(`/email-services/${emailServiceId}/dns/check`, { method: "POST" }, true),
  createMailbox: (emailServiceId: string, payload: MailboxCreatePayload) =>
    apiRequest<MailboxItem>(
      `/email-services/${emailServiceId}/mailboxes`,
      { method: "POST", body: JSON.stringify(payload) },
      true
    ),
  deleteMailbox: (mailboxId: string) =>
    apiRequest<void>(`/mailboxes/${mailboxId}`, { method: "DELETE" }, true),
  refreshMailboxUsage: (emailServiceId: string) =>
    apiRequest<MailboxItem[]>(`/email-services/${emailServiceId}/usage`, { method: "POST" }, true),
  adminProvisioningJobs: () => apiRequest<ProvisioningJob[]>("/admin/provisioning-jobs", {}, true),
  adminRunProvisioningJob: (jobId: string) =>
    apiRequest<ProvisioningJob>(`/admin/provisioning-jobs/${jobId}/run`, { method: "POST" }, true),
  adminServers: () => apiRequest<ServerItem[]>("/admin/servers", {}, true),
  adminBackups: () => apiRequest<BackupItem[]>("/admin/backups", {}, true),
  adminAuditLogs: () => apiRequest<AuditLogItem[]>("/admin/audit-logs?limit=50", {}, true),

  // Admin
  adminDashboard: () => apiRequest<AdminDashboard>("/admin/dashboard", {}, true),
  adminPlans: () => apiRequest<Plan[]>("/admin/plans", {}, true),
  adminUpdatePlan: (
    planId: string,
    payload: Partial<{
      name: string;
      tagline: string;
      price_pen: string;
      includes_hosting: boolean;
      includes_email: boolean;
      features: Array<Omit<PlanFeature, "id">>;
      is_active: boolean;
      is_featured: boolean;
    }>
  ) =>
    apiRequest<Plan>(
      `/admin/plans/${planId}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
      true
    ),
  adminCustomers: () => apiRequest<AdminCustomer[]>("/admin/customers", {}, true),
  adminGetBranding: () => apiRequest<PlatformBranding>("/admin/branding", {}, true),
  adminUpdateBranding: (payload: Omit<PlatformBranding, "logo_url" | "updated_at">) =>
    apiRequest<PlatformBranding>(
      "/admin/branding",
      { method: "PUT", body: JSON.stringify(payload) },
      true
    ),
  adminUploadBrandingLogo: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiRequest<PlatformBranding>("/admin/branding/logo", { method: "POST", body: form }, true);
  },
  adminResetBrandingLogo: () =>
    apiRequest<PlatformBranding>("/admin/branding/logo", { method: "DELETE" }, true),
  adminUpdateCustomerStatus: (customerId: string, status: CustomerStatus) =>
    apiRequest<CustomerSummary>(
      `/admin/customers/${customerId}/status`,
      { method: "PATCH", body: JSON.stringify({ status }) },
      true
    ),
  adminOrders: () => apiRequest<Order[]>("/admin/orders", {}, true),
  adminPayments: () => apiRequest<Payment[]>("/admin/payments", {}, true),
  adminSyncPayment: (paymentId: string) =>
    apiRequest<OrderPaymentStatus>(`/admin/payments/${paymentId}/sync`, { method: "POST" }, true),
  adminRefundPayment: (paymentId: string, payload: { amount?: string; reason: string }) =>
    apiRequest<AdminRefundResponse>(
      `/admin/payments/${paymentId}/refund`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      true
    ),

  // Admin: WordPress Shared Core & Base Plugins (ADR-009)
  adminWpOverview: () => apiRequest<WpReleasesOverview>("/admin/wordpress/overview", {}, true),
  adminWpTenants: () => apiRequest<WpTenantItem[]>("/admin/wordpress/tenants", {}, true),
  adminWpStageCore: (payload: { version: string; locale?: string; notes?: string }) =>
    apiRequest<unknown>(
      "/admin/wordpress/releases/core",
      { method: "POST", body: JSON.stringify(payload) },
      true
    ),
  adminWpStagePlugin: (payload: {
    slug: string;
    display_name: string;
    version: string;
    is_mandatory?: boolean;
    notes?: string;
  }) =>
    apiRequest<unknown>(
      "/admin/wordpress/releases/plugins",
      { method: "POST", body: JSON.stringify(payload) },
      true
    ),
  adminWpTriggerRollout: (payload: {
    component_type: WpComponentType;
    slug: string;
    target_version: string;
    channel: WpReleaseChannel;
    activate_on_tenants?: boolean;
  }) =>
    apiRequest<WpRolloutJob>(
      "/admin/wordpress/rollouts",
      { method: "POST", body: JSON.stringify(payload) },
      true
    ),
  adminWpRollback: (rolloutId: string) =>
    apiRequest<WpRolloutJob>(
      `/admin/wordpress/rollouts/${rolloutId}/rollback`,
      { method: "POST" },
      true
    ),
  adminWpUpdateTenantChannel: (
    hostingId: string,
    payload: { channel: WpReleaseChannel; sync_now?: boolean }
  ) =>
    apiRequest<WpTenantItem>(
      `/admin/wordpress/tenants/${hostingId}/channel`,
      { method: "PATCH", body: JSON.stringify(payload) },
      true
    ),
};
