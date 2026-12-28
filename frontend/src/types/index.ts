export interface AdapterCapabilities {
  adapter_name: string;
  approve_join_request: boolean;
  list_join_requests: boolean;
  mute: boolean;
  kick: boolean;
  ban: boolean;
  delete_message: boolean;
  button_interaction: boolean;
  passive_reply_only: boolean;
}

export interface BotInfo {
  self_id: string;
  adapter: string;
  capabilities: AdapterCapabilities;
}

export interface OverviewStats {
  group_count: number;
  pending_join_requests: number;
  pending_verifications: number;
  active_banned_words: number;
  active_auto_replies: number;
  events_24h: {
    join_audit: number;
    verification: number;
    banned_word: number;
    anti_spam: number;
    auto_reply: number;
    punishment: number;
    total: number;
  };
}

export interface QARule {
  question: string;
  expected_answers: string[];
  match_mode: "contains" | "exact" | "regex" | "fuzzy";
}

export interface EscalationStep {
  count: number;
  action: "mute" | "kick" | "ban";
  duration_sec: number;
}

export interface GroupSettings {
  join_audit: {
    enabled: boolean;
    mode: "auto" | "manual" | "hybrid";
    accept_keywords: string[];
    reject_keywords: string[];
    qa_rules: QARule[];
    risk_auto_reject_score: number;
    risk_manual_score: number;
    reject_bots: boolean;
    auto_reject_empty_comment: boolean;
    reject_reason_template: string;
    notify_group_on_manual: boolean;
    enable_level_check?: boolean;
    new_account_level_threshold?: number;
    very_low_level_threshold?: number;
    veteran_level_threshold?: number;
  };
  verification: {
    enabled: boolean;
    mode: "math" | "qa" | "button";
    timeout_sec: number;
    max_attempts: number;
    mute_before_verify: boolean;
    timeout_action: "kick" | "ban" | "mute";
    timeout_mute_sec: number;
    qa_pool: QARule[];
    prompt_template: string;
    auto_delete_prompt_sec: number;
  };
  welcome: {
    enabled: boolean;
    template: string;
    image_url: string | null;
    wait_for_verify: boolean;
    auto_delete_sec: number;
  };
  banned_words: {
    enabled: boolean;
    exempt_admins: boolean;
    default_action: "none" | "delete" | "warn" | "mute" | "kick" | "ban";
    delete_message: boolean;
    mute_duration_sec: number;
    normalize_fuzzy: boolean;
  };
  anti_spam: {
    enabled: boolean;
    exempt_admins: boolean;
    flood_enabled: boolean;
    flood_window_sec: number;
    flood_max_messages: number;
    repeat_enabled: boolean;
    repeat_window_sec: number;
    repeat_max_count: number;
    repeat_similarity: number;
    max_message_length: number;
    max_mentions: number;
    block_links: boolean;
    link_whitelist: string[];
    new_member_strict_minutes: number;
    action: "warn" | "mute" | "kick" | "ban";
    delete_message: boolean;
    mute_duration_sec: number;
  };
  punishment: {
    warn_ttl_hours: number;
    warn_threshold: number;
    warn_escalation_action: "mute" | "kick" | "ban";
    warn_escalation_mute_sec: number;
    escalation_steps: EscalationStep[];
    notify_on_punish: boolean;
  };
  ai: {
    enabled: boolean;
    provider_id: number | null;
    join_audit_enabled: boolean;
    message_audit_enabled: boolean;
    exempt_admins: boolean;
    custom_rules: string;
    message_violation_threshold: number;
    message_default_action: "none" | "delete" | "warn" | "mute" | "kick" | "ban";
    max_auto_action: "none" | "delete" | "warn" | "mute" | "kick" | "ban";
    delete_violation_message: boolean;
    mute_duration_sec: number;
    min_message_length: number;
  };
}

export interface AIProviderItem {
  id: number;
  name: string;
  base_url: string;
  api_key_masked: string;
  has_api_key: boolean;
  model: string;
  timeout_sec: number;
  temperature: number;
  max_tokens: number;
  enabled: boolean;
  is_default: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface AIProviderTestResult {
  ok: boolean;
  latency_ms: number;
  model: string;
  reply: string | null;
  error: string | null;
}

export interface AIPromptsPreview {
  join_audit_system_prompt: string;
  message_audit_system_prompt: string;
}

export interface GroupItem {
  group_key: string;
  adapter: string;
  group_id: string;
  group_name: string;
  settings: GroupSettings;
  capabilities?: AdapterCapabilities;
  updated_at: string | null;
}

export interface BannedWordItem {
  id: number;
  group_key: string;
  pattern: string;
  match_mode: "contains" | "exact" | "regex" | "fuzzy";
  action_override: string | null;
  mute_duration_sec: number | null;
  severity: number;
  enabled: boolean;
  created_by: string;
  created_at: string | null;
}

export interface AutoReplyItem {
  id: number;
  group_key: string;
  name: string;
  triggers: string[];
  match_mode: "exact" | "contains" | "prefix" | "regex";
  reply_template: string;
  priority: number;
  cooldown_sec: number;
  delete_trigger: boolean;
  auto_delete_sec: number;
  enabled: boolean;
  created_at: string | null;
}

export interface JoinRequestItem {
  id: number;
  group_key: string;
  adapter: string;
  bot_self_id: string;
  group_id: string;
  user_id: string;
  username: string;
  sub_type: string;
  comment: string;
  verify_info: {
    comment?: string;
    qa_pairs?: { question: string; answer: string }[];
    risk_tips?: string | null;
    is_bot?: boolean;
    apply_source?: string;
    auto_approved_strategy_id?: string | null;
    user_level?: number | null;
    user_bio?: string;
    is_new_account?: boolean;
    ai_audit?: {
      risk_score: number;
      decision: string;
      reason: string;
      prompt_injection_detected?: boolean;
      provider_name?: string;
      model?: string;
      fallback?: boolean;
    };
  };
  risk_score: number;
  risk_reasons: string[];
  status: string;
  decided_by: string | null;
  decide_reason: string | null;
  created_at: string | null;
  decided_at: string | null;
}

export interface WarningItem {
  id: number;
  group_key: string;
  user_id: string;
  reason: string;
  source: string;
  operator_id: string;
  expires_at: string | null;
  revoked: boolean;
  created_at: string | null;
}

export interface BlacklistItem {
  id: number;
  group_key: string;
  user_id: string;
  reason: string;
  operator_id: string;
  created_at: string | null;
}

export interface AuditLogItem {
  id: number;
  group_key: string;
  adapter: string;
  module: string;
  action: string;
  user_id: string | null;
  operator_id: string | null;
  detail: Record<string, unknown>;
  success: boolean;
  error_message: string | null;
  created_at: string | null;
}

export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}
