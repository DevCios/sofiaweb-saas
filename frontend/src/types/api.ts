export type UserRole = "SUPER_ADMIN" | "ADMIN" | "SUPPORT" | "CUSTOMER";
export type CustomerStatus = "ACTIVE" | "SUSPENDED" | "CLOSED";
export type PlanType = "HOSTING" | "EMAIL" | "BUNDLE";
export type BillingCycle = "MONTHLY" | "QUARTERLY" | "SEMIANNUAL" | "ANNUAL";
export type OrderStatus =
  | "DRAFT"
  | "PENDING_PAYMENT"
  | "PAID"
  | "CONFIGURING"
  | "PROVISIONING"
  | "ACTIVE"
  | "PROVISIONING_FAILED"
  | "CANCELLED"
  | "REFUNDED";

export interface CustomerSummary {
  id: string;
  customer_ref: string;
  business_name: string | null;
  document_type: string | null;
  document_number: string | null;
  phone: string | null;
  address: string | null;
  status: CustomerStatus;
}

export interface UserOut {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
  customer: CustomerSummary | null;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  user: UserOut;
}

export interface PlanFeature {
  id: string;
  feature_key: string;
  label: string;
  value_int: number | null;
  value_str: string | null;
  value_bool: boolean | null;
  sort_order: number;
}

export interface Plan {
  id: string;
  code: string;
  name: string;
  tagline: string | null;
  description: string | null;
  plan_type: PlanType;
  billing_cycle: BillingCycle;
  currency: string;
  price_pen: string;
  includes_hosting: boolean;
  includes_email: boolean;
  is_featured: boolean;
  is_active: boolean;
  sort_order: number;
  features: PlanFeature[];
}

export interface SubdomainCheckResponse {
  available: boolean;
  label: string;
  fqdn: string;
  reason: string | null;
}

export interface SubdomainReservation {
  id: string;
  label: string;
  fqdn: string;
  reservation_token: string;
  status: string;
  expires_at: string;
  created_at: string;
}

export interface SubdomainOut {
  id: string;
  label: string | null;
  fqdn: string;
  domain_mode: SiteDomainMode;
  customer_id: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface MySubdomainsResponse {
  subdomains: SubdomainOut[];
  active_reservations: SubdomainReservation[];
}

export interface OrderItem {
  id: string;
  plan_id: string | null;
  plan_code: string;
  plan_name: string;
  service_type: string;
  quantity: number;
  unit_price: string;
  total_price: string;
  plan_snapshot: Record<string, unknown>;
}

export type OrderType = "PLAN" | "DOMAIN";

/** Where a plan's site lives: gon.pe subdomain, a domain bought with the plan, or the customer's own domain. */
// EXTERNAL_EMAIL: the customer's own domain for email only; its DNS stays with them.
export type SiteDomainMode = "GONPE_SUBDOMAIN" | "REGISTER_DOMAIN" | "EXTERNAL_DOMAIN" | "EXTERNAL_EMAIL";

export interface Order {
  id: string;
  order_ref: string;
  order_type: OrderType;
  domain_mode: SiteDomainMode;
  customer_id: string;
  subdomain_fqdn: string;
  status: OrderStatus;
  currency: string;
  subtotal_amount: string;
  total_amount: string;
  expires_at: string | null;
  paid_at: string | null;
  cancelled_at: string | null;
  notes: string | null;
  items: OrderItem[];
  created_at: string;
  updated_at: string;
}

export interface AdminDashboard {
  total_customers: number;
  active_plans: number;
  total_orders: number;
  pending_payment_orders: number;
  active_subdomains: number;
  active_reservations: number;
  recent_audit_count: number;
}

export interface AdminCustomer extends CustomerSummary {
  user_id: string;
  email: string;
  full_name: string;
  created_at: string;
}

export interface CheckoutDraft {
  planId: string;
  planName: string;
  planPrice: string;
  planBillingCycle?: BillingCycle;
  /** Missing in drafts saved before the 3 modes existed: treat as GONPE_SUBDOMAIN. */
  domainMode?: SiteDomainMode;
  /** gon.pe subdomain reservation (GONPE_SUBDOMAIN only). */
  reservationToken?: string;
  /** The site's name: minegocio.gon.pe or minegocio.com. */
  subdomainFqdn: string;
  expiresAt?: string;
  /** Domain price in PEN (REGISTER_DOMAIN only). */
  domainPricePen?: string;
}

export interface CreateOrderPayload {
  plan_id: string;
  domain_mode: SiteDomainMode;
  reservation_token?: string;
  domain?: string;
  registrant_contact?: DomainContact;
  notes?: string;
}

/** A customer's own domain used by a plan, with its DNS delegation status. */
export interface SiteDomain {
  id: string;
  fqdn: string;
  domain_mode: SiteDomainMode;
  status: string;
  expected_nameservers: string[];
  delegation_verified_at: string | null;
  delegation_checked_at: string | null;
  delegation_last_result: string | null;
  order_id: string | null;
  order_status: OrderStatus | null;
  registration_status: DomainStatus | null;
}

export type PaySofiaOrderStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "cancelled"
  | "refunded"
  | "disputed";

export interface PaymentTransaction {
  id: string;
  pay_sofia_tx_id: string;
  provider_payment_id: string;
  status: string;
  status_detail: string | null;
  amount: string;
  amount_refunded: string;
  fee_amount: string | null;
  net_amount: string | null;
  payment_method: string | null;
  approved_at: string | null;
}

export interface Payment {
  id: string;
  order_id: string;
  pay_sofia_order_id: string | null;
  consumer_order_ref: string;
  organization_ref: string;
  product_code: string;
  provider: string;
  provider_status: PaySofiaOrderStatus | string;
  currency: string;
  amount: string;
  amount_refunded: string;
  checkout_url: string | null;
  expires_at: string | null;
  last_synced_at: string | null;
  transactions: PaymentTransaction[];
  created_at: string;
  updated_at: string;
}

export interface OrderPaymentStatus {
  order_id: string;
  order_ref: string;
  order_type: OrderType;
  order_status: OrderStatus;
  subdomain_fqdn: string;
  wizard_enabled: boolean;
  can_retry: boolean;
  payment: Payment | null;
}

export type DomainStatus =
  | "PENDING_PAYMENT"
  | "PAID"
  | "REGISTERING"
  | "ACTIVE"
  | "FAILED"
  | "CANCELLED"
  | "EXPIRED";

export interface DomainQuote {
  domain: string;
  available: boolean;
  years: number;
  currency: string;
  price_pen: string | null;
  reason: string | null;
}

export interface DomainContact {
  first_name: string;
  last_name: string;
  organization?: string;
  address1: string;
  address2?: string;
  city: string;
  state_province: string;
  postal_code: string;
  country: string;
  phone: string;
  email: string;
}

export interface CustomerDomain {
  id: string;
  domain_name: string;
  status: DomainStatus;
  years: number;
  price_pen: string;
  order_id: string;
  registered_at: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface DomainOrderResponse {
  order: Order;
  domain: CustomerDomain;
}

export interface AdminRefundResponse {
  refund_id: string;
  payment_order_id: string;
  amount: string;
  status: "requested" | "approved" | "rejected";
  created_at: string;
  payment: Payment;
  order_status: OrderStatus;
}

export interface WizardTemplate {
  slug: string;
  name: string;
  description: string;
  wp_theme: string;
}

export interface WizardCategory {
  code: string;
  label: string;
}

export interface WizardCatalog {
  templates: WizardTemplate[];
  categories: WizardCategory[];
}

export interface SocialLinks {
  facebook?: string | null;
  instagram?: string | null;
  whatsapp?: string | null;
  linkedin?: string | null;
  tiktok?: string | null;
}

export interface WordPressConfig {
  site_title: string;
  business_name: string;
  description: string;
  business_category: string;
  template_slug: string;
  contact_name: string | null;
  business_address: string | null;
  contact_phone: string | null;
  contact_email: string;
  social_links: SocialLinks;
  wp_admin_user: string;
  has_admin_password: boolean;
}

export interface MailboxConfigOut {
  local_part: string;
  email_address: string;
  display_name: string | null;
  quota_mb: number;
  has_password: boolean;
}

export interface EmailAliasConfigOut {
  source_local_part: string;
  source_email: string;
  destinations: string[];
}

export interface EmailConfigOut {
  mailboxes: MailboxConfigOut[];
  aliases: EmailAliasConfigOut[];
  total_allocated_mb: number;
}

export interface PlanLimits {
  includes_hosting: boolean;
  includes_email: boolean;
  max_disk_mb: number;
  max_mailboxes: number;
  quota_per_mailbox_mb: number;
  total_mail_quota_mb: number;
  max_aliases: number;
  hourly_send_limit: number;
  daily_send_limit: number;
}

export interface WizardState {
  order_id: string;
  order_ref: string;
  order_status: OrderStatus;
  subdomain_fqdn: string;
  plan_name: string;
  plan_limits: PlanLimits;
  site_mode: "WORDPRESS" | "STATIC";
  static_site_ready: boolean;
  static_site_file_count: number | null;
  current_step: string;
  wp_config: WordPressConfig | null;
  email_config: EmailConfigOut | null;
  is_wordpress_ready: boolean;
  is_email_ready: boolean;
  can_confirm: boolean;
  confirmed_at: string | null;
  provisioning_job_id: string | null;
}

export interface ProvisioningJobStep {
  id: string;
  step_order: number;
  step_name: string;
  status: string;
  attempts: number;
  output_meta: Record<string, unknown> | null;
  error_detail: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface ProvisioningJob {
  id: string;
  order_id: string;
  customer_id: string;
  job_type: string;
  status: string;
  attempts: number;
  max_attempts: number;
  started_at: string | null;
  finished_at: string | null;
  error_summary: string | null;
  steps: ProvisioningJobStep[];
  created_at: string;
  updated_at: string;
}

export interface HostingService {
  id: string;
  subdomain_id: string;
  subdomain_fqdn: string;
  status: string;
  site_mode: "WORDPRESS" | "STATIC";
  wp_admin_user: string | null;
  wp_site_title: string | null;
  wp_theme: string | null;
  ssl_status: string;
  disk_quota_mb: number;
  disk_used_mb: number;
  created_at: string;
}

export interface MailboxItem {
  id: string;
  local_part: string;
  email_address: string;
  display_name: string | null;
  quota_mb: number;
  used_mb: number;
  status: string;
  mailu_synced_at: string | null;
}

export interface EmailAliasItem {
  id: string;
  source_email: string;
  destination_emails: string[];
  is_active: boolean;
}

export interface EmailService {
  id: string;
  subdomain_id: string;
  domain_name: string;
  status: string;
  max_mailboxes: number;
  quota_per_mailbox_mb: number;
  total_quota_mb: number;
  hourly_send_limit: number;
  daily_send_limit: number;
  reputation_status: string;
  spf_verified: boolean;
  dkim_verified: boolean;
  dmarc_verified: boolean;
  mx_verified: boolean;
  /** False when the customer keeps their own DNS and must add the mail records there. */
  dns_managed: boolean;
  max_aliases: number;
  mailboxes: MailboxItem[];
  aliases: EmailAliasItem[];
  created_at: string;
}

export interface EmailDnsRecord {
  key: "MX" | "SPF" | "DKIM" | "DMARC";
  record_type: "MX" | "TXT";
  host: string;
  name: string;
  value: string;
  priority: number | null;
  verified: boolean;
}

export interface EmailDns {
  email_service_id: string;
  domain_name: string;
  managed: boolean;
  records: EmailDnsRecord[];
  all_verified: boolean;
  dns_checked_at: string | null;
}

export interface MailboxCreatePayload {
  local_part: string;
  display_name?: string;
  quota_mb: number;
  password: string;
}

export interface SubscriptionSummary {
  id: string;
  order_id: string;
  plan_code: string;
  plan_name: string;
  billing_cycle: BillingCycle;
  price_pen: string;
  subdomain_fqdn: string;
  status: string;
  current_period_start: string | null;
  current_period_end: string | null;
  auto_renew: boolean;
  created_at: string;
}

export interface CustomerServicesOverview {
  hosting_services: HostingService[];
  email_services: EmailService[];
  provisioning_jobs: ProvisioningJob[];
  subscriptions?: SubscriptionSummary[];
}

export interface ServerAlert {
  severity: "WARNING" | "CRITICAL" | string;
  code: string;
  message: string;
}

export interface ServerItem {
  id: string;
  code: string;
  name: string;
  role: string;
  hostname: string;
  public_ipv4: string;
  mail_outbound_ipv4: string | null;
  wg_ipv4: string | null;
  is_active: boolean;
  health_status: string;
  capacity_meta: {
    cpu_pct?: number;
    ram_pct?: number;
    disk_pct?: number;
    mail_queue_depth?: number;
    dnsbl_listed?: string[];
  } | null;
  last_heartbeat_at: string | null;
  alerts: ServerAlert[];
}

export interface BackupItem {
  id: string;
  target_type: string;
  target_id: string | null;
  storage_path: string;
  size_bytes: number;
  checksum_sha256: string | null;
  status: string;
  retention_until: string | null;
  created_at: string;
}

export interface AuditLogItem {
  id: string;
  actor_role: string | null;
  actor_ip: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  created_at: string;
}

export type WpComponentType = "CORE" | "PLUGIN" | "MU_PLUGIN";
export type WpReleaseChannel = "canary" | "stable";

export interface WpComponentSummary {
  component_type: WpComponentType;
  slug: string;
  display_name: string;
  is_mandatory: boolean;
  canary_version: string | null;
  stable_version: string | null;
  available_versions: string[];
}

export interface WpRolloutJob {
  id: string;
  component_type: WpComponentType;
  slug: string;
  target_version: string;
  previous_version: string | null;
  channel: WpReleaseChannel;
  status: string;
  total_tenants: number;
  succeeded_tenants: number;
  failed_tenants: number;
  details: Record<string, unknown> | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface WpReleasesOverview {
  core: WpComponentSummary | null;
  plugins: WpComponentSummary[];
  canary_tenants_count: number;
  stable_tenants_count: number;
  recent_rollouts: WpRolloutJob[];
}

export interface WpTenantItem {
  hosting_id: string;
  subdomain_fqdn: string;
  status: string;
  wp_release_channel: string;
  wp_core_version: string | null;
  wp_shared_core: boolean;
  wp_theme: string | null;
}

export interface PlatformBranding {
  brand_name: string;
  tagline: string;
  primary_color: string;
  accent_color: string;
  support_email: string | null;
  support_url: string | null;
  footer_text: string;
  logo_url: string;
  updated_at: string;
}
