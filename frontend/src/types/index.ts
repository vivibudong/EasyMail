export interface QueueProgress {
  login_total: number
  login_done: number
  receive_total: number
  receive_done: number
  login_busy_email: string
  receive_busy_email: string
  pending_login_emails: string[]
  pending_receive_emails: string[]
  pending_body_keys: string[]
  percent: number
}

export interface GroupDefinition {
  name: string
  color: string
  priority: number
  locked: boolean
}

export interface TagDefinition {
  name: string
  color: string
  priority: number
}

export interface AccountIssue {
  email: string
  status: string
  last_error_summary: string
  last_error: string
}

export interface Overview {
  total_accounts: number
  success_accounts: number
  failed_accounts: number
  processing_accounts: number
  cached_mails: number
  unread_mails: number
  queue: QueueProgress
}

export interface MailAccountSummary {
  index: number
  email: string
  group_name: string
  tags: string[]
  note: string
  status: string
  last_check: string
  unseen_count: number
  last_error: string
  last_error_summary: string
  auth_method: string
  flag_color: string
  mail_count: number
  last_token_refresh_at?: string
  last_token_success_at?: string
  last_token_rotated_at?: string
  token_expires_at?: string
  can_send_graph?: boolean
  proxy_id?: number | null
}

export interface MailAttachment {
  id: string
  name: string
  content_type: string
  size: number
  is_inline: boolean
  content_id?: string
}

export interface MailItem {
  account_email: string
  folder: string
  local_key: string
  source: string
  subject: string
  from_text: string
  date_text: string
  date_value: string
  is_unread: boolean
  is_starred: boolean
  has_body: boolean
  body_preview?: string
  body_text: string
  body_html: string
  verification_codes: VerificationCode[]
  has_attachments?: boolean
  attachments?: MailAttachment[]
}

export interface VerificationCode {
  code: string
  confidence: number
  source: string
  matched_rule: string
  context: string
  from: string
}

export interface BodyTask {
  state: 'idle' | 'queued' | 'downloading' | 'done' | 'error'
  downloaded: number
  total: number
  speed_kb_s: number
  status: string
  size: number
  duration: number
}

export interface DashboardState {
  overview: Overview
  accounts: MailAccountSummary[]
  mails: MailItem[]
  settings: AppSettings
}

export interface AppSettings {
  auto_receive_interval: number
  import_delimiters: string[]
  txt_comment_prefix: string
  txt_skip_first_line: boolean
  startup_auto_login: boolean
  mail_list_limit: number
  mark_read_on_open: boolean
  custom_groups: GroupDefinition[]
  custom_tags: TagDefinition[]
  auto_receive_enabled: boolean
  auto_receive_interval_minutes: number
  auto_receive_group_intervals: Record<string, number>
  auto_receive_pause_failed: boolean
  auto_receive_incremental: boolean
  token_refresh_enabled: boolean
  token_refresh_interval_minutes: number
  token_refresh_mode: 'expiry' | 'interval'
  token_refresh_window_days: number
  token_refresh_include_unknown_expiry: boolean
  backup_enabled: boolean
  backup_interval_minutes: number
  backup_directory: string
  backup_keep_count: number
  backup_include_plaintext?: boolean
  oauth_client_id: string
  oauth_redirect_uri: string
  telegram_enabled: boolean
  telegram_bot_token: string
  telegram_has_bot_token?: boolean
  telegram_bot_token_masked?: string
  clear_telegram_bot_token?: boolean
  telegram_chat_id: string
  telegram_mail_mode: 'off' | 'instant' | 'hourly'
  telegram_mail_group: string
  telegram_mail_groups: string[]
  telegram_mail_summary_minutes: number
  telegram_notify_backup: boolean
  telegram_parse_mode: 'HTML' | 'plain'
  telegram_instant_template: string
  telegram_summary_header_template: string
  telegram_summary_item_template: string
  telegram_interactive_enabled: boolean
  telegram_buttons: string[]
  telegram_body_max_chars: number
  telegram_translate_subject: boolean
  translate_provider: string
  translate_api_key: string
  translate_has_api_key?: boolean
  translate_api_key_masked?: string
  clear_translate_api_key?: boolean
  translate_model: string
  translate_fallback_to_free: boolean
  group_proxy_ids?: Record<string, number>
}

export interface ProxyItem {
  id: number
  name: string
  protocol: 'http' | 'https' | 'socks5' | 'socks4'
  host: string
  port: number
  username: string
  has_password: boolean
  account_count: number
  created_at: string
  updated_at: string
}

export interface McpOAuthClient {
  type: 'static' | 'cimd'
  client_id: string
  name: string
  redirect_uris: string[]
  client_secret?: string
  has_client_secret?: boolean
  client_secret_masked?: string
  clear_client_secret?: boolean
}

export interface McpOAuthSettings {
  enabled: boolean
  public_url: string
  issuer: string
  resource: string
  resource_metadata: string
  fetch_proxy_id: number | null
  scope_challenge: 'http' | 'tool'
  clients: McpOAuthClient[]
  scopes: Array<{ name: string; label: string; description: string }>
  access_token_ttl_sec: number
  refresh_token_ttl_sec: number
}

export interface McpOAuthAuthorization {
  id: number
  grant_id: string
  client_id: string
  client_name: string
  resource: string
  scopes: string[]
  scope_mode: 'all' | 'groups' | 'accounts'
  allowed_groups: string[]
  allowed_accounts: string[]
  include_locked: boolean
  created_at: string
  last_used_at: string
  revoked_at: string
  revoke_reason: string
}

export interface McpOAuthInspectResult {
  client_id: string
  client_name: string | null
  redirect_uris: string[]
  auth_method: string | null
  jwks_uri: string | null
  problems: string[]
}

export interface TranslateProviderOption {
  id: string
  label: string
  requires_api_key: boolean
  default_model: string
  models: string[]
  docs_url: string
  description: string
}

export interface AuthUser {
  email: string
  role: string
}

export interface HeaderMetric {
  key?: 'success' | 'queue'
  icon: string
  label: string
  value: string | number
  clickable?: boolean
}
