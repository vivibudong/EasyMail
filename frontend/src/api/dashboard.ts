import { apiClient, type ApiResponse } from './client'
import type {
  AppSettings,
  BodyTask,
  DashboardState,
  MailItem,
  McpOAuthAuthorization,
  McpOAuthClient,
  McpOAuthInspectResult,
  McpOAuthSettings,
  ProxyItem,
  TranslateProviderOption,
} from '@/types'

export async function getDashboardState(accountEmail?: string) {
  const { data } = await apiClient.get<ApiResponse<DashboardState>>('/dashboard/state', {
    params: accountEmail ? { account_email: accountEmail } : undefined,
  })
  return data
}

export async function importAccounts(file: File, groupName = '') {
  const form = new FormData()
  form.append('file', file)
  const params = groupName ? { group_name: groupName } : undefined
  const { data } = await apiClient.post<ApiResponse<{ imported: number; changed: number }>>(
    '/accounts/import',
    form,
    { params },
  )
  return data
}

export async function receiveAccounts(payload: { emails: string[]; include_all?: boolean; priority?: boolean }) {
  const { data } = await apiClient.post<ApiResponse<{ queued: number }>>('/accounts/receive', {
    emails: payload.emails,
    include_all: payload.include_all ?? false,
    priority: payload.priority ?? false,
  })
  return data
}

export async function reloginAccounts(payload: { emails: string[]; include_all?: boolean; priority?: boolean }) {
  const { data } = await apiClient.post<ApiResponse<{ queued: number }>>('/accounts/relogin', {
    emails: payload.emails,
    include_all: payload.include_all ?? false,
    priority: payload.priority ?? false,
  })
  return data
}

export async function deleteAccounts(emails: string[]) {
  const { data } = await apiClient.post<ApiResponse<{ deleted: number }>>('/accounts/delete', {
    emails,
  })
  return data
}

export async function updateFlag(email: string, flagColor: string) {
  const { data } = await apiClient.patch<ApiResponse<Record<string, never>>>('/accounts/flag', {
    email,
    flag_color: flagColor,
  })
  return data
}

export async function createGroup(name: string) {
  const { data } = await apiClient.post<ApiResponse<{ custom_groups: Array<{ name: string; color: string; priority: number }> }>>('/groups', {
    name,
  })
  return data
}

export async function createGroupDetailed(payload: { name: string; color: string; priority: number; locked?: boolean }) {
  const { data } = await apiClient.post<ApiResponse<{ custom_groups: Array<{ name: string; color: string; priority: number; locked: boolean }> }>>('/groups', payload)
  return data
}

export async function updateGroup(payload: { original_name: string; name: string; color: string; priority: number; locked?: boolean }) {
  const { data } = await apiClient.put<ApiResponse<{ custom_groups: Array<{ name: string; color: string; priority: number; locked: boolean }> }>>('/groups', payload)
  return data
}

export async function deleteGroup(name: string) {
  const { data } = await apiClient.delete<ApiResponse<{ custom_groups: Array<{ name: string; color: string; priority: number; locked: boolean }> }>>('/groups', {
    params: { name },
  })
  return data
}

export async function createTag(payload: { name: string; color: string; priority: number }) {
  const { data } = await apiClient.post<ApiResponse<{ custom_tags: Array<{ name: string; color: string; priority: number }> }>>('/tags', payload)
  return data
}

export async function updateTag(payload: { original_name: string; name: string; color: string; priority: number }) {
  const { data } = await apiClient.put<ApiResponse<{ custom_tags: Array<{ name: string; color: string; priority: number }> }>>('/tags', payload)
  return data
}

export async function deleteTag(name: string) {
  const { data } = await apiClient.delete<ApiResponse<{ custom_tags: Array<{ name: string; color: string; priority: number }> }>>('/tags', {
    params: { name },
  })
  return data
}

export async function assignAccountGroup(email: string, groupName: string) {
  const { data } = await apiClient.patch<ApiResponse<Record<string, never>>>('/accounts/group', {
    email,
    group_name: groupName,
  })
  return data
}

export async function batchAssignAccountGroup(emails: string[], groupName: string) {
  const { data } = await apiClient.patch<ApiResponse<{ changed: number }>>('/accounts/batch-group', {
    emails,
    group_name: groupName,
  })
  return data
}

export async function setAccountTags(email: string, tags: string[]) {
  const { data } = await apiClient.patch<ApiResponse<{ tags: string[] }>>('/accounts/tags', {
    email,
    tags,
  })
  return data
}

export async function batchSetAccountTags(emails: string[], tags: string[], mode: 'add' | 'remove' | 'replace' = 'add') {
  const { data } = await apiClient.patch<ApiResponse<{ changed: number }>>('/accounts/batch-tags', {
    emails,
    tags,
    mode,
  })
  return data
}

export async function getAccountDetail(email: string) {
  const { data } = await apiClient.get<
    ApiResponse<{
      account: {
        email: string
        password: string
        auth_code_or_client_id: string
        token: string
        imap_host: string
        imap_port: number
        group_name: string
        flag_color: string
        tags: string[]
        note: string
        proxy_id?: number | null
      }
    }>
  >('/accounts/detail', {
    params: { email },
  })
  return data
}

export async function updateAccount(payload: {
  original_email: string
  email: string
  password: string
  auth_code_or_client_id: string
  token: string
  imap_host: string
  imap_port: number
  group_name: string
  flag_color: string
  tags: string[]
  note: string
  proxy_id?: number | null
}) {
  const { data } = await apiClient.put<ApiResponse<{ account: unknown }>>('/accounts', payload)
  return data
}

export async function startGraphReauth(email: string) {
  const { data } = await apiClient.post<
    ApiResponse<{
      session_id: string
      email: string
      client_id: string
      user_code: string
      verification_uri: string
      password: string
      expires_in: number
      interval: number
      status: string
      message: string
    }>
  >('/accounts/graph-reauth/start', { email })
  return data
}

export async function startManualOauth(email: string, password: string) {
  const { data } = await apiClient.post<
    ApiResponse<{
      session_id: string
      authorize_url: string
      client_id: string
      redirect_uri: string
      expires_in: number
      scope: string
    }>
  >('/oauth/manual/start', {
    email,
    password,
  })
  return data
}

export async function completeManualOauth(sessionId: string, callbackUrl: string) {
  const { data } = await apiClient.post<
    ApiResponse<{
      email: string
      client_id: string
      has_password: boolean
    }>
  >('/oauth/manual/complete', {
    session_id: sessionId,
    callback_url: callbackUrl,
  })
  return data
}

export async function getGraphReauthStatus(sessionId: string) {
  const { data } = await apiClient.get<
    ApiResponse<{
      session_id: string
      email: string
      client_id: string
      user_code: string
      verification_uri: string
      expires_in: number
      interval: number
      status: string
      message: string
    }>
  >('/accounts/graph-reauth/status', {
    params: { session_id: sessionId },
  })
  return data
}

export async function openMail(localKey: string) {
  const { data } = await apiClient.post<
    ApiResponse<{
      mail: MailItem
      body_task: BodyTask
    }>
  >('/mails/open', { local_key: localKey })
  return data
}

export async function toggleMailStar(localKey: string, isStarred?: boolean) {
  const { data } = await apiClient.patch<ApiResponse<{ is_starred: boolean }>>('/mails/star', {
    local_key: localKey,
    is_starred: isStarred,
  })
  return data
}

export async function getBodyStatus(localKey: string) {
  const { data } = await apiClient.get<
    ApiResponse<{
      mail: MailItem
      body_task: BodyTask
    }>
  >('/mails/body-status', {
    params: { local_key: localKey },
  })
  return data
}

export async function loadRawMailBody(localKey: string) {
  const { data } = await apiClient.post<
    ApiResponse<{
      mail: MailItem
    }>
  >('/mails/raw-body', { local_key: localKey })
  return data
}

export async function downloadMailAttachment(localKey: string, attachmentId: string) {
  return apiClient.get('/mails/attachments/download', {
    params: {
      local_key: localKey,
      attachment_id: attachmentId,
    },
    responseType: 'blob',
  })
}

export async function downloadAllMailAttachments(localKey: string) {
  return apiClient.get('/mails/attachments/download-all', {
    params: {
      local_key: localKey,
    },
    responseType: 'blob',
  })
}

export async function deleteMails(localKeys: string[]) {
  const { data } = await apiClient.post<
    ApiResponse<{
      deleted_keys: string[]
      deleted_count: number
      failed_count: number
      errors: Array<{ local_key: string; error: string }>
    }>
  >('/mails/delete', { local_keys: localKeys })
  return data
}

export async function markMailsRead(localKeys: string[], isRead = true) {
  const { data } = await apiClient.post<
    ApiResponse<{
      updated_keys: string[]
      updated_count: number
      remote_failed_count: number
    }>
  >('/mails/mark-read', { local_keys: localKeys, is_read: isRead })
  return data
}

export async function sendGraphMail(payload: {
  account_email: string
  recipients: string[]
  cc?: string[]
  subject: string
  body: string
}) {
  const { data } = await apiClient.post<
    ApiResponse<{
      submitted: boolean
      to: string[]
      cc: string[]
    }>
  >('/mails/send', payload, { timeout: 45000 })
  return data
}

export async function getSettings() {
  const { data } = await apiClient.get<ApiResponse<AppSettings>>('/settings')
  return data
}

export async function saveSettings(settings: AppSettings) {
  const { data } = await apiClient.put<ApiResponse<AppSettings>>('/settings', settings)
  return data
}

export interface NotificationTemplateMeta {
  default_instant_template: string
  default_summary_header_template: string
  default_summary_item_template: string
  variables: Array<{ key: string; label: string; example: string }>
  summary_variables: Array<{ key: string; label: string; example: string }>
  button_options: Array<{ id: string; label: string; description: string }>
}

export async function getNotificationTemplateMeta() {
  const { data } = await apiClient.get<ApiResponse<NotificationTemplateMeta>>('/notifications/template-meta')
  return data
}

export async function sendTestNotification() {
  const { data } = await apiClient.post<ApiResponse<Record<string, never>>>('/notifications/test')
  return data
}

export async function translateText(text: string) {
  const { data } = await apiClient.post<
    ApiResponse<{
      translated_text: string
      provider?: string
    }>
  >('/translate', { text })
  return data
}

export async function translateHtml(html: string) {
  const { data } = await apiClient.post<
    ApiResponse<{
      translated_html: string
      provider?: string
    }>
  >('/translate-html', { html }, { timeout: 60000 })
  return data
}

export async function getTranslateProviders() {
  const { data } = await apiClient.get<
    ApiResponse<{
      items: TranslateProviderOption[]
    }>
  >('/translate/providers')
  return data
}

export async function testTranslateService(payload?: {
  text?: string
  provider?: string
  api_key?: string
  model?: string
}) {
  const { data } = await apiClient.post<
    ApiResponse<{
      translated_text: string
      provider: string
    }>
  >('/translate/test', payload || {})
  return data
}

export async function runTokenRefresh(onlyExpiring = false) {
  const { data } = await apiClient.post<
    ApiResponse<{
      total: number
      skipped_count?: number
      only_expiring?: boolean
      success_count: number
      rotated_count?: number
      verified_unrotated_count?: number
      failed_count: number
      results: Array<{
        email: string
        success: boolean
        rotated?: boolean
        imap: string
        graph: string
      }>
    }>
  >('/token-refresh/run', { only_expiring: onlyExpiring })
  return data
}

export async function getTokenRefreshHistory(limit = 20) {
  const { data } = await apiClient.get<
    ApiResponse<{
      items: Array<{
        id: number
        created_at: string
        trigger_source: string
        payload: Record<string, unknown>
      }>
    }>
  >('/token-refresh/history', {
    params: { limit },
  })
  return data
}

export async function exportAccounts(options?: { groupName?: string; emails?: string[] }) {
  const response = await apiClient.get('/accounts/export', {
    params: {
      group_name: options?.groupName || '__all__',
      emails: options?.emails?.join(',') || '',
    },
    responseType: 'blob',
  })
  return response
}

export async function runAccountBackup() {
  const { data } = await apiClient.post<
    ApiResponse<{
      path: string
      retained: number
      trigger_source: string
    }>
  >('/backup/run')
  return data
}

export async function restoreAccountBackup(file: File) {
  const form = new FormData()
  form.append('file', file)
  const { data } = await apiClient.post<
    ApiResponse<{
      accounts: number
      custom_groups: number
      custom_tags: number
    }>
  >('/backup/restore', form)
  return data
}

export interface ApiTokenItem {
  id: string
  name: string
  scopes: string[]
  enabled: boolean
  created_at: string
  last_used_at: string
  last_used_ip: string
}

export async function getApiTokens() {
  const { data } = await apiClient.get<
    ApiResponse<{
      items: ApiTokenItem[]
      available_scopes: string[]
    }>
  >('/api-tokens')
  return data
}

export async function createApiToken(payload: { name: string; scopes: string[] }) {
  const { data } = await apiClient.post<
    ApiResponse<{
      token: string
      item: ApiTokenItem
    }>
  >('/api-tokens', payload)
  return data
}

export async function disableApiToken(tokenId: string) {
  const { data } = await apiClient.post<ApiResponse<Record<string, never>>>(`/api-tokens/${tokenId}/disable`)
  return data
}

export async function enableApiToken(tokenId: string) {
  const { data } = await apiClient.post<ApiResponse<Record<string, never>>>(`/api-tokens/${tokenId}/enable`)
  return data
}

export async function deleteApiToken(tokenId: string) {
  const { data } = await apiClient.delete<ApiResponse<Record<string, never>>>(`/api-tokens/${tokenId}`)
  return data
}

export async function getProxies() {
  const { data } = await apiClient.get<ApiResponse<{ items: ProxyItem[] }>>('/proxies')
  return data
}

export async function createProxy(payload: {
  name: string
  protocol: string
  host: string
  port: number
  username?: string
  password?: string
}) {
  const { data } = await apiClient.post<ApiResponse<{ item: ProxyItem }>>('/proxies', payload)
  return data
}

export async function updateProxy(
  proxyId: number,
  payload: {
    name: string
    protocol: string
    host: string
    port: number
    username?: string
    password?: string
    clear_password?: boolean
  },
) {
  const { data } = await apiClient.put<ApiResponse<{ item: ProxyItem }>>(`/proxies/${proxyId}`, payload)
  return data
}

export async function deleteProxy(proxyId: number) {
  const { data } = await apiClient.delete<ApiResponse<Record<string, never>>>(`/proxies/${proxyId}`)
  return data
}

export async function testProxy(proxyId: number, target = 'imap-mail.outlook.com:993') {
  const { data } = await apiClient.post<ApiResponse<{ ok: boolean; ms: number; target: string }>>(
    `/proxies/${proxyId}/test`,
    { target },
  )
  return data
}

export async function getMcpOAuthSettings() {
  const { data } = await apiClient.get<ApiResponse<McpOAuthSettings>>('/mcp-oauth/settings')
  return data
}

export async function saveMcpOAuthSettings(payload: {
  enabled: boolean
  public_url: string
  fetch_proxy_id: number | null
  scope_challenge: 'http' | 'tool'
  clients: McpOAuthClient[]
}) {
  const { data } = await apiClient.put<ApiResponse<McpOAuthSettings>>('/mcp-oauth/settings', payload)
  return data
}

export async function inspectMcpOAuthClient(clientId: string, proxyId: number | null = null) {
  const { data } = await apiClient.post<ApiResponse<McpOAuthInspectResult>>('/mcp-oauth/inspect-client', {
    client_id: clientId,
    proxy_id: proxyId,
  })
  return data
}

export async function getMcpOAuthAuthorizations() {
  const { data } = await apiClient.get<ApiResponse<{ items: McpOAuthAuthorization[] }>>('/mcp-oauth/authorizations')
  return data
}

export async function revokeMcpOAuthAuthorization(authzId: number) {
  const { data } = await apiClient.delete<ApiResponse<Record<string, never>>>(`/mcp-oauth/authorizations/${authzId}`)
  return data
}

export async function getLogs(options?: {
  category?: string
  level?: string
  keyword?: string
  limit?: number
}) {
  const { data } = await apiClient.get<
    ApiResponse<{
      items: Array<{
        id: number
        created_at: string
        level: string
        category: string
        action: string
        subject: string
        message: string
        detail: unknown
      }>
    }>
  >('/logs', {
    params: {
      category: options?.category || '',
      level: options?.level || '',
      keyword: options?.keyword || '',
      limit: options?.limit || 200,
    },
  })
  return data
}
