import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  api,
  type ChannelDraftSummary,
  type ConnectorStatus,
  type DashboardSummary,
  type DraftDetail,
  type MessageDetail,
  type MessageItem,
  type ModelInsights,
  type Page,
  type Priority,
  type RetentionPolicy,
  type UnifiedTaskItem,
  type UserPreferences,
  type VipContact,
} from './api/client';
import {
  IconAlert,
  IconCalendar,
  IconCheck,
  IconChevronLeft,
  IconClock,
  IconCopy,
  IconDraft,
  IconHome,
  IconInbox,
  IconLink,
  IconMoon,
  IconSearch,
  IconSettings,
  IconShield,
  IconSparkle,
  IconSun,
  IconUpload,
} from './components/Icons';
import {
  CommandPalette,
  ConfirmSourceModal,
  FloatingToast,
  type CommandAction,
} from './components/Overlays';
import {
  PriorityBadge,
  calendarDayKey,
  formatDateTime,
  formatDayHeading,
  sourceKindLabel,
} from './components/PriorityBadge';
import {
  animateKpiCount,
  animatePanelSwitch,
  animateViewEntrance,
  pulseTactilePress,
} from './lib/motion';

type Tab = 'home' | 'inbox' | 'drafts' | 'reminders' | 'sources' | 'import' | 'settings';
type DraftTone = 'professionnel' | 'concis' | 'cordial';
type ThemeMode = 'light' | 'dark';

const TONES: Array<{ id: DraftTone; label: string }> = [
  { id: 'professionnel', label: 'Professionnel' },
  { id: 'concis', label: 'Concis' },
  { id: 'cordial', label: 'Chaleureux' },
];

const TAB_LABELS: Record<Tab, string> = {
  home: 'Tableau de bord',
  inbox: 'Boîte de réception',
  drafts: 'Brouillons IA',
  reminders: 'Tâches & Rappels',
  sources: 'Sources & Coffre',
  import: 'Importer un document',
  settings: 'Paramètres & Sécurité',
};

function KpiCounter({ value, animate }: { value: number; animate: boolean }) {
  const ref = useRef<HTMLSpanElement | null>(null);
  useEffect(() => animateKpiCount(ref.current, value, animate), [value, animate]);
  return (
    <span ref={ref} className="kpi-value tabular">
      {value}
    </span>
  );
}

export default function App() {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    if (typeof window === 'undefined') return 'light';
    try {
      const saved = window.localStorage.getItem('smartnotify_theme');
      if (saved === 'dark' || saved === 'light') return saved;
    } catch {
      // Ignore storage restrictions.
    }
    return 'light';
  });

  const [authenticated, setAuthenticated] = useState(api.hasSession());
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [totpCode, setTotpCode] = useState('');
  const [tab, setTab] = useState<Tab>('home');
  const [toastMsg, setToastMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [loadingTab, setLoadingTab] = useState(false);
  const [offline, setOffline] = useState(
    typeof navigator !== 'undefined' ? !navigator.onLine : false,
  );
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [confirmSource, setConfirmSource] = useState<{
    source: ConnectorStatus;
    action: 'pause' | 'resume' | 'revoke';
  } | null>(null);

  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [focusMessages, setFocusMessages] = useState<MessageItem[]>([]);
  const [kpiAnimatedOnce, setKpiAnimatedOnce] = useState(false);
  const [sources, setSources] = useState<ConnectorStatus[]>([]);

  const [messages, setMessages] = useState<Page<MessageItem> | null>(null);
  const [selectedMsg, setSelectedMsg] = useState<MessageDetail | null>(null);
  const [mobileDetailOpen, setMobileDetailOpen] = useState(false);
  const [filterPriority, setFilterPriority] = useState<string>('');
  const [filterSource, setFilterSource] = useState<string>('');
  const [filterRead, setFilterRead] = useState<'' | 'unread' | 'read'>('');
  const [filterHasDue, setFilterHasDue] = useState(false);
  const [filterUnhandledOnly, setFilterUnhandledOnly] = useState(false);
  const [inboxOffset, setInboxOffset] = useState(0);
  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');

  const [drafts, setDrafts] = useState<ChannelDraftSummary[]>([]);
  const [selectedDraft, setSelectedDraft] = useState<DraftDetail | null>(null);
  const [draftOriginMsg, setDraftOriginMsg] = useState<MessageDetail | null>(null);
  const [draftText, setDraftText] = useState('');
  const [draftDirty, setDraftDirty] = useState(false);
  const [draftTone, setDraftTone] = useState<DraftTone>('professionnel');
  const [draftBusy, setDraftBusy] = useState(false);
  const [copiedJustNow, setCopiedJustNow] = useState(false);
  const [mobileOriginOpen, setMobileOriginOpen] = useState(false);

  const [unifiedTasks, setUnifiedTasks] = useState<UnifiedTaskItem[]>([]);
  const [taskViewMode, setTaskViewMode] = useState<'list' | 'calendar'>('list');
  const [taskFilterSource, setTaskFilterSource] = useState<string>('');
  const [taskFilterState, setTaskFilterState] = useState<string>('');
  const [taskDates, setTaskDates] = useState<Record<string, string>>({});
  const [newTaskTitle, setNewTaskTitle] = useState('');
  const [newTaskDue, setNewTaskDue] = useState('');

  const [shareSubject, setShareSubject] = useState('');
  const [shareText, setShareText] = useState('');
  const [shareFile, setShareFile] = useState<File | null>(null);

  const [prefs, setPrefs] = useState<UserPreferences | null>(null);
  const [insights, setInsights] = useState<ModelInsights | null>(null);
  const [vips, setVips] = useState<VipContact[]>([]);
  const [vipName, setVipName] = useState('');
  const [vipAddr, setVipAddr] = useState('');
  const [retention, setRetention] = useState<RetentionPolicy | null>(null);
  const [mfaSecret, setMfaSecret] = useState<string | null>(null);
  const [mfaRecovery, setMfaRecovery] = useState<string[]>([]);
  const [mfaVerifyCode, setMfaVerifyCode] = useState('');
  const [purgePassword, setPurgePassword] = useState('');
  const [purgePhrase, setPurgePhrase] = useState('');

  const viewRef = useRef<HTMLDivElement | null>(null);
  const detailPaneRef = useRef<HTMLElement | null>(null);
  const taskViewRef = useRef<HTMLDivElement | null>(null);
  const copyBtnRef = useRef<HTMLButtonElement | null>(null);
  const selectedMsgIdRef = useRef<string | null>(null);

  useEffect(() => {
    selectedMsgIdRef.current = selectedMsg?.id ?? null;
  }, [selectedMsg]);

  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.documentElement.setAttribute('data-theme', theme);
    }
    try {
      window.localStorage.setItem('smartnotify_theme', theme);
    } catch {
      // Ignore storage errors.
    }
  }, [theme]);

  useEffect(() => {
    const onOnline = () => setOffline(false);
    const onOffline = () => setOffline(true);
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (authenticated) setCmdOpen((v) => !v);
      }
    };
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
      window.removeEventListener('keydown', onKey);
    };
  }, [authenticated]);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
  }, []);

  useEffect(() => {
    if (!toastMsg) return;
    const t = setTimeout(() => setToastMsg(''), 3200);
    return () => clearTimeout(t);
  }, [toastMsg]);

  // GSAP calm entrance on tab switch.
  useEffect(() => {
    if (!authenticated) return;
    return animateViewEntrance(viewRef.current);
  }, [authenticated, tab]);

  // GSAP subtle crossfade on Inbox detail change.
  useEffect(() => {
    if (!selectedMsg) return;
    return animatePanelSwitch(detailPaneRef.current);
  }, [selectedMsg?.id]);

  // GSAP subtle crossfade on Tasks Liste <-> Calendrier toggle.
  useEffect(() => {
    if (tab !== 'reminders') return;
    return animatePanelSwitch(taskViewRef.current);
  }, [taskViewMode, tab]);

  // Debounce inbox search (300ms) while preserving all other filters.
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchQuery.trim());
      setInboxOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  const runSafe = useCallback(async (action: () => Promise<void>, silent = false) => {
    if (!silent) setErrorMsg('');
    try {
      await action();
    } catch (err) {
      if (!silent) {
        setErrorMsg(err instanceof Error ? err.message : 'Erreur inattendue.');
      }
      if (!api.hasSession()) setAuthenticated(false);
    }
  }, []);

  const buildInboxPath = useCallback(() => {
    const params = new URLSearchParams({ limit: '20', offset: String(inboxOffset) });
    if (debouncedSearch) params.set('q', debouncedSearch);
    if (filterPriority) params.set('priority', filterPriority);
    if (filterSource) params.set('source_id', filterSource);
    if (filterRead === 'unread') params.set('unread', 'true');
    if (filterRead === 'read') params.set('unread', 'false');
    if (filterHasDue) params.set('has_due', 'true');
    if (filterUnhandledOnly) params.set('handled', 'false');
    return `/messages?${params.toString()}`;
  }, [
    debouncedSearch,
    filterHasDue,
    filterPriority,
    filterRead,
    filterSource,
    filterUnhandledOnly,
    inboxOffset,
  ]);

  const loadTab = useCallback(
    async (target: Tab, silent = false) => {
      if (!silent) setLoadingTab(true);
      await runSafe(async () => {
        if (target === 'home') {
          const [s, src, recent] = await Promise.all([
            api.request<DashboardSummary>('/dashboard/summary'),
            api.request<ConnectorStatus[]>('/sources/status'),
            api.request<Page<MessageItem>>('/messages?limit=6&handled=false'),
          ]);
          setSummary(s);
          setSources(src);
          // Rank P1 first, then review, then P2 for the 5-minute focus zone.
          const rank: Record<Priority, number> = { P1: 0, review: 1, P2: 2, P3: 3 };
          const ordered = [...recent.items].sort(
            (a, b) => rank[a.priority] - rank[b.priority],
          );
          setFocusMessages(ordered.slice(0, 4));
          if (!kpiAnimatedOnce) setKpiAnimatedOnce(true);
          setLastRefreshedAt(new Date().toLocaleTimeString('fr-FR'));
        } else if (target === 'inbox') {
          const path = buildInboxPath();
          const [page, src] = await Promise.all([
            api.request<Page<MessageItem>>(path),
            api.request<ConnectorStatus[]>('/sources/status'),
          ]);
          setMessages(page);
          setSources(src);
          if (selectedMsgIdRef.current) {
            try {
              const refreshed = await api.request<MessageDetail>(
                `/messages/${selectedMsgIdRef.current}`,
              );
              setSelectedMsg(refreshed);
            } catch {
              // Keep existing detail on transient error.
            }
          }
          setLastRefreshedAt(new Date().toLocaleTimeString('fr-FR'));
        } else if (target === 'drafts') {
          const list = await api.request<ChannelDraftSummary[]>('/drafts/all?limit=20');
          setDrafts(list);
        } else if (target === 'reminders') {
          const params = new URLSearchParams({ limit: '50' });
          if (taskFilterSource) params.set('source_kind', taskFilterSource);
          if (taskFilterState) params.set('state', taskFilterState);
          const page = await api.request<Page<UnifiedTaskItem>>(
            `/tasks/unified?${params.toString()}`,
          );
          setUnifiedTasks(page.items);
        } else if (target === 'sources') {
          setSources(await api.request<ConnectorStatus[]>('/sources/status'));
        } else if (target === 'settings') {
          const [p, ins, vipList, ret] = await Promise.all([
            api.request<UserPreferences>('/preferences'),
            api.request<ModelInsights>('/classification/insights'),
            api.request<VipContact[]>('/vip/contacts'),
            api.request<RetentionPolicy>('/privacy/retention'),
          ]);
          setPrefs(p);
          setInsights(ins);
          setVips(vipList);
          setRetention(ret);
        }
      }, silent);
      if (!silent) setLoadingTab(false);
    },
    [buildInboxPath, kpiAnimatedOnce, runSafe, taskFilterSource, taskFilterState],
  );

  useEffect(() => {
    if (authenticated) void loadTab(tab);
  }, [authenticated, tab, loadTab]);

  // Automatic periodic refresh (15s) on Dashboard and Inbox when page is visible.
  useEffect(() => {
    if (!authenticated || (tab !== 'home' && tab !== 'inbox')) return;
    const interval = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      void loadTab(tab, true);
    }, 15_000);
    return () => clearInterval(interval);
  }, [authenticated, tab, loadTab]);

  const sourceById = useMemo(() => {
    const map = new Map<string, ConnectorStatus>();
    for (const s of sources) map.set(s.id, s);
    return map;
  }, [sources]);

  const taskGroups = useMemo(() => {
    const ambiguous: UnifiedTaskItem[] = [];
    const today: UnifiedTaskItem[] = [];
    const upcoming: UnifiedTaskItem[] = [];
    const undated: UnifiedTaskItem[] = [];
    const completed: UnifiedTaskItem[] = [];
    const byDay = new Map<string, UnifiedTaskItem[]>();
    const todayKey = calendarDayKey(new Date().toISOString());

    for (const item of unifiedTasks) {
      if (item.task_state !== 'open') {
        completed.push(item);
        continue;
      }
      if (!item.due_at && item.reminder_state === 'review') {
        ambiguous.push(item);
        continue;
      }
      if (!item.due_at) {
        undated.push(item);
        continue;
      }
      const key = calendarDayKey(item.due_at);
      const bucket = byDay.get(key) ?? [];
      bucket.push(item);
      byDay.set(key, bucket);
      if (key <= todayKey) today.push(item);
      else upcoming.push(item);
    }
    const sortedDays = Array.from(byDay.entries()).sort(([a], [b]) => a.localeCompare(b));
    return { ambiguous, today, upcoming, undated, completed, sortedDays };
  }, [unifiedTasks]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    await runSafe(async () => {
      await api.login(username.trim(), password, totpCode);
      setPassword('');
      setTotpCode('');
      setAuthenticated(true);
      showToast('Session chiffrée ouverte.');
    });
  }

  async function handleLogout() {
    await api.logout();
    setAuthenticated(false);
    setSummary(null);
    setFocusMessages([]);
    setMessages(null);
    setSelectedMsg(null);
    setDrafts([]);
    setSelectedDraft(null);
    setDraftOriginMsg(null);
    setUnifiedTasks([]);
    showToast('Déconnecté · état privé effacé.');
  }

  async function openMessage(id: string) {
    await runSafe(async () => {
      const detail = await api.request<MessageDetail>(`/messages/${id}`);
      setSelectedMsg(detail);
      setMobileDetailOpen(true);
    });
  }

  async function openOriginMessage(messageId: string) {
    setTab('inbox');
    await openMessage(messageId);
  }

  async function updateMessageState(
    id: string,
    patch: { is_read?: boolean; is_handled?: boolean },
  ) {
    await runSafe(async () => {
      const updated = await api.request<MessageItem>(`/messages/${id}/state`, {
        method: 'PATCH',
        body: patch,
      });
      setMessages((prev) =>
        prev
          ? {
              ...prev,
              items: prev.items.map((item) => (item.id === id ? updated : item)),
            }
          : prev,
      );
      setSelectedMsg((prev) => (prev && prev.id === id ? { ...prev, ...updated } : prev));
      showToast(
        patch.is_handled !== undefined
          ? updated.is_handled
            ? 'Marqué comme traité'
            : 'Message rouvert'
          : updated.is_read
            ? 'Marqué comme lu'
            : 'Marqué comme non lu',
      );
      await loadTab('inbox', true);
    });
  }

  async function correctPriority(id: string, priority: Priority) {
    await runSafe(async () => {
      await api.request(`/messages/${id}/priority`, {
        method: 'PATCH',
        body: { priority, allow_training: prefs?.training_opt_in ?? false },
      });
      showToast(`Priorité mise à jour : ${priority === 'review' ? 'À vérifier' : priority}`);
      await openMessage(id);
      await loadTab('inbox', true);
    });
  }

  async function openDraft(id: string) {
    await runSafe(async () => {
      const detail = await api.request<DraftDetail>(`/drafts/${id}`);
      setSelectedDraft(detail);
      setDraftText(detail.body);
      setDraftDirty(false);
      setCopiedJustNow(false);
      try {
        setDraftOriginMsg(await api.request<MessageDetail>(`/messages/${detail.message_id}`));
      } catch {
        setDraftOriginMsg(null);
      }
    });
  }

  async function generateDraftForMessage(messageId: string) {
    setDraftBusy(true);
    await runSafe(async () => {
      const created = await api.request<DraftDetail>(`/messages/${messageId}/drafts`, {
        method: 'POST',
        body: { tone: draftTone, language: 'auto' },
      });
      setSelectedDraft(created);
      setDraftText(created.body);
      setDraftDirty(false);
      setTab('drafts');
      try {
        setDraftOriginMsg(await api.request<MessageDetail>(`/messages/${messageId}`));
      } catch {
        setDraftOriginMsg(null);
      }
      showToast('Brouillon IA préparé · aucun envoi automatique');
    });
    setDraftBusy(false);
  }

  async function saveDraft() {
    if (!selectedDraft) return;
    await runSafe(async () => {
      const updated = await api.request<DraftDetail>(`/drafts/${selectedDraft.id}`, {
        method: 'PATCH',
        body: { body: draftText, version: selectedDraft.version, state: 'saved' },
      });
      setSelectedDraft(updated);
      setDraftDirty(false);
      showToast(`Brouillon enregistré (v${updated.version})`);
      await loadTab('drafts', true);
    });
  }

  async function regenerateSelectedDraft(nextTone?: DraftTone) {
    if (!selectedDraft) return;
    const toneToUse = nextTone ?? draftTone;
    setDraftBusy(true);
    await runSafe(async () => {
      const updated = await api.request<DraftDetail>(
        `/drafts/${selectedDraft.id}/regenerate`,
        {
          method: 'POST',
          body: { tone: toneToUse, language: 'auto' },
        },
      );
      setSelectedDraft(updated);
      setDraftText(updated.body);
      setDraftDirty(false);
      showToast(`Proposition régénérée (v${updated.version})`);
      await loadTab('drafts', true);
    });
    setDraftBusy(false);
  }

  async function copyDraft() {
    if (!draftText) return;
    pulseTactilePress(copyBtnRef.current);
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(draftText);
    }
    setCopiedJustNow(true);
    showToast('Brouillon copié dans le presse-papiers');
    setTimeout(() => setCopiedJustNow(false), 2000);
  }

  async function submitShare(e: React.FormEvent) {
    e.preventDefault();
    await runSafe(async () => {
      const formData = new FormData();
      if (shareSubject.trim()) formData.append('subject', shareSubject.trim());
      if (shareText.trim()) formData.append('text', shareText.trim());
      if (shareFile) formData.append('file', shareFile);
      const created = await api.request<MessageDetail>('/ingest/share', {
        method: 'POST',
        formData,
      });
      setShareSubject('');
      setShareText('');
      setShareFile(null);
      showToast(`Document importé (${created.id.slice(0, 8)})`);
    });
  }

  async function downloadIcs() {
    await runSafe(async () => {
      const ics = await api.downloadText('/reminders/export.ics');
      const blob = new Blob([ics], { type: 'text/calendar;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'smartnotify-rappels.ics';
      link.click();
      URL.revokeObjectURL(url);
      showToast('Calendrier .ics téléchargé');
    });
  }

  async function createTask(e: React.FormEvent) {
    e.preventDefault();
    await runSafe(async () => {
      await api.request('/tasks', {
        method: 'POST',
        body: {
          title: newTaskTitle.trim(),
          local_due_at: newTaskDue || null,
          kind: 'deadline',
        },
      });
      setNewTaskTitle('');
      setNewTaskDue('');
      showToast('Tâche ajoutée');
      await loadTab('reminders');
    });
  }

  async function confirmOrRescheduleTask(item: UnifiedTaskItem) {
    const value = taskDates[item.id];
    if (!value) {
      setErrorMsg('Choisis une date et une heure locales avant de confirmer.');
      return;
    }
    await runSafe(async () => {
      await api.request(`/tasks/${item.id}/due`, {
        method: 'PATCH',
        body: { local_due_at: value, expected_version: item.version },
      });
      showToast(item.due_at ? 'Échéance reportée sans doublon' : 'Date confirmée et rappel planifié');
      await loadTab('reminders');
    });
  }

  async function completeUnifiedTask(item: UnifiedTaskItem) {
    await runSafe(async () => {
      await api.request(`/tasks/${item.id}/complete`, { method: 'POST' });
      showToast('Tâche terminée');
      await loadTab('reminders');
    });
  }

  async function cancelUnifiedReminder(item: UnifiedTaskItem) {
    await runSafe(async () => {
      await api.request(`/tasks/${item.id}/cancel-reminder`, { method: 'POST' });
      showToast('Rappel annulé');
      await loadTab('reminders');
    });
  }

  async function executeConfirmedSourceAction() {
    if (!confirmSource) return;
    const { source, action } = confirmSource;
    setConfirmSource(null);
    await runSafe(async () => {
      await api.request(`/sources/${source.id}/${action}`, { method: 'POST' });
      showToast(
        action === 'revoke'
          ? `Accès révoqué pour ${source.label}`
          : action === 'pause'
            ? `${source.label} mis en pause`
            : `${source.label} réactivé`,
      );
      await loadTab(tab === 'home' ? 'home' : 'sources');
    });
  }

  async function exportPrivacyData() {
    await runSafe(async () => {
      const data = await api.request<Record<string, unknown>>('/privacy/export');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'smartnotify-export-prive.json';
      link.click();
      URL.revokeObjectURL(url);
      showToast('Export privé téléchargé');
    });
  }

  function jumpToInboxFilter(opts: {
    priority?: string;
    read?: '' | 'unread' | 'read';
    hasDue?: boolean;
  }) {
    setFilterPriority(opts.priority ?? '');
    setFilterRead(opts.read ?? '');
    setFilterHasDue(opts.hasDue ?? false);
    setInboxOffset(0);
    setTab('inbox');
  }

  const commandActions: CommandAction[] = useMemo(
    () => [
      { id: 'go-home', label: 'Tableau de bord', hint: 'Priorités 5 min', run: () => setTab('home') },
      { id: 'go-p1', label: 'Voir les messages P1 Urgents', hint: 'Boîte de réception', run: () => jumpToInboxFilter({ priority: 'P1' }) },
      { id: 'go-review', label: 'Ouvrir les cas « À vérifier »', hint: 'Incertitude IA', run: () => jumpToInboxFilter({ priority: 'review' }) },
      { id: 'go-unread', label: 'Voir les messages non lus', hint: 'Boîte de réception', run: () => jumpToInboxFilter({ read: 'unread' }) },
      { id: 'go-drafts', label: 'Brouillons IA', hint: 'Modifiables · non envoyés', run: () => setTab('drafts') },
      { id: 'go-tasks', label: 'Tâches & Rappels', hint: 'Liste & Calendrier', run: () => setTab('reminders') },
      { id: 'go-import', label: 'Importer un PDF, vocal ou texte', hint: 'Partage volontaire', run: () => setTab('import') },
      { id: 'go-sources', label: 'Sources & Coffre-fort', hint: 'Pause / Révocation', run: () => setTab('sources') },
      { id: 'go-settings', label: 'Paramètres, VIP & MFA', hint: 'Sécurité', run: () => setTab('settings') },
    ],
    [],
  );

  // =========================================================================
  // Login Vault View
  // =========================================================================
  if (!authenticated) {
    return (
      <main className="login-shell">
        <section className="login-card">
          <div className="row" style={{ marginBottom: 18 }}>
            <div className="cluster">
              <div className="brand-logo">
                <IconShield size={18} />
              </div>
              <div>
                <h1 className="brand-title">SmartNotify AI</h1>
                <span className="brand-sub">Coffre-fort intelligent · sans envoi autonome</span>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-icon"
              aria-label={theme === 'light' ? 'Activer le mode sombre' : 'Activer le mode clair'}
              onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
            >
              {theme === 'light' ? <IconMoon size={17} /> : <IconSun size={17} />}
            </button>
          </div>

          <p className="muted" style={{ marginTop: 0, marginBottom: 18 }}>
            Votre centre de commande calme et chiffré. Session conservée uniquement en mémoire.
          </p>

          {errorMsg && (
            <div className="error-banner" role="alert">
              <span>{errorMsg}</span>
            </div>
          )}

          <form onSubmit={handleLogin}>
            <label htmlFor="login-user" className="text-xs" style={{ display: 'block', marginBottom: 6 }}>
              Nom d’utilisateur
            </label>
            <input
              id="login-user"
              name="username"
              autoComplete="username"
              placeholder="ex. salma"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
            />

            <label htmlFor="login-pass" className="text-xs" style={{ display: 'block', margin: '12px 0 6px' }}>
              Mot de passe
            </label>
            <input
              id="login-pass"
              name="password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />

            <label htmlFor="login-totp" className="text-xs" style={{ display: 'block', margin: '12px 0 6px' }}>
              Code MFA TOTP ou secours (si activé)
            </label>
            <input
              id="login-totp"
              name="totp_code"
              inputMode="numeric"
              placeholder="Optionnel · 6 chiffres"
              value={totpCode}
              onChange={(e) => setTotpCode(e.target.value)}
            />

            <button className="btn btn-primary" style={{ marginTop: 18, width: '100%' }}>
              Ouvrir ma session sécurisée
            </button>
          </form>
        </section>
      </main>
    );
  }

  const heroFocus = focusMessages[0] ?? null;
  const nextQueue = focusMessages.slice(1, 4);
  const activeDraftMeta = selectedDraft
    ? drafts.find((d) => d.id === selectedDraft.id) ?? null
    : null;

  const renderTaskRow = (item: UnifiedTaskItem) => (
    <article key={item.id} className="card" style={{ marginBottom: 10 }}>
      <div className="row" style={{ alignItems: 'flex-start' }}>
        <div className="cluster" style={{ alignItems: 'flex-start' }}>
          {item.task_state === 'open' && (
            <button
              type="button"
              className="btn btn-icon"
              aria-label={`Terminer ${item.title}`}
              title="Marquer comme terminée"
              onClick={() => void completeUnifiedTask(item)}
            >
              <IconCheck size={17} />
            </button>
          )}
          <div>
            <strong style={{ display: 'block', fontSize: '0.96rem' }}>{item.title}</strong>
            <div className="cluster" style={{ marginTop: 6 }}>
              <span className="badge badge-neutral">
                {sourceKindLabel(item.source_kind)} · {item.source_label}
              </span>
              <span
                className={`badge ${
                  item.task_state === 'done'
                    ? 'badge-handled'
                    : item.reminder_state === 'review'
                      ? 'badge-review'
                      : item.reminder_state === 'cancelled'
                        ? 'badge-neutral'
                        : 'badge-P2'
                }`}
              >
                {item.task_state === 'done'
                  ? 'Terminée'
                  : item.reminder_state === 'review'
                    ? 'Date à confirmer'
                    : item.reminder_state === 'cancelled'
                      ? 'Rappel annulé'
                      : 'Planifiée'}
              </span>
              <span className="text-xs tabular">
                Échéance : <strong>{formatDateTime(item.due_at)}</strong>
                {item.fire_at ? ` · Rappel ${formatDateTime(item.fire_at)}` : ''}
              </span>
            </div>
            {item.note && (
              <p className="muted" style={{ margin: '8px 0 0' }}>
                {item.note}
              </p>
            )}
          </div>
        </div>
      </div>

      <div className="cluster" style={{ marginTop: 12 }}>
        {item.message_id && (
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => void openOriginMessage(item.message_id!)}
          >
            Voir le message d’origine
          </button>
        )}
        {item.task_state === 'open' && (
          <>
            <input
              type="datetime-local"
              aria-label={`Date pour ${item.title}`}
              value={taskDates[item.id] || ''}
              onChange={(e) =>
                setTaskDates((prev) => ({ ...prev, [item.id]: e.target.value }))
              }
              style={{ width: 'auto', minWidth: 210, minHeight: 38 }}
            />
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => void confirmOrRescheduleTask(item)}
            >
              {item.due_at ? 'Reporter' : 'Confirmer'}
            </button>
            {(item.reminder_state === 'scheduled' || item.reminder_state === 'due') && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => void cancelUnifiedReminder(item)}
              >
                Annuler rappel
              </button>
            )}
          </>
        )}
      </div>
    </article>
  );

  return (
    <div className="app-shell">
      {/* Slim Desktop Icon + Label Rail */}
      <aside className="rail" aria-label="Navigation principale">
        <div className="brand-mark">
          <div className="brand-logo">
            <IconShield size={18} />
          </div>
          <div>
            <h1 className="brand-title">SmartNotify AI</h1>
            <span className="brand-sub">Copilote calme & privé</span>
          </div>
        </div>

        <span className="rail-section-label">Espace</span>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'home' ? 'page' : undefined}
          onClick={() => setTab('home')}
        >
          <IconHome size={18} />
          <span>Accueil</span>
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'inbox' ? 'page' : undefined}
          onClick={() => setTab('inbox')}
        >
          <IconInbox size={18} />
          <span>Boîte</span>
          {summary && summary.unread_messages > 0 && (
            <span className="nav-count">{summary.unread_messages}</span>
          )}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'drafts' ? 'page' : undefined}
          onClick={() => setTab('drafts')}
        >
          <IconDraft size={18} />
          <span>Brouillons</span>
          {summary && summary.pending_drafts > 0 && (
            <span className="nav-count">{summary.pending_drafts}</span>
          )}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'reminders' ? 'page' : undefined}
          onClick={() => setTab('reminders')}
        >
          <IconCalendar size={18} />
          <span>Tâches</span>
          {summary && summary.open_tasks > 0 && (
            <span className="nav-count">{summary.open_tasks}</span>
          )}
        </button>

        <span className="rail-section-label">Coffre & Flux</span>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'sources' ? 'page' : undefined}
          onClick={() => setTab('sources')}
        >
          <IconLink size={18} />
          <span>Sources</span>
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'import' ? 'page' : undefined}
          onClick={() => setTab('import')}
        >
          <IconUpload size={18} />
          <span>Importer</span>
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'settings' ? 'page' : undefined}
          onClick={() => setTab('settings')}
        >
          <IconSettings size={18} />
          <span>Paramètres</span>
        </button>

        <div className="rail-footer">
          <div className="vault-pill">
            <IconShield size={15} />
            <span>Chiffré · Aucun envoi auto</span>
          </div>
          <button type="button" className="btn btn-sm" onClick={handleLogout}>
            Se déconnecter
          </button>
        </div>
      </aside>

      {/* Main Column */}
      <div className="main-column">
        <header className="topbar">
          <div className="topbar-context">
            <span className="context-pill">{TAB_LABELS[tab]}</span>
          </div>

          <button
            type="button"
            className="cmd-trigger"
            onClick={() => setCmdOpen(true)}
            aria-label="Ouvrir la recherche rapide"
          >
            <IconSearch size={16} />
            <span>Rechercher ou aller vers…</span>
            <span className="cmd-kbd">Ctrl K</span>
          </button>

          <div className="topbar-actions">
            {(tab === 'home' || tab === 'inbox') && (
              <span className="sync-pill tabular" title="Actualisation automatique toutes les 15 secondes">
                <span className="sync-dot" />
                <span>Auto 15 s{lastRefreshedAt ? ` · ${lastRefreshedAt}` : ''}</span>
              </span>
            )}
            <button
              type="button"
              className="btn btn-icon"
              aria-label={theme === 'light' ? 'Mode sombre du soir' : 'Mode clair porcelaine'}
              title={theme === 'light' ? 'Mode sombre du soir' : 'Mode clair porcelaine'}
              onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
            >
              {theme === 'light' ? <IconMoon size={17} /> : <IconSun size={17} />}
            </button>
          </div>
        </header>

        <main className="workspace">
          {offline && (
            <div className="error-banner" role="status">
              <span>Mode hors ligne : seul le shell est disponible, aucune donnée privée en cache.</span>
            </div>
          )}
          {errorMsg && (
            <div className="error-banner" role="alert">
              <span>{errorMsg}</span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setErrorMsg('');
                  void loadTab(tab);
                }}
              >
                Réessayer
              </button>
            </div>
          )}

          <div ref={viewRef} key={tab}>
            {/* ===============================================================
                SCREEN 1 — TABLEAU DE BORD (ACCUEIL)
               =============================================================== */}
            {tab === 'home' && (
              <section aria-label="Tableau de bord">
                <div className="greeting-block" data-animate="enter">
                  <h2 className="greeting-title">
                    Bonjour,
                    <span className="greeting-editorial">l’essentiel d’abord.</span>
                  </h2>
                  <p className="greeting-sub">
                    Voici ce qui mérite votre attention dans les 5 prochaines minutes — le reste attend au calme.
                  </p>
                </div>

                {/* 4 Scannable KPI Bento Cards */}
                <div className="kpi-grid" data-animate="enter">
                  <button
                    type="button"
                    className="kpi-card"
                    onClick={() => jumpToInboxFilter({ priority: 'P1' })}
                  >
                    <div className="kpi-top">
                      <span className="kpi-label">P1 Urgents</span>
                      <span className="kpi-icon kpi-icon-p1">
                        <IconAlert size={17} />
                      </span>
                    </div>
                    <KpiCounter value={summary?.counts.P1 ?? 0} animate={!kpiAnimatedOnce} />
                  </button>

                  <button
                    type="button"
                    className="kpi-card"
                    onClick={() => jumpToInboxFilter({ priority: 'review' })}
                  >
                    <div className="kpi-top">
                      <span className="kpi-label">À vérifier</span>
                      <span className="kpi-icon kpi-icon-review">
                        <IconSparkle size={17} />
                      </span>
                    </div>
                    <KpiCounter value={summary?.counts.review ?? 0} animate={!kpiAnimatedOnce} />
                  </button>

                  <button
                    type="button"
                    className="kpi-card"
                    onClick={() => jumpToInboxFilter({ read: 'unread' })}
                  >
                    <div className="kpi-top">
                      <span className="kpi-label">Non lus</span>
                      <span className="kpi-icon kpi-icon-rose">
                        <IconInbox size={17} />
                      </span>
                    </div>
                    <KpiCounter value={summary?.unread_messages ?? 0} animate={!kpiAnimatedOnce} />
                  </button>

                  <button
                    type="button"
                    className="kpi-card"
                    onClick={() => setTab('reminders')}
                  >
                    <div className="kpi-top">
                      <span className="kpi-label">Tâches ouvertes</span>
                      <span className="kpi-icon kpi-icon-brand">
                        <IconCalendar size={17} />
                      </span>
                    </div>
                    <KpiCounter value={summary?.open_tasks ?? 0} animate={!kpiAnimatedOnce} />
                  </button>
                </div>

                {/* 5-Minute Focus Zone — Asymmetric 2-Column Bento */}
                <div className="focus-bento" data-animate="enter">
                  <article className="card card-focus" style={{ marginBottom: 0 }}>
                    <div className="card-header">
                      <span className="eyebrow">
                        <IconSparkle size={14} /> Priorité immédiate
                      </span>
                      {heroFocus && <PriorityBadge priority={heroFocus.priority} />}
                    </div>

                    {loadingTab && !summary ? (
                      <div>
                        <div className="skeleton-line" style={{ width: '68%' }} />
                        <div className="skeleton-line" style={{ width: '92%' }} />
                        <div className="skeleton-line" style={{ width: '48%' }} />
                      </div>
                    ) : heroFocus ? (
                      <>
                        <h3 style={{ margin: '4px 0 8px', fontSize: '1.22rem', letterSpacing: '-0.02em' }}>
                          {heroFocus.subject || '(Sans sujet)'}
                        </h3>
                        <div className="cluster" style={{ marginBottom: 10 }}>
                          {sourceById.get(heroFocus.source_id) && (
                            <span className="badge badge-neutral">
                              {sourceKindLabel(sourceById.get(heroFocus.source_id)!.kind)}
                            </span>
                          )}
                          {heroFocus.has_due && (
                            <span className="badge badge-due">Échéance détectée</span>
                          )}
                          {!heroFocus.is_read && (
                            <span className="badge badge-unread">Non lu</span>
                          )}
                          <span className="text-xs tabular">
                            {formatDateTime(heroFocus.received_at)}
                          </span>
                        </div>
                        <p className="muted" style={{ marginBottom: 18 }}>
                          {heroFocus.content
                            ? heroFocus.content.slice(0, 190)
                            : 'Contenu indisponible — vérification humaine recommandée (non inventé).'}
                        </p>
                        <div className="cluster">
                          <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() => void generateDraftForMessage(heroFocus.id)}
                          >
                            <IconDraft size={16} />
                            <span>Ouvrir le brouillon</span>
                          </button>
                          <button
                            type="button"
                            className="btn"
                            onClick={() => void openOriginMessage(heroFocus.id)}
                          >
                            Voir le message
                          </button>
                        </div>
                      </>
                    ) : (
                      <div className="empty-state" style={{ padding: '22px 8px' }}>
                        <IconCheck size={24} />
                        <h3>Tout est calme.</h3>
                        <p className="muted" style={{ margin: 0 }}>
                          Aucune priorité P1 ou action urgente en attente pour les 5 prochaines minutes.
                        </p>
                      </div>
                    )}
                  </article>

                  <aside className="card" style={{ marginBottom: 0 }}>
                    <div className="card-header">
                      <h3 className="card-title">Ensuite</h3>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setTab('inbox')}
                      >
                        Tout voir
                      </button>
                    </div>
                    {nextQueue.length === 0 ? (
                      <p className="muted" style={{ margin: '12px 0' }}>
                        La file suivante est vide. Profitez de votre calme.
                      </p>
                    ) : (
                      nextQueue.map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          className="queue-row"
                          onClick={() => void openOriginMessage(m.id)}
                        >
                          <div style={{ minWidth: 0 }}>
                            <div className="cluster" style={{ marginBottom: 4 }}>
                              <PriorityBadge priority={m.priority} />
                              {!m.is_read && <span className="unread-dot" />}
                            </div>
                            <strong style={{ display: 'block', fontSize: '0.9rem' }}>
                              {m.subject || '(Sans sujet)'}
                            </strong>
                            <span className="text-xs tabular">{formatDateTime(m.received_at)}</span>
                          </div>
                        </button>
                      ))
                    )}
                  </aside>
                </div>

                {/* Discreet Connected Sources & Vault Health Strip */}
                <section className="card vault-strip" data-animate="enter" aria-label="Santé des sources et coffre-fort">
                  <div className="source-chips">
                    <span className="badge badge-handled">
                      <IconShield size={13} /> Coffre chiffré · MFA prêt
                    </span>
                    {sources.map((s) => (
                      <span key={s.id} className="source-chip">
                        <span
                          className={`status-dot ${
                            s.status === 'connected'
                              ? 'status-dot-ok'
                              : s.status === 'paused'
                                ? 'status-dot-off'
                                : 'status-dot-warn'
                          }`}
                        />
                        <strong>{sourceKindLabel(s.kind)}</strong>
                        <span className="text-xs tabular">{s.message_count}</span>
                      </span>
                    ))}
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setTab('sources')}
                  >
                    Gérer / Pause
                  </button>
                </section>
              </section>
            )}

            {/* ===============================================================
                SCREEN 2 — BOÎTE DE RÉCEPTION INTELLIGENTE
               =============================================================== */}
            {tab === 'inbox' && (
              <section aria-label="Boîte de réception intelligente">
                <div className="card" data-animate="enter" style={{ padding: '14px 16px' }}>
                  <div className="filter-toolbar" style={{ marginBottom: 10 }}>
                    <div className="segmented" role="group" aria-label="Filtrer par priorité">
                      {(
                        [
                          ['', 'Tous'],
                          ['P1', 'P1'],
                          ['P2', 'P2'],
                          ['P3', 'P3'],
                          ['review', 'À vérifier'],
                        ] as const
                      ).map(([val, label]) => (
                        <button
                          key={val || 'all'}
                          type="button"
                          className="seg-btn"
                          aria-pressed={filterPriority === val}
                          onClick={() => {
                            setFilterPriority(val);
                            setInboxOffset(0);
                          }}
                        >
                          {label}
                        </button>
                      ))}
                    </div>

                    <input
                      aria-label="Rechercher dans la boîte de réception"
                      placeholder="Rechercher dans les messages déchiffrés…"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      style={{ flex: '1 1 210px', maxWidth: 320 }}
                    />
                  </div>

                  <div className="filter-toolbar" style={{ marginBottom: 0 }}>
                    <select
                      aria-label="Filtrer par source"
                      value={filterSource}
                      onChange={(e) => {
                        setFilterSource(e.target.value);
                        setInboxOffset(0);
                      }}
                      style={{ width: 'auto', minWidth: 165 }}
                    >
                      <option value="">Toutes les sources</option>
                      {sources.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.label} ({sourceKindLabel(s.kind)})
                        </option>
                      ))}
                    </select>

                    <select
                      aria-label="Filtrer par lecture"
                      value={filterRead}
                      onChange={(e) => {
                        setFilterRead(e.target.value as '' | 'unread' | 'read');
                        setInboxOffset(0);
                      }}
                      style={{ width: 'auto', minWidth: 140 }}
                    >
                      <option value="">Lus et non lus</option>
                      <option value="unread">Non lus</option>
                      <option value="read">Lus</option>
                    </select>

                    <label className="filter-check">
                      <input
                        type="checkbox"
                        checked={filterHasDue}
                        onChange={(e) => {
                          setFilterHasDue(e.target.checked);
                          setInboxOffset(0);
                        }}
                      />
                      <span>Avec échéance</span>
                    </label>

                    <label className="filter-check">
                      <input
                        type="checkbox"
                        checked={filterUnhandledOnly}
                        onChange={(e) => {
                          setFilterUnhandledOnly(e.target.checked);
                          setInboxOffset(0);
                        }}
                      />
                      <span>À traiter</span>
                    </label>

                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void loadTab('inbox')}
                    >
                      Actualiser
                    </button>
                  </div>
                </div>

                {/* Master-Detail Split */}
                <div
                  className={`inbox-split${mobileDetailOpen && selectedMsg ? ' mobile-detail-open' : ''}`}
                  data-animate="enter"
                >
                  <div className="inbox-list">
                    {messages && messages.items.length === 0 && (
                      <div className="card empty-state">
                        <IconCheck size={24} />
                        <h3>Aucun message à afficher</h3>
                        <p className="muted" style={{ margin: 0 }}>
                          Tout est calme pour cette combinaison de filtres.
                        </p>
                      </div>
                    )}

                    {messages?.items.map((m) => {
                      const src = sourceById.get(m.source_id);
                      const isSel = selectedMsg?.id === m.id;
                      return (
                        <article
                          key={m.id}
                          className={`msg-card prio-${m.priority}${m.is_read ? '' : ' is-unread'}${m.is_handled ? ' is-handled' : ''}${isSel ? ' is-selected' : ''}`}
                          onClick={() => void openMessage(m.id)}
                        >
                          <div className="row" style={{ marginBottom: 4 }}>
                            <div className="cluster">
                              {!m.is_read && <span className="unread-dot" aria-label="Non lu" />}
                              <PriorityBadge priority={m.priority} />
                              {src && (
                                <span className="badge badge-neutral">
                                  {sourceKindLabel(src.kind)}
                                </span>
                              )}
                              {m.has_due && <span className="badge badge-due">Échéance</span>}
                              {m.is_handled && (
                                <span className="badge badge-handled">
                                  <IconCheck size={12} /> Traité
                                </span>
                              )}
                            </div>
                            <span className="text-xs tabular">{formatDateTime(m.received_at)}</span>
                          </div>

                          <h3
                            className="msg-subject"
                            style={{ fontWeight: m.is_read ? 500 : 700 }}
                          >
                            {m.subject || '(Sans sujet)'}
                          </h3>
                          <p className="msg-preview">
                            {m.content
                              ? m.content
                              : 'Contenu indisponible — acheminé dans « À vérifier » sans extrapolation.'}
                          </p>

                          <div
                            className="cluster"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() =>
                                void updateMessageState(m.id, { is_read: !m.is_read })
                              }
                            >
                              {m.is_read ? 'Marquer non lu' : 'Marquer lu'}
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() =>
                                void updateMessageState(m.id, { is_handled: !m.is_handled })
                              }
                            >
                              {m.is_handled ? 'Rouvrir' : 'Marquer traité'}
                            </button>
                          </div>
                        </article>
                      );
                    })}

                    {messages && messages.total > 0 && (
                      <div className="row" style={{ marginTop: 6 }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={inboxOffset === 0}
                          onClick={() => setInboxOffset((o) => Math.max(0, o - 20))}
                        >
                          Précédent
                        </button>
                        <span className="text-xs tabular">
                          {messages.offset + 1}–{Math.min(messages.offset + messages.limit, messages.total)} sur {messages.total}
                        </span>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={inboxOffset + 20 >= messages.total}
                          onClick={() => setInboxOffset((o) => o + 20)}
                        >
                          Suivant
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Detail Reading & Action Pane */}
                  <section
                    ref={detailPaneRef}
                    className="card detail-pane"
                    aria-label="Détail du message"
                  >
                    {selectedMsg ? (
                      <>
                        <div className="row" style={{ marginBottom: 10 }}>
                          <button
                            type="button"
                            className="btn btn-sm mobile-only"
                            onClick={() => setMobileDetailOpen(false)}
                          >
                            <IconChevronLeft size={16} /> Retour
                          </button>
                          <div className="cluster">
                            <PriorityBadge priority={selectedMsg.priority} />
                            <span
                              className={`badge ${selectedMsg.is_read ? 'badge-neutral' : 'badge-unread'}`}
                            >
                              {selectedMsg.is_read ? 'Lu' : 'Non lu'}
                            </span>
                            <span
                              className={`badge ${selectedMsg.is_handled ? 'badge-handled' : 'badge-neutral'}`}
                            >
                              {selectedMsg.is_handled ? 'Traité' : 'À traiter'}
                            </span>
                          </div>
                        </div>

                        <h3 style={{ margin: '0 0 6px', fontSize: '1.15rem' }}>
                          {selectedMsg.subject || '(Sans sujet)'}
                        </h3>
                        {selectedMsg.sender && (
                          <p className="text-xs" style={{ margin: '0 0 12px' }}>
                            De : <strong>{selectedMsg.sender}</strong> · {formatDateTime(selectedMsg.received_at)}
                          </p>
                        )}

                        {/* AI Explainability Block */}
                        <div className="rationale-box">
                          <div className="cluster" style={{ marginBottom: 4 }}>
                            <IconSparkle size={15} />
                            <strong>Transparence IA</strong>
                          </div>
                          {selectedMsg.classifications[0] ? (
                            <p className="muted" style={{ margin: 0 }}>
                              {selectedMsg.classifications[0].reason ||
                                `Classé ${selectedMsg.priority} (confiance ${Math.round(selectedMsg.classifications[0].confidence * 100)} %).`}
                            </p>
                          ) : (
                            <p className="muted" style={{ margin: 0 }}>
                              {selectedMsg.content_state === 'missing'
                                ? 'Contenu absent (ex. notification LinkedIn sans aperçu) — placé en « À vérifier » sans rien inventer.'
                                : 'En attente d’analyse ou classé manuellement.'}
                            </p>
                          )}
                        </div>

                        <p style={{ whiteSpace: 'pre-wrap', lineHeight: 1.6 }}>
                          {selectedMsg.content ||
                            'Contenu indisponible (SmartNotify AI n’invente jamais un message absent).'}
                        </p>

                        {selectedMsg.extractions.length > 0 && (
                          <div className="card" style={{ background: 'var(--bg-canvas)', padding: 14 }}>
                            <span className="eyebrow">Pièces jointes & extractions</span>
                            {selectedMsg.extractions.map((ex) => (
                              <p key={ex.id} className="muted" style={{ margin: '8px 0 0' }}>
                                <strong>[{ex.modality.toUpperCase()} · {ex.state}]</strong>{' '}
                                {ex.text || ex.error_code || 'Aucun texte extrait'}
                              </p>
                            ))}
                          </div>
                        )}

                        <div className="cluster" style={{ marginTop: 16 }}>
                          <button
                            type="button"
                            className="btn btn-primary"
                            disabled={draftBusy}
                            onClick={() => void generateDraftForMessage(selectedMsg.id)}
                          >
                            <IconDraft size={16} />
                            <span>{draftBusy ? 'Préparation…' : 'Préparer un brouillon'}</span>
                          </button>
                          <button
                            type="button"
                            className="btn"
                            onClick={() =>
                              void updateMessageState(selectedMsg.id, {
                                is_read: !selectedMsg.is_read,
                              })
                            }
                          >
                            {selectedMsg.is_read ? 'Marquer non lu' : 'Marquer lu'}
                          </button>
                          <button
                            type="button"
                            className="btn"
                            onClick={() =>
                              void updateMessageState(selectedMsg.id, {
                                is_handled: !selectedMsg.is_handled,
                              })
                            }
                          >
                            {selectedMsg.is_handled ? 'Rouvrir' : 'Marquer traité'}
                          </button>
                        </div>

                        <div className="cluster" style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                          <span className="text-xs">Corriger la priorité :</span>
                          {(['P1', 'P2', 'P3', 'review'] as Priority[]).map((p) => (
                            <button
                              key={p}
                              type="button"
                              className="btn btn-sm"
                              onClick={() => void correctPriority(selectedMsg.id, p)}
                            >
                              {p === 'review' ? 'À vérifier' : p}
                            </button>
                          ))}
                        </div>
                      </>
                    ) : (
                      <div className="empty-state">
                        <IconInbox size={26} />
                        <h3>Sélectionnez un message</h3>
                        <p className="muted" style={{ margin: 0 }}>
                          Consultez le détail, l’explication IA et préparez un brouillon sans quitter votre flux.
                        </p>
                      </div>
                    )}
                  </section>
                </div>
              </section>
            )}

            {/* ===============================================================
                SCREEN 3 — BROUILLONS IA
               =============================================================== */}
            {tab === 'drafts' && (
              <section aria-label="Brouillons IA">
                <div className="copilot-banner" data-animate="enter">
                  <span className="cluster">
                    <IconShield size={17} />
                    <span>Brouillon IA modifiable · Aucun envoi automatique</span>
                  </span>
                  <span className="text-xs" style={{ color: 'inherit' }}>
                    Vous gardez le contrôle absolu : relisez, ajustez, copiez.
                  </span>
                </div>

                {drafts.length === 0 && !selectedDraft ? (
                  <div className="card empty-state" data-animate="enter">
                    <IconDraft size={26} />
                    <h3>Aucun brouillon préparé</h3>
                    <p className="muted">
                      Ouvrez un message dans la Boîte de réception et cliquez sur « Préparer un brouillon ».
                    </p>
                    <button type="button" className="btn btn-primary" onClick={() => setTab('inbox')}>
                      Aller à la Boîte de réception
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="cluster" data-animate="enter" style={{ marginBottom: 14 }}>
                      {drafts.map((d) => (
                        <button
                          key={d.id}
                          type="button"
                          className={`btn btn-sm${selectedDraft?.id === d.id ? ' btn-rose' : ''}`}
                          onClick={() => void openDraft(d.id)}
                        >
                          <span>{d.subject || `Brouillon ${d.id.slice(0, 6)}`}</span>
                          <span className="text-xs">· v{d.version}</span>
                        </button>
                      ))}
                    </div>

                    {selectedDraft && (
                      <div className="draft-split" data-animate="enter">
                        {/* Left: Original Message Context (collapsible on mobile) */}
                        <article className="card" style={{ marginBottom: 0 }}>
                          <div className="card-header">
                            <span className="eyebrow">Message d’origine</span>
                            <button
                              type="button"
                              className="btn btn-sm mobile-only"
                              onClick={() => setMobileOriginOpen((v) => !v)}
                            >
                              {mobileOriginOpen ? 'Masquer' : 'Afficher'}
                            </button>
                          </div>
                          <div
                            style={{
                              display:
                                typeof window !== 'undefined' &&
                                window.innerWidth < 768 &&
                                !mobileOriginOpen
                                  ? 'none'
                                  : 'block',
                            }}
                          >
                            {draftOriginMsg ? (
                              <>
                                <h3 style={{ margin: '0 0 6px' }}>
                                  {draftOriginMsg.subject || '(Sans sujet)'}
                                </h3>
                                {draftOriginMsg.sender && (
                                  <p className="text-xs" style={{ margin: '0 0 10px' }}>
                                    De : {draftOriginMsg.sender}
                                  </p>
                                )}
                                <p style={{ whiteSpace: 'pre-wrap' }}>
                                  {draftOriginMsg.content || 'Contenu indisponible.'}
                                </p>
                              </>
                            ) : (
                              <p className="muted">
                                Contexte du message d’origine disponible depuis la Boîte de réception.
                              </p>
                            )}
                          </div>
                        </article>

                        {/* Right: Editable Draft Canvas */}
                        <article className="card" style={{ marginBottom: 0 }}>
                          <div className="card-header">
                            <div>
                              <span className="badge badge-unread">
                                Brouillon IA · Non envoyé
                              </span>
                              <span className="text-xs" style={{ marginLeft: 8 }}>
                                v{selectedDraft.version} · {draftDirty ? 'Modifications non enregistrées' : 'Enregistré'}
                              </span>
                            </div>
                            {activeDraftMeta && (
                              <span className="badge badge-neutral">
                                {activeDraftMeta.delivery_mode === 'copy_only'
                                  ? 'Copie uniquement'
                                  : 'Gmail (confirmation requise)'}
                              </span>
                            )}
                          </div>

                          <div className="row" style={{ marginBottom: 12 }}>
                            <span className="text-xs">Ton proposé :</span>
                            <div className="segmented" role="group" aria-label="Sélecteur de ton">
                              {TONES.map((t) => (
                                <button
                                  key={t.id}
                                  type="button"
                                  className="seg-btn"
                                  aria-pressed={draftTone === t.id}
                                  onClick={() => setDraftTone(t.id)}
                                >
                                  {t.label}
                                </button>
                              ))}
                            </div>
                          </div>

                          {draftBusy ? (
                            <div className="shimmer-box" aria-label="Génération en cours" />
                          ) : (
                            <textarea
                              aria-label="Texte du brouillon modifiable"
                              rows={8}
                              value={draftText}
                              onChange={(e) => {
                                setDraftText(e.target.value);
                                setDraftDirty(true);
                              }}
                            />
                          )}

                          <div className="cluster" style={{ marginTop: 14 }}>
                            <button
                              ref={copyBtnRef}
                              type="button"
                              className="btn btn-primary"
                              onClick={() => void copyDraft()}
                            >
                              {copiedJustNow ? <IconCheck size={16} /> : <IconCopy size={16} />}
                              <span>{copiedJustNow ? 'Copié ✓' : 'Copier le brouillon'}</span>
                            </button>
                            <button
                              type="button"
                              className="btn"
                              onClick={() => void saveDraft()}
                            >
                              Enregistrer
                            </button>
                            <button
                              type="button"
                              className="btn btn-rose"
                              disabled={draftBusy}
                              onClick={() => void regenerateSelectedDraft(draftTone)}
                            >
                              <IconSparkle size={15} />
                              <span>Régénérer</span>
                            </button>
                          </div>
                        </article>
                      </div>
                    )}
                  </>
                )}
              </section>
            )}

            {/* ===============================================================
                SCREEN 4 — TÂCHES & RAPPELS
               =============================================================== */}
            {tab === 'reminders' && (
              <section aria-label="Tâches et rappels">
                <div className="row" data-animate="enter" style={{ marginBottom: 14 }}>
                  <div className="segmented" role="group" aria-label="Mode d'affichage">
                    <button
                      type="button"
                      className="seg-btn"
                      aria-pressed={taskViewMode === 'list'}
                      onClick={() => setTaskViewMode('list')}
                    >
                      Liste
                    </button>
                    <button
                      type="button"
                      className="seg-btn"
                      aria-pressed={taskViewMode === 'calendar'}
                      onClick={() => setTaskViewMode('calendar')}
                    >
                      Calendrier
                    </button>
                  </div>

                  <div className="cluster">
                    <select
                      aria-label="Filtrer tâches par source"
                      value={taskFilterSource}
                      onChange={(e) => setTaskFilterSource(e.target.value)}
                      style={{ width: 'auto', minWidth: 155 }}
                    >
                      <option value="">Toutes sources</option>
                      <option value="manual">iPhone / Manuel</option>
                      <option value="gmail">Gmail</option>
                      <option value="telegram">Telegram</option>
                      <option value="whatsapp_business">WhatsApp</option>
                      <option value="linkedin_notification">LinkedIn</option>
                    </select>
                    <select
                      aria-label="Filtrer tâches par état"
                      value={taskFilterState}
                      onChange={(e) => setTaskFilterState(e.target.value)}
                      style={{ width: 'auto', minWidth: 135 }}
                    >
                      <option value="">Tous états</option>
                      <option value="open">Ouvertes</option>
                      <option value="done">Terminées</option>
                      <option value="cancelled">Annulées</option>
                    </select>
                    <button type="button" className="btn btn-sm" onClick={() => void downloadIcs()}>
                      Exporter .ics
                    </button>
                  </div>
                </div>

                {/* Dedicated Ambiguous Dates Validation Block */}
                {taskGroups.ambiguous.length > 0 && (
                  <section
                    className="ambiguous-panel"
                    data-animate="enter"
                    aria-label="Dates ambiguës à confirmer"
                  >
                    <div className="cluster" style={{ marginBottom: 10 }}>
                      <IconClock size={18} />
                      <h3 className="card-title">Dates ambiguës à confirmer</h3>
                      <span className="badge badge-review tabular">
                        {taskGroups.ambiguous.length}
                      </span>
                    </div>
                    <p className="muted" style={{ marginTop: 0, marginBottom: 14 }}>
                      Ces échéances détectées manquent de précision (ex. « vendredi »). Confirmez la date exacte avant qu’un rappel ne soit programmé.
                    </p>
                    {taskGroups.ambiguous.map(renderTaskRow)}
                  </section>
                )}

                {/* Quick Manual Task Creation */}
                <form className="card" data-animate="enter" onSubmit={createTask}>
                  <div className="cluster">
                    <input
                      aria-label="Titre de la nouvelle tâche"
                      placeholder="Ajouter une tâche ou un rappel manuel…"
                      value={newTaskTitle}
                      onChange={(e) => setNewTaskTitle(e.target.value)}
                      required
                      style={{ flex: '1 1 220px' }}
                    />
                    <input
                      type="datetime-local"
                      aria-label="Échéance de la nouvelle tâche"
                      value={newTaskDue}
                      onChange={(e) => setNewTaskDue(e.target.value)}
                      style={{ width: 'auto', minWidth: 210 }}
                    />
                    <button className="btn btn-primary">Ajouter</button>
                  </div>
                </form>

                <div ref={taskViewRef}>
                  {unifiedTasks.length === 0 && (
                    <div className="card empty-state">
                      <IconCheck size={24} />
                      <h3>Aucune tâche en attente</h3>
                      <p className="muted" style={{ margin: 0 }}>
                        Vos réunions, devoirs et échéances confirmées apparaîtront ici.
                      </p>
                    </div>
                  )}

                  {taskViewMode === 'list' && (
                    <>
                      {taskGroups.today.length > 0 && (
                        <>
                          <h3 className="task-group-title">Aujourd’hui</h3>
                          {taskGroups.today.map(renderTaskRow)}
                        </>
                      )}
                      {taskGroups.upcoming.length > 0 && (
                        <>
                          <h3 className="task-group-title">À venir</h3>
                          {taskGroups.upcoming.map(renderTaskRow)}
                        </>
                      )}
                      {taskGroups.undated.length > 0 && (
                        <>
                          <h3 className="task-group-title">Sans date</h3>
                          {taskGroups.undated.map(renderTaskRow)}
                        </>
                      )}
                      {taskGroups.completed.length > 0 && (
                        <>
                          <h3 className="task-group-title">Terminées / Annulées</h3>
                          {taskGroups.completed.map(renderTaskRow)}
                        </>
                      )}
                    </>
                  )}

                  {taskViewMode === 'calendar' && (
                    <div className="calendar-grid">
                      {taskGroups.sortedDays.map(([dayKey, items]) => (
                        <section key={dayKey} className="calendar-day" aria-label={dayKey}>
                          <h4 className="tabular">{formatDayHeading(dayKey)}</h4>
                          {items.map((item) => (
                            <div key={item.id} className="calendar-item">
                              <strong>{item.title}</strong>
                              <div className="text-xs tabular" style={{ marginTop: 4 }}>
                                {formatDateTime(item.due_at)} · {sourceKindLabel(item.source_kind)}
                              </div>
                              {item.message_id && (
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  style={{ marginTop: 8 }}
                                  onClick={() => void openOriginMessage(item.message_id!)}
                                >
                                  Message d’origine
                                </button>
                              )}
                            </div>
                          ))}
                        </section>
                      ))}
                    </div>
                  )}
                </div>
              </section>
            )}

            {/* ===============================================================
                SOURCES & COFFRE
               =============================================================== */}
            {tab === 'sources' && (
              <section aria-label="Sources connectées">
                <div className="greeting-block" data-animate="enter">
                  <h2 className="greeting-title">Sources & Coffre-fort</h2>
                  <p className="greeting-sub">
                    Contrôle explicite par source : mettez en pause ou révoquez un accès en un clic.
                  </p>
                </div>
                {sources.map((s) => (
                  <article key={s.id} className="card" data-animate="enter">
                    <div className="row">
                      <div className="cluster">
                        <span
                          className={`status-dot ${
                            s.status === 'connected'
                              ? 'status-dot-ok'
                              : s.status === 'paused'
                                ? 'status-dot-off'
                                : 'status-dot-warn'
                          }`}
                        />
                        <strong>{s.label}</strong>
                        <span className="badge badge-neutral">{sourceKindLabel(s.kind)}</span>
                      </div>
                      <span className="text-xs tabular">
                        {s.status} · {s.message_count} messages
                      </span>
                    </div>
                    <p className="muted" style={{ margin: '10px 0 14px' }}>
                      {s.capabilities.limits}
                    </p>
                    {s.last_error && <div className="error-banner">{s.last_error}</div>}
                    <div className="cluster">
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() =>
                          setConfirmSource({
                            source: s,
                            action: s.enabled ? 'pause' : 'resume',
                          })
                        }
                      >
                        {s.enabled ? 'Mettre en pause' : 'Reprendre'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-rose"
                        onClick={() => setConfirmSource({ source: s, action: 'revoke' })}
                      >
                        Révoquer l’accès
                      </button>
                    </div>
                  </article>
                ))}
              </section>
            )}

            {/* ===============================================================
                IMPORTER (PC & iPHONE)
               =============================================================== */}
            {tab === 'import' && (
              <section aria-label="Import volontaire">
                <div className="greeting-block" data-animate="enter">
                  <h2 className="greeting-title">Importer un contenu</h2>
                  <p className="greeting-sub">
                    Partagez un texte, un PDF, une capture ou une note vocale (≤ 10 Mio) pour analyse chiffrée.
                  </p>
                </div>
                <form className="card" data-animate="enter" onSubmit={submitShare}>
                  <label htmlFor="imp-subj" className="text-xs" style={{ display: 'block', marginBottom: 6 }}>
                    Sujet (optionnel)
                  </label>
                  <input
                    id="imp-subj"
                    value={shareSubject}
                    onChange={(e) => setShareSubject(e.target.value)}
                  />
                  <label htmlFor="imp-text" className="text-xs" style={{ display: 'block', margin: '12px 0 6px' }}>
                    Texte ou extrait copié
                  </label>
                  <textarea
                    id="imp-text"
                    rows={4}
                    value={shareText}
                    onChange={(e) => setShareText(e.target.value)}
                  />
                  <label htmlFor="imp-file" className="text-xs" style={{ display: 'block', margin: '12px 0 6px' }}>
                    Fichier (PDF, PNG/JPEG/WEBP, audio, .txt ≤ 10 Mio)
                  </label>
                  <input
                    id="imp-file"
                    type="file"
                    onChange={(e) => setShareFile(e.target.files?.[0] ?? null)}
                  />
                  <button className="btn btn-primary" style={{ marginTop: 14 }}>
                    <IconUpload size={16} /> Importer dans SmartNotify
                  </button>
                </form>
              </section>
            )}

            {/* ===============================================================
                PARAMÈTRES, VIP, MFA & RGPD
               =============================================================== */}
            {tab === 'settings' && (
              <section aria-label="Paramètres et sécurité">
                <div className="greeting-block" data-animate="enter">
                  <h2 className="greeting-title">Paramètres & Coffre-fort</h2>
                  <p className="greeting-sub">
                    Personnalisation IA opt-in, contacts VIP, double authentification MFA et droits sur vos données.
                  </p>
                </div>

                {prefs && (
                  <div className="card" data-animate="enter">
                    <h3 className="card-title" style={{ marginBottom: 10 }}>Apprentissage personnalisé</h3>
                    <label className="filter-check" style={{ width: '100%', borderRadius: 12 }}>
                      <input
                        type="checkbox"
                        checked={prefs.training_opt_in}
                        onChange={(e) => {
                          const next = { ...prefs, training_opt_in: e.target.checked };
                          setPrefs(next);
                          void runSafe(async () => {
                            await api.request('/preferences', { method: 'PATCH', body: next });
                            showToast('Préférence d’apprentissage enregistrée');
                            await loadTab('settings', true);
                          });
                        }}
                      />
                      <span>Autoriser l’entraînement personnalisé opt-in sur mes corrections consenties</span>
                    </label>
                    {insights && (
                      <div style={{ marginTop: 12 }}>
                        <p className="muted" style={{ margin: '0 0 8px' }}>
                          Modèle actif : <strong>{insights.active_version}</strong> · Statut : {insights.training_status} ({insights.eligible_feedback_count}/{insights.min_required_feedback})
                        </p>
                        <div className="cluster">
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() =>
                              void runSafe(async () => {
                                await api.request('/classification/train', { method: 'POST' });
                                showToast('Évaluation du candidat terminée');
                                await loadTab('settings', true);
                              })
                            }
                          >
                            Entraîner candidat
                          </button>
                          {insights.can_rollback && (
                            <button
                              type="button"
                              className="btn btn-sm btn-rose"
                              onClick={() =>
                                void runSafe(async () => {
                                  await api.request('/classification/rollback', { method: 'POST' });
                                  showToast('Modèle précédent restauré');
                                  await loadTab('settings', true);
                                })
                              }
                            >
                              Rollback
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                <div className="card" data-animate="enter">
                  <h3 className="card-title" style={{ marginBottom: 10 }}>Contacts VIP</h3>
                  {vips.map((v) => (
                    <div key={v.id} className="row" style={{ padding: '6px 0' }}>
                      <span>
                        <strong>{v.name}</strong> {v.address ? `(${v.address})` : ''}
                      </span>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() =>
                          void runSafe(async () => {
                            await api.request(`/vip/contacts/${v.id}`, { method: 'DELETE' });
                            showToast('Contact VIP retiré');
                            await loadTab('settings', true);
                          })
                        }
                      >
                        Retirer
                      </button>
                    </div>
                  ))}
                  <div className="cluster" style={{ marginTop: 10 }}>
                    <input
                      aria-label="Nom VIP"
                      placeholder="Nom VIP"
                      value={vipName}
                      onChange={(e) => setVipName(e.target.value)}
                      style={{ maxWidth: 190 }}
                    />
                    <input
                      aria-label="Email VIP"
                      placeholder="Email (optionnel)"
                      value={vipAddr}
                      onChange={(e) => setVipAddr(e.target.value)}
                      style={{ maxWidth: 230 }}
                    />
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() =>
                        void runSafe(async () => {
                          if (!vipName.trim()) return;
                          await api.request('/vip/contacts', {
                            method: 'POST',
                            body: { name: vipName.trim(), address: vipAddr.trim() || null },
                          });
                          setVipName('');
                          setVipAddr('');
                          showToast('Contact VIP ajouté');
                          await loadTab('settings', true);
                        })
                      }
                    >
                      Ajouter VIP
                    </button>
                  </div>
                </div>

                <div className="card" data-animate="enter">
                  <h3 className="card-title" style={{ marginBottom: 10 }}>
                    Double authentification (MFA TOTP)
                  </h3>
                  <div className="cluster">
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        void runSafe(async () => {
                          const res = await api.request<{ secret: string; recovery_codes: string[] }>(
                            '/auth/mfa/enroll',
                            { method: 'POST' },
                          );
                          setMfaSecret(res.secret);
                          setMfaRecovery(res.recovery_codes);
                          showToast('Secret TOTP généré · validez un code à 6 chiffres');
                        })
                      }
                    >
                      Activer MFA TOTP
                    </button>
                    <input
                      aria-label="Code MFA TOTP ou secours"
                      placeholder="Code 6 chiffres ou secours"
                      value={mfaVerifyCode}
                      onChange={(e) => setMfaVerifyCode(e.target.value)}
                      style={{ maxWidth: 210 }}
                    />
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() =>
                        void runSafe(async () => {
                          await api.request('/auth/mfa/verify', {
                            method: 'POST',
                            body: { code: mfaVerifyCode.trim() },
                          });
                          setMfaVerifyCode('');
                          showToast('MFA TOTP activé');
                        })
                      }
                    >
                      Valider
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        void runSafe(async () => {
                          await api.request('/auth/mfa/disable', {
                            method: 'POST',
                            body: { code: mfaVerifyCode.trim() },
                          });
                          setMfaVerifyCode('');
                          setMfaSecret(null);
                          showToast('MFA TOTP désactivé');
                        })
                      }
                    >
                      Désactiver
                    </button>
                  </div>
                  {mfaSecret && (
                    <p className="muted" style={{ marginTop: 10 }}>
                      Clé TOTP : <code>{mfaSecret}</code> · Secours :{' '}
                      <code>{mfaRecovery.join(', ')}</code>
                    </p>
                  )}
                </div>

                <div className="card" data-animate="enter">
                  <h3 className="card-title" style={{ marginBottom: 10 }}>
                    Confidentialité, Rétention & Purge
                  </h3>
                  {retention && (
                    <p className="muted" style={{ marginTop: 0 }}>
                      Rétention : brut {retention.raw_days} j · normalisé {retention.normalized_days} j · pièces jointes {retention.attachment_days} j.
                    </p>
                  )}
                  <div className="cluster" style={{ marginBottom: 12 }}>
                    <button type="button" className="btn btn-sm" onClick={() => void exportPrivacyData()}>
                      Exporter mes données (JSON)
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        void runSafe(async () => {
                          await api.request('/privacy/retention/enforce', { method: 'POST' });
                          showToast('Politique de rétention appliquée');
                        })
                      }
                    >
                      Appliquer la rétention
                    </button>
                  </div>
                  <div className="cluster">
                    <input
                      type="password"
                      aria-label="Mot de passe pour purge"
                      placeholder="Mot de passe"
                      value={purgePassword}
                      onChange={(e) => setPurgePassword(e.target.value)}
                      style={{ maxWidth: 180 }}
                    />
                    <input
                      aria-label="Phrase de confirmation"
                      placeholder="SUPPRIMER MES DONNEES"
                      value={purgePhrase}
                      onChange={(e) => setPurgePhrase(e.target.value)}
                      style={{ maxWidth: 220 }}
                    />
                    <button
                      type="button"
                      className="btn btn-sm btn-rose"
                      onClick={() =>
                        void runSafe(async () => {
                          await api.request('/privacy/purge', {
                            method: 'POST',
                            body: { password: purgePassword, confirm_phrase: purgePhrase },
                          });
                          setPurgePassword('');
                          setPurgePhrase('');
                          await handleLogout();
                        })
                      }
                    >
                      Purger mes données
                    </button>
                  </div>
                </div>
              </section>
            )}
          </div>
        </main>
      </div>

      {/* iPhone Mobile-First Bottom Tab Bar (5 core thumb-zone tabs) */}
      <nav className="bottom-nav" aria-label="Navigation mobile">
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'home' ? 'page' : undefined}
          onClick={() => setTab('home')}
        >
          <IconHome size={19} />
          <span>Accueil</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'inbox' ? 'page' : undefined}
          onClick={() => setTab('inbox')}
        >
          <IconInbox size={19} />
          <span>Boîte</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'drafts' ? 'page' : undefined}
          onClick={() => setTab('drafts')}
        >
          <IconDraft size={19} />
          <span>Brouillons</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'reminders' ? 'page' : undefined}
          onClick={() => setTab('reminders')}
        >
          <IconCalendar size={19} />
          <span>Tâches</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={
            tab === 'sources' || tab === 'import' || tab === 'settings' ? 'page' : undefined
          }
          onClick={() => setTab(tab === 'settings' ? 'sources' : 'settings')}
        >
          <IconSettings size={19} />
          <span>Coffre</span>
        </button>
      </nav>

      {/* Floating Overlays (90/10 Glass Rule) */}
      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        actions={commandActions}
        onQuickSearch={(q) => {
          setSearchQuery(q);
          setTab('inbox');
        }}
      />

      {confirmSource && (
        <ConfirmSourceModal
          title={
            confirmSource.action === 'revoke'
              ? `Révoquer ${confirmSource.source.label} ?`
              : confirmSource.action === 'pause'
                ? `Mettre en pause ${confirmSource.source.label} ?`
                : `Réactiver ${confirmSource.source.label} ?`
          }
          description={
            confirmSource.action === 'revoke'
              ? 'Les jetons stockés seront effacés et la synchronisation s’arrêtera immédiatement.'
              : confirmSource.action === 'pause'
                ? 'Aucun nouveau message ne sera collecté tant que la source restera en pause.'
                : 'La collecte reprendra depuis le dernier curseur enregistré.'
          }
          confirmLabel={
            confirmSource.action === 'revoke'
              ? 'Révoquer'
              : confirmSource.action === 'pause'
                ? 'Mettre en pause'
                : 'Reprendre'
          }
          onConfirm={() => void executeConfirmedSourceAction()}
          onCancel={() => setConfirmSource(null)}
        />
      )}

      <FloatingToast message={toastMsg} />
    </div>
  );
}
