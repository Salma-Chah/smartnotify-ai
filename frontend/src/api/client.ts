export type Priority = 'P1' | 'P2' | 'P3' | 'review';
export type SourceKind = 'manual' | 'telegram' | 'gmail' | 'linkedin_notification' | 'whatsapp_business';

export interface DashboardSummary {
  counts: Record<Priority, number>;
  total_messages: number;
  unread_messages: number;
  unhandled_messages: number;
  open_tasks: number;
  due_reminders: number;
  pending_drafts: number;
  sources_count: number;
}

export interface MessageItem {
  id: string;
  source_id: string;
  kind: 'text' | 'voice' | 'notification';
  subject: string | null;
  content: string | null;
  content_state: 'content_available' | 'partial' | 'missing';
  priority: Priority;
  is_read: boolean;
  read_at: string | null;
  is_handled: boolean;
  handled_at: string | null;
  has_due: boolean;
  received_at: string;
}

export interface ExtractionItem {
  id: string;
  attachment_id: string;
  modality: 'pdf' | 'image' | 'audio' | 'text';
  state: string;
  extractor_version: string;
  text: string | null;
  provenance: Array<Record<string, unknown>>;
  confidence: number | null;
  error_code: string | null;
  warnings: string[];
}

export interface MessageDetail extends MessageItem {
  sender: string | null;
  origin_url: string | null;
  draft_ids: string[];
  classifications: Array<{
    priority: Priority;
    confidence: number;
    urgency: string | null;
    action_type: string | null;
    reason: string | null;
  }>;
  extractions: ExtractionItem[];
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface ChannelDraftSummary {
  id: string;
  message_id: string;
  source_kind: SourceKind;
  subject: string | null;
  state: string;
  version: number;
  delivery_mode: 'gmail_confirmed' | 'copy_only';
  updated_at: string;
}

export interface DraftDetail {
  id: string;
  message_id: string;
  body: string;
  state: string;
  version: number;
  updated_at: string;
}

export interface GmailReminderItem {
  id: string;
  message_id: string;
  title: string;
  kind: 'meeting' | 'deadline';
  state: 'review' | 'scheduled' | 'due' | 'dismissed' | 'cancelled';
  due_at: string | null;
  fire_at: string | null;
  date_only: boolean;
  note: string | null;
  mobile_state: string | null;
  version: number;
  sync_state: string;
  cloud_state: string | null;
  delivery_authority: string;
}

export interface UnifiedTaskItem {
  id: string;
  message_id: string | null;
  source_kind: SourceKind;
  source_label: string;
  title: string;
  kind: 'meeting' | 'deadline' | 'task';
  task_state: 'open' | 'done' | 'cancelled';
  reminder_state: 'review' | 'scheduled' | 'due' | 'done' | 'cancelled' | 'none';
  due_at: string | null;
  fire_at: string | null;
  date_only: boolean;
  note: string | null;
  version: number;
  sync_state: string;
  delivery_authority: string;
}

export interface ConnectorStatus {
  id: string;
  kind: SourceKind;
  label: string;
  enabled: boolean;
  status: 'connected' | 'paused' | 'auth_required' | 'degraded' | 'unpaired';
  last_sync_at: string | null;
  lag_seconds: number | null;
  last_error: string | null;
  pending_jobs: number;
  failed_jobs: number;
  message_count: number;
  capabilities: {
    collects: string[];
    can_send_confirmed: boolean;
    send_mode: 'confirmed_api' | 'copy_only';
    scopes: string[];
    limits: string;
  };
}

export interface UserPreferences {
  language: 'fr' | 'en' | 'ar';
  timezone: string;
  training_opt_in: boolean;
  keyword_rules: Array<{ keyword: string; priority: 'P1' | 'P2' | 'P3' }>;
}

export interface ModelInsights {
  active_version: string;
  baseline_version: string;
  is_personalized: boolean;
  can_rollback: boolean;
  training_opt_in: boolean;
  training_status: 'ready' | 'insufficient_data' | 'opt_out';
  eligible_feedback_count: number;
  min_required_feedback: number;
  unlabeled_history_rates: {
    note: string;
    total_messages: number;
    rates: Record<Priority, number>;
  };
}

export interface VipContact {
  id: string;
  name: string;
  address: string | null;
}

export interface RetentionPolicy {
  raw_days: number;
  normalized_days: number;
  attachment_days: number;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

// Session token is kept strictly in memory (NEVER in localStorage or URL).
class SmartNotifyClient {
  private token: string | null = null;
  private csrfToken: string | null = null;

  setSession(token: string | null, csrfToken: string | null = null): void {
    this.token = token;
    this.csrfToken = csrfToken;
  }

  hasSession(): boolean {
    return this.token !== null;
  }

  async request<T>(
    path: string,
    options: { method?: string; body?: unknown; formData?: FormData } = {},
  ): Promise<T> {
    const method = options.method ?? 'GET';
    const headers: Record<string, string> = {};
    if (this.token) headers.Authorization = `Bearer ${this.token}`;
    if (this.csrfToken && method !== 'GET') headers['X-CSRF-Token'] = this.csrfToken;
    let payload: BodyInit | undefined;
    if (options.formData) {
      payload = options.formData;
    } else if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      payload = JSON.stringify(options.body);
    }

    const attempt = async (): Promise<Response> => {
      try {
        return await fetch(`/api/v1${path}`, {
          method,
          headers,
          body: payload,
          credentials: 'same-origin',
        });
      } catch {
        throw new ApiError(0, 'Réseau indisponible : vérifie ta connexion au backend SmartNotify.');
      }
    };

    let response = await attempt();
    // Retry ONLY idempotent GET reads once on transient 502/503.
    if (method === 'GET' && (response.status === 502 || response.status === 503)) {
      response = await attempt();
    }

    if (!response.ok) {
      if (response.status === 401) {
        this.setSession(null, null);
      }
      const err = (await response.json().catch(() => ({}))) as { detail?: unknown };
      const msg = typeof err.detail === 'string' ? err.detail : `Erreur API (${response.status})`;
      throw new ApiError(response.status, msg);
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  async downloadText(path: string): Promise<string> {
    const headers: Record<string, string> = {};
    if (this.token) headers.Authorization = `Bearer ${this.token}`;
    const response = await fetch(`/api/v1${path}`, { headers, credentials: 'same-origin' });
    if (!response.ok) throw new ApiError(response.status, 'Téléchargement refusé ou indisponible.');
    return response.text();
  }

  async login(username: string, password: string, totpCode?: string): Promise<void> {
    const body: Record<string, string> = { username, password };
    if (totpCode && totpCode.trim()) body.totp_code = totpCode.trim();
    const res = await this.request<{ access_token: string; csrf_token?: string }>('/auth/login', {
      method: 'POST',
      body,
    });
    this.setSession(res.access_token, res.csrf_token ?? null);
  }

  async logout(): Promise<void> {
    try {
      if (this.token) await this.request('/auth/logout', { method: 'POST' });
    } finally {
      this.setSession(null, null);
      if ('serviceWorker' in navigator && navigator.serviceWorker.controller) {
        navigator.serviceWorker.controller.postMessage({ type: 'LOGOUT' });
      }
    }
  }
}

export const api = new SmartNotifyClient();
