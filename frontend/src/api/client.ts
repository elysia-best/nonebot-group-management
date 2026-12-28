import type {
  AuditLogItem,
  AutoReplyItem,
  BannedWordItem,
  BlacklistItem,
  BotInfo,
  GroupItem,
  GroupSettings,
  JoinRequestItem,
  OverviewStats,
  Paginated,
  WarningItem,
  AdapterCapabilities,
  AIProviderItem,
  AIProviderTestResult,
  AIPromptsPreview,
} from "../types";

const TOKEN_KEY = "gm_admin_token";

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function setToken(token: string): void {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

function encodeGroupKey(key: string): string {
  return encodeURIComponent(key);
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`./api/v1${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401 && !path.startsWith("/auth/login")) {
    setToken("");
    window.location.hash = "#/login";
    throw new Error("登录状态已过期，请重新登录");
  }

  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || msg;
    } catch {
      // ignore json parse failure
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const api = {
  login(username: string, password: string) {
    return request<{
      access_token: string;
      expires_at: number;
      username: string;
    }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
  },
  me() {
    return request<{ username: string }>("/auth/me");
  },
  overview() {
    return request<{
      stats: OverviewStats;
      bots: BotInfo[];
      adapters: AdapterCapabilities[];
      recent_logs: AuditLogItem[];
    }>("/overview");
  },
  listGroups() {
    return request<{ items: GroupItem[] }>("/groups");
  },
  syncGroups() {
    return request<{ synced: number }>("/groups/sync", { method: "POST" });
  },
  getGroup(groupKey: string) {
    return request<GroupItem>(`/groups/${encodeGroupKey(groupKey)}`);
  },
  updateGroupSettings(
    groupKey: string,
    settings: GroupSettings,
    groupName?: string
  ) {
    return request<GroupItem>(`/groups/${encodeGroupKey(groupKey)}/settings`, {
      method: "PUT",
      body: JSON.stringify({ settings, group_name: groupName }),
    });
  },
  listBannedWords(groupKey: string, includeGlobal = false) {
    return request<{ items: BannedWordItem[] }>(
      `/groups/${encodeGroupKey(groupKey)}/banned-words?include_global=${includeGlobal}`
    );
  },
  addBannedWord(
    groupKey: string,
    body: {
      pattern: string;
      match_mode: string;
      action_override?: string | null;
      severity?: number;
    }
  ) {
    return request<BannedWordItem>(
      `/groups/${encodeGroupKey(groupKey)}/banned-words`,
      { method: "POST", body: JSON.stringify(body) }
    );
  },
  batchAddBannedWords(
    groupKey: string,
    body: {
      patterns: string[];
      match_mode: string;
      action_override?: string | null;
    }
  ) {
    return request<{ created: number; items: BannedWordItem[] }>(
      `/groups/${encodeGroupKey(groupKey)}/banned-words/batch`,
      { method: "POST", body: JSON.stringify(body) }
    );
  },
  updateBannedWord(ruleId: number, body: Partial<BannedWordItem>) {
    return request<BannedWordItem>(`/banned-words/${ruleId}`, {
      method: "PUT",
      body: JSON.stringify(body),
    });
  },
  deleteBannedWord(ruleId: number) {
    return request<{ deleted: boolean }>(`/banned-words/${ruleId}`, {
      method: "DELETE",
    });
  },
  listAutoReplies(groupKey: string, includeGlobal = false) {
    return request<{ items: AutoReplyItem[] }>(
      `/groups/${encodeGroupKey(groupKey)}/auto-replies?include_global=${includeGlobal}`
    );
  },
  addAutoReply(
    groupKey: string,
    body: {
      name: string;
      triggers: string[];
      reply_template: string;
      match_mode: string;
      priority?: number;
      cooldown_sec?: number;
      delete_trigger?: boolean;
      auto_delete_sec?: number;
    }
  ) {
    return request<AutoReplyItem>(
      `/groups/${encodeGroupKey(groupKey)}/auto-replies`,
      { method: "POST", body: JSON.stringify(body) }
    );
  },
  updateAutoReply(ruleId: number, body: Partial<AutoReplyItem>) {
    return request<AutoReplyItem>(`/auto-replies/${ruleId}`, {
      method: "PUT",
      body: JSON.stringify(body),
    });
  },
  deleteAutoReply(ruleId: number) {
    return request<{ deleted: boolean }>(`/auto-replies/${ruleId}`, {
      method: "DELETE",
    });
  },
  listJoinRequests(params: {
    group_key?: string;
    status?: string;
    page?: number;
    page_size?: number;
  }) {
    const qs = new URLSearchParams();
    if (params.group_key) qs.set("group_key", params.group_key);
    if (params.status) qs.set("status", params.status);
    qs.set("page", String(params.page || 1));
    qs.set("page_size", String(params.page_size || 20));
    return request<Paginated<JoinRequestItem>>(`/join-requests?${qs.toString()}`);
  },
  approveJoinRequest(id: number) {
    return request<{ ok: boolean; detail: string }>(`/join-requests/${id}/approve`, {
      method: "POST",
    });
  },
  rejectJoinRequest(
    id: number,
    body: { reason?: string; add_blacklist?: boolean }
  ) {
    return request<{ ok: boolean; detail: string }>(`/join-requests/${id}/reject`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  listWarnings(params: {
    group_key?: string;
    user_id?: string;
    active_only?: boolean;
    page?: number;
  }) {
    const qs = new URLSearchParams();
    if (params.group_key) qs.set("group_key", params.group_key);
    if (params.user_id) qs.set("user_id", params.user_id);
    if (params.active_only) qs.set("active_only", "true");
    qs.set("page", String(params.page || 1));
    return request<Paginated<WarningItem>>(`/warnings?${qs.toString()}`);
  },
  revokeWarning(id: number) {
    return request<WarningItem>(`/warnings/${id}/revoke`, { method: "POST" });
  },
  listBlacklist(groupKey: string) {
    return request<{ items: BlacklistItem[] }>(
      `/groups/${encodeGroupKey(groupKey)}/blacklist`
    );
  },
  addBlacklist(groupKey: string, user_id: string, reason: string) {
    return request<BlacklistItem>(
      `/groups/${encodeGroupKey(groupKey)}/blacklist`,
      { method: "POST", body: JSON.stringify({ user_id, reason }) }
    );
  },
  removeBlacklist(groupKey: string, userId: string) {
    return request<{ deleted: boolean }>(
      `/groups/${encodeGroupKey(groupKey)}/blacklist/${encodeURIComponent(userId)}`,
      { method: "DELETE" }
    );
  },
  listAuditLogs(params: {
    group_key?: string;
    module?: string;
    user_id?: string;
    page?: number;
    page_size?: number;
  }) {
    const qs = new URLSearchParams();
    if (params.group_key) qs.set("group_key", params.group_key);
    if (params.module) qs.set("module", params.module);
    if (params.user_id) qs.set("user_id", params.user_id);
    qs.set("page", String(params.page || 1));
    qs.set("page_size", String(params.page_size || 20));
    return request<Paginated<AuditLogItem>>(`/audit-logs?${qs.toString()}`);
  },
  listAIProviders() {
    return request<{ items: AIProviderItem[] }>("/ai/providers");
  },
  createAIProvider(body: {
    name: string;
    base_url: string;
    api_key: string;
    model: string;
    timeout_sec?: number;
    temperature?: number;
    max_tokens?: number;
    enabled?: boolean;
    is_default?: boolean;
  }) {
    return request<AIProviderItem>("/ai/providers", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  updateAIProvider(
    id: number,
    body: Partial<{
      name: string;
      base_url: string;
      api_key: string;
      model: string;
      timeout_sec: number;
      temperature: number;
      max_tokens: number;
      enabled: boolean;
      is_default: boolean;
    }>
  ) {
    return request<AIProviderItem>(`/ai/providers/${id}`, {
      method: "PUT",
      body: JSON.stringify(body),
    });
  },
  deleteAIProvider(id: number) {
    return request<{ deleted: boolean }>(`/ai/providers/${id}`, {
      method: "DELETE",
    });
  },
  testAIProvider(id: number) {
    return request<AIProviderTestResult>(`/ai/providers/${id}/test`, {
      method: "POST",
    });
  },
  getAIPrompts() {
    return request<AIPromptsPreview>("/ai/prompts");
  },
};
