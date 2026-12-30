import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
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
  captureFlipState,
  getReducedMotionPreference,
  playInboxListFlip,
  playNavIndicatorFlip,
  runConfirmationPop,
  runTactilePress,
  setReducedMotionPreference,
  useGSAP,
  useKpiCount,
  usePanelCrossfade,
  useViewEntrance,
  type FlipState,
} from './lib/motion';

type Tab = 'home' | 'inbox' | 'drafts' | 'reminders' | 'sources' | 'import' | 'settings';
type DraftTone = 'professionnel' | 'concis' | 'cordial';
type ThemeMode = 'dark' | 'light';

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
  import: 'Importer',
  settings: 'Paramètres',
};

function TelemetryValue({ value, animate }: { value: number; animate: boolean }) {
  const ref = useRef<HTMLSpanElement | null>(null);
  useKpiCount(ref, value, animate);
  return (
    <span ref={ref} className="telemetry-value">
      {value}
    </span>
  );
}

const THEME_STORAGE_KEY = 'smartnotify-theme-v2';

export default function App() {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    if (typeof window === 'undefined') return 'dark';
    try {
      const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
      if (saved === 'dark' || saved === 'light') return saved;
    } catch {
      // Ignore storage restrictions.
    }
    return 'dark';
  });

  const [reducedMotion, setReducedMotion] = useState<boolean>(() =>
    getReducedMotionPreference(),
  );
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
  const [dashboardTasks, setDashboardTasks] = useState<UnifiedTaskItem[]>([]);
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

  // Inline editable AI draft inside the Inbox 3rd pane
  const [inlineDraft, setInlineDraft] = useState<DraftDetail | null>(null);
  const [inlineDraftText, setInlineDraftText] = useState('');
  const [inlineCopied, setInlineCopied] = useState(false);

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

  const appShellRef = useRef<HTMLDivElement | null>(null);
  const loginShellRef = useRef<HTMLElement | null>(null);
  const viewRef = useRef<HTMLDivElement | null>(null);
  const inboxQueueRef = useRef<HTMLDivElement | null>(null);
  const detailPaneRef = useRef<HTMLElement | null>(null);
  const draftCanvasRef = useRef<HTMLElement | null>(null);
  const taskViewRef = useRef<HTMLDivElement | null>(null);
  const copyBtnRef = useRef<HTMLButtonElement | null>(null);
  const inlineCopyBtnRef = useRef<HTMLButtonElement | null>(null);
  const navFlipStateRef = useRef<FlipState | null>(null);
  const segFlipStateRef = useRef<FlipState | null>(null);
  const inboxFlipStateRef = useRef<FlipState | null>(null);
  const selectedMsgIdRef = useRef<string | null>(null);

  const { contextSafe } = useGSAP({ scope: appShellRef });

  const switchTab = useCallback(
    (next: Tab) => {
      if (next === tab) return;
      if (appShellRef.current) {
        const bars = appShellRef.current.querySelectorAll(
          '.nav-active-bar, .bottom-nav-bar',
        );
        if (bars.length) {
          navFlipStateRef.current = captureFlipState(bars);
        }
      }
      setTab(next);
    },
    [tab],
  );

  const captureInboxFlip = useCallback(() => {
    if (!inboxQueueRef.current) return;
    const rows = inboxQueueRef.current.querySelectorAll('.msg-row');
    if (rows.length) {
      inboxFlipStateRef.current = captureFlipState(rows);
    }
  }, []);

  const triggerTactile = contextSafe((el: HTMLElement | null) => {
    runTactilePress(el);
  });

  const triggerConfirmFeedback = contextSafe((el: HTMLElement | null) => {
    runConfirmationPop(el);
  });

  const switchTone = useCallback(
    (nextTone: DraftTone, triggerEl?: HTMLElement | null) => {
      if (nextTone === draftTone) return;
      if (appShellRef.current) {
        const pill = appShellRef.current.querySelector('[data-flip-id="tone-active-pill"]');
        if (pill) segFlipStateRef.current = captureFlipState(pill);
      }
      triggerTactile(triggerEl ?? null);
      setDraftTone(nextTone);
    },
    [draftTone, triggerTactile],
  );

  const switchTaskView = useCallback(
    (nextMode: 'list' | 'calendar') => {
      if (nextMode === taskViewMode) return;
      if (appShellRef.current) {
        const pill = appShellRef.current.querySelector('[data-flip-id="taskview-active-pill"]');
        if (pill) segFlipStateRef.current = captureFlipState(pill);
      }
      setTaskViewMode(nextMode);
    },
    [taskViewMode],
  );

  useEffect(() => {
    setReducedMotionPreference(reducedMotion);
  }, [reducedMotion]);

  useEffect(() => {
    selectedMsgIdRef.current = selectedMsg?.id ?? null;
  }, [selectedMsg]);

  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.documentElement.setAttribute('data-theme', theme);
    }
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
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
    const t = setTimeout(() => setToastMsg(''), 3000);
    return () => clearTimeout(t);
  }, [toastMsg]);

  // GSAP calm choreographed entrance on login screen & tab switches (never replayed on silent auto-refresh).
  useViewEntrance(loginShellRef, [authenticated], !authenticated);
  useViewEntrance(viewRef, [authenticated, tab], authenticated);

  // GSAP subtle crossfade on detail switch, draft tone switch, and Liste <-> Calendrier toggle.
  usePanelCrossfade(detailPaneRef, [selectedMsg?.id], Boolean(selectedMsg));
  usePanelCrossfade(
    draftCanvasRef,
    [draftTone, selectedDraft?.id],
    tab === 'drafts' && Boolean(selectedDraft),
  );
  usePanelCrossfade(taskViewRef, [taskViewMode, tab], tab === 'reminders');

  // GSAP Flip glide for active nav left bar / mobile top bar.
  useLayoutEffect(() => {
    const state = navFlipStateRef.current;
    if (!state) return;
    navFlipStateRef.current = null;
    playNavIndicatorFlip(state);
  }, [tab]);

  // GSAP Flip glide for Tone selector & Tasks Liste <-> Calendrier segmented tabs.
  useLayoutEffect(() => {
    const state = segFlipStateRef.current;
    if (!state) return;
    segFlipStateRef.current = null;
    playNavIndicatorFlip(state);
  }, [draftTone, taskViewMode]);

  // Keyboard triage shortcuts (J = next message, K = previous message) in Boîte de réception.
  useEffect(() => {
    if (!authenticated || tab !== 'inbox' || cmdOpen) return;
    const onTriageKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const key = e.key.toLowerCase();
      if (key !== 'j' && key !== 'k') return;
      const items = messages?.items ?? [];
      if (!items.length) return;
      e.preventDefault();
      const idx = items.findIndex((m) => m.id === selectedMsgIdRef.current);
      const nextIdx =
        key === 'j'
          ? idx < 0
            ? 0
            : Math.min(items.length - 1, idx + 1)
          : idx <= 0
            ? 0
            : idx - 1;
      const nextItem = items[nextIdx];
      if (nextItem && nextItem.id !== selectedMsgIdRef.current) {
        void openMessage(nextItem.id);
      }
    };
    window.addEventListener('keydown', onTriageKey);
    return () => window.removeEventListener('keydown', onTriageKey);
  }, [authenticated, tab, cmdOpen, messages]);

  // GSAP Flip reposition for Inbox rows after user filter / search / Traité action (never on auto-refresh).
  const inboxItemSignature = messages?.items.map((m) => `${m.id}:${m.is_handled}`).join('|') ?? '';
  useLayoutEffect(() => {
    const state = inboxFlipStateRef.current;
    if (!state) return;
    inboxFlipStateRef.current = null;
    playInboxListFlip(state);
  }, [inboxItemSignature]);

  // Debounce inbox search (300ms) while preserving all other filters.
  useEffect(() => {
    const timer = setTimeout(() => {
      if (tab === 'inbox') captureInboxFlip();
      setDebouncedSearch(searchQuery.trim());
      setInboxOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchQuery, tab, captureInboxFlip]);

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
          const [s, src, recent, tasksPage] = await Promise.all([
            api.request<DashboardSummary>('/dashboard/summary'),
            api.request<ConnectorStatus[]>('/sources/status'),
            api.request<Page<MessageItem>>('/messages?limit=8&handled=false'),
            api.request<Page<UnifiedTaskItem>>('/tasks/unified?limit=6&state=open'),
          ]);
          setSummary(s);
          setSources(src);
          setDashboardTasks(tasksPage.items);
          const rank: Record<Priority, number> = { P1: 0, review: 1, P2: 2, P3: 3 };
          const ordered = [...recent.items].sort(
            (a, b) => rank[a.priority] - rank[b.priority],
          );
          setFocusMessages(ordered.slice(0, 6));
          if (!kpiAnimatedOnce) setKpiAnimatedOnce(true);
          setLastRefreshedAt(new Date().toLocaleTimeString('fr-FR', { timeStyle: 'short' }));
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
          setLastRefreshedAt(new Date().toLocaleTimeString('fr-FR', { timeStyle: 'short' }));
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
    setDashboardTasks([]);
    setMessages(null);
    setSelectedMsg(null);
    setInlineDraft(null);
    setInlineDraftText('');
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
      setInlineDraft(null);
      setInlineDraftText('');
      setInlineCopied(false);
    });
  }

  async function openOriginMessage(messageId: string) {
    switchTab('inbox');
    await openMessage(messageId);
  }

  async function updateMessageState(
    id: string,
    patch: { is_read?: boolean; is_handled?: boolean },
  ) {
    captureInboxFlip();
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

  async function generateDraftForMessage(messageId: string, inline = false) {
    setDraftBusy(true);
    await runSafe(async () => {
      const created = await api.request<DraftDetail>(`/messages/${messageId}/drafts`, {
        method: 'POST',
        body: { tone: draftTone, language: 'auto' },
      });
      if (inline) {
        setInlineDraft(created);
        setInlineDraftText(created.body);
        setInlineCopied(false);
        showToast('Brouillon IA prêt dans le volet · aucun envoi automatique');
      } else {
        setSelectedDraft(created);
        setDraftText(created.body);
        setDraftDirty(false);
        switchTab('drafts');
        try {
          setDraftOriginMsg(await api.request<MessageDetail>(`/messages/${messageId}`));
        } catch {
          setDraftOriginMsg(null);
        }
        showToast('Brouillon IA préparé · aucun envoi automatique');
      }
    });
    setDraftBusy(false);
  }

  async function saveInlineDraft() {
    if (!inlineDraft) return;
    await runSafe(async () => {
      const updated = await api.request<DraftDetail>(`/drafts/${inlineDraft.id}`, {
        method: 'PATCH',
        body: { body: inlineDraftText, version: inlineDraft.version, state: 'saved' },
      });
      setInlineDraft(updated);
      showToast(`Brouillon enregistré (v${updated.version})`);
    });
  }

  async function copyInlineDraft() {
    if (!inlineDraftText) return;
    triggerTactile(inlineCopyBtnRef.current);
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(inlineDraftText);
    }
    setInlineCopied(true);
    showToast('Brouillon copié dans le presse-papiers');
    setTimeout(() => setInlineCopied(false), 2000);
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
    triggerTactile(copyBtnRef.current);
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

  async function confirmOrRescheduleTask(
    item: UnifiedTaskItem,
    triggerEl?: HTMLElement | null,
  ) {
    const value = taskDates[item.id];
    if (!value) {
      setErrorMsg('Choisis une date et une heure locales avant de confirmer.');
      return;
    }
    triggerConfirmFeedback(triggerEl ?? null);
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
    switchTab('inbox');
  }

  const commandActions: CommandAction[] = useMemo(
    () => [
      { id: 'go-home', label: 'Tableau de bord', hint: 'Vue synthétique', run: () => switchTab('home') },
      { id: 'go-p1', label: 'Filtrer P1 Urgents', hint: 'Boîte', run: () => jumpToInboxFilter({ priority: 'P1' }) },
      { id: 'go-review', label: 'Ouvrir « À vérifier »', hint: 'Incertitude IA', run: () => jumpToInboxFilter({ priority: 'review' }) },
      { id: 'go-unread', label: 'Filtrer Non lus', hint: 'Boîte', run: () => jumpToInboxFilter({ read: 'unread' }) },
      { id: 'go-drafts', label: 'Brouillons IA', hint: 'Manuel · non envoyé', run: () => switchTab('drafts') },
      { id: 'go-tasks', label: 'Tâches & Rappels', hint: 'Liste / Calendrier', run: () => switchTab('reminders') },
      { id: 'go-import', label: 'Importer PDF, vocal ou texte', hint: 'Partage volontaire', run: () => switchTab('import') },
      { id: 'go-sources', label: 'Sources & Coffre', hint: 'Pause / Révocation', run: () => switchTab('sources') },
      { id: 'go-settings', label: 'Paramètres, VIP & MFA', hint: 'Sécurité', run: () => switchTab('settings') },
    ],
    [switchTab],
  );

  // =========================================================================
  // Login Vault View (Split Asymmetric Obsidian Command Center — 100dvh)
  // =========================================================================
  if (!authenticated) {
    return (
      <main ref={loginShellRef} className="login-shell">
        <div className="login-theme-corner">
          <button
            type="button"
            className="btn btn-icon"
            aria-label={theme === 'dark' ? 'Activer le mode clair' : 'Activer le mode sombre'}
            title={theme === 'dark' ? 'Mode clair' : 'Mode sombre'}
            onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
          >
            {theme === 'dark' ? <IconSun size={16} /> : <IconMoon size={16} />}
          </button>
        </div>

        {/* Left Showcase Panel (~55% desktop) */}
        <section className="login-showcase" aria-label="Présentation SmartNotify AI">
          <div className="cluster" data-animate="enter">
            <div className="brand-logo">
              <IconShield size={16} />
            </div>
            <div>
              <h1 className="brand-title">SmartNotify AI</h1>
              <span className="brand-sub">v1.0 · command center</span>
            </div>
          </div>

          <div className="login-showcase-body">
            <span className="eyebrow" data-animate="enter">
              <span className="status-dot status-dot-live" />
              <span>Copilote multi-canal · contrôle humain absolu</span>
            </span>

            <h2 className="login-headline" data-animate="enter">
              Un seul centre de commande. Zéro bruit.
            </h2>

            <p className="login-lead" data-animate="enter">
              Centralisez Gmail, Telegram, WhatsApp, LinkedIn et vos captures iPhone dans une file prioritaire chiffrée — sans aucun envoi autonome.
            </p>

            <div className="login-pillars" data-animate="enter">
              <div className="login-pillar-row">
                <span className="login-pillar-left">
                  <span className="status-dot status-dot-p1" />
                  <span>Triage IA P1 / P2 / P3 &amp; À vérifier</span>
                </span>
                <span className="text-xs mono">FR · EN · AR</span>
              </div>
              <div className="login-pillar-row">
                <span className="login-pillar-left">
                  <span className="status-dot status-dot-live" />
                  <span>Brouillons éditables · Zéro envoi auto</span>
                </span>
                <span className="text-xs mono">Copie manuelle</span>
              </div>
              <div className="login-pillar-row">
                <span className="login-pillar-left">
                  <span className="status-dot status-dot-review" />
                  <span>Coffre chiffré AES-128 · TOTP MFA</span>
                </span>
                <span className="text-xs mono">SQLite local</span>
              </div>
            </div>

            {/* Miniature P1 Triage Preview Card */}
            <article className="login-preview" data-animate="enter" aria-label="Aperçu triage P1">
              <div className="row">
                <div className="meta-line">
                  <PriorityBadge priority="P1" />
                  <span>Telegram</span>
                  <span className="meta-sep">·</span>
                  <span>Échéance détectée</span>
                  <span className="meta-sep">·</span>
                  <span className="mono">16:00</span>
                </div>
                <span className="status-tag status-tag-accent">Brouillon prêt</span>
              </div>
              <div className="login-preview-title">
                Validation finale livrable client avant 16h
              </div>
              <p className="login-preview-text">
                Merci de confirmer la version signée du dossier avant la réunion de clôture.
              </p>
              <div className="meta-line mono">
                <span>Action requise : relecture &amp; copie manuelle</span>
              </div>
            </article>
          </div>

          <div className="meta-line mono" data-animate="enter">
            <IconShield size={13} />
            <span>Chiffrement Fernet au repos · Sessions révocables · Aucun cache privé hors ligne</span>
          </div>
        </section>

        {/* Right Auth Panel (~45% desktop, full-width mobile) */}
        <section className="login-auth-pane" aria-label="Connexion sécurisée">
          <div className="login-auth-col">
            <div className="login-mobile-brand" data-animate="enter">
              <div className="brand-logo">
                <IconShield size={16} />
              </div>
              <div>
                <div className="brand-title">SmartNotify AI</div>
                <span className="brand-sub">Un seul centre de commande · E2E</span>
              </div>
            </div>

            <div className="login-auth-header" data-animate="enter">
              <h2>Accéder au coffre</h2>
              <p className="muted" style={{ margin: 0 }}>
                Authentification locale chiffrée · session en mémoire uniquement.
              </p>
            </div>

            {errorMsg && (
              <div className="error-banner" role="alert">
                <span>{errorMsg}</span>
              </div>
            )}

            <form onSubmit={handleLogin}>
              <div className="login-field" data-animate="enter">
                <label htmlFor="login-user">Identifiant</label>
                <input
                  id="login-user"
                  name="username"
                  autoComplete="username"
                  placeholder="Nom de compte local"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                />
              </div>

              <div className="login-field" data-animate="enter">
                <label htmlFor="login-pass">Mot de passe</label>
                <input
                  id="login-pass"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  placeholder="••••••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>

              <div className="login-field" data-animate="enter">
                <label htmlFor="login-totp">Code MFA TOTP ou secours (si activé)</label>
                <input
                  id="login-totp"
                  name="totp_code"
                  inputMode="numeric"
                  placeholder="Optionnel · 6 chiffres"
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value)}
                />
              </div>

              <button className="btn btn-primary login-submit" data-animate="enter">
                Ouvrir la session
              </button>
            </form>
          </div>
        </section>
      </main>
    );
  }

  const heroFocus = focusMessages[0] ?? null;
  const remainingFocus = focusMessages.slice(1, 6);
  const activeDraftMeta = selectedDraft
    ? drafts.find((d) => d.id === selectedDraft.id) ?? null
    : null;

  const renderTaskRow = (item: UnifiedTaskItem) => {
    const tagClass =
      item.task_state === 'done'
        ? 'status-tag-accent'
        : item.reminder_state === 'review'
          ? 'status-tag-review'
          : item.reminder_state === 'cancelled'
            ? ''
            : 'status-tag-P2';
    const tagLabel =
      item.task_state === 'done'
        ? 'Terminée'
        : item.reminder_state === 'review'
          ? 'Date à confirmer'
          : item.reminder_state === 'cancelled'
            ? 'Rappel annulé'
            : 'Planifiée';

    return (
      <article key={item.id} className="panel" style={{ marginBottom: 10 }}>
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
                <IconCheck size={15} />
              </button>
            )}
            <div>
              <strong style={{ display: 'block', fontSize: '0.92rem' }}>{item.title}</strong>
              <div className="meta-line" style={{ marginTop: 5 }}>
                <span className={`status-tag ${tagClass}`}>{tagLabel}</span>
                <span>{sourceKindLabel(item.source_kind)}</span>
                <span className="meta-sep">·</span>
                <span>{item.source_label}</span>
                <span className="meta-sep">·</span>
                <span className="mono">{formatDateTime(item.due_at)}</span>
              </div>
              {item.note && (
                <p className="muted" style={{ margin: '6px 0 0' }}>
                  {item.note}
                </p>
              )}
            </div>
          </div>
        </div>

        <div className="cluster" style={{ marginTop: 10 }}>
          {item.message_id && (
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => void openOriginMessage(item.message_id!)}
            >
              Voir le message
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
                style={{ width: 'auto', minWidth: 205, minHeight: 32 }}
              />
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={(e) =>
                  void confirmOrRescheduleTask(
                    item,
                    e.currentTarget.closest('.panel') as HTMLElement | null,
                  )
                }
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
  };

  return (
    <div ref={appShellRef} className="app-shell">
      {/* Inverted-L Slim Left Rail (220px) */}
      <aside className="rail" aria-label="Navigation principale">
        <div className="brand-mark">
          <div className="brand-logo">
            <IconShield size={16} />
          </div>
          <div>
            <h1 className="brand-title">SmartNotify AI</h1>
            <span className="brand-sub">command center</span>
          </div>
        </div>

        <span className="rail-section-label">Espace</span>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'home' ? 'page' : undefined}
          onClick={() => switchTab('home')}
        >
          {tab === 'home' && <span className="nav-active-bar" data-flip-id="rail-active-bar" aria-hidden="true" />}
          <IconHome size={16} />
          <span>Accueil</span>
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'inbox' ? 'page' : undefined}
          onClick={() => switchTab('inbox')}
        >
          {tab === 'inbox' && <span className="nav-active-bar" data-flip-id="rail-active-bar" aria-hidden="true" />}
          <IconInbox size={16} />
          <span>Boîte</span>
          {summary && summary.unread_messages > 0 && (
            <span className="nav-count">{summary.unread_messages}</span>
          )}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'drafts' ? 'page' : undefined}
          onClick={() => switchTab('drafts')}
        >
          {tab === 'drafts' && <span className="nav-active-bar" data-flip-id="rail-active-bar" aria-hidden="true" />}
          <IconDraft size={16} />
          <span>Brouillons</span>
          {summary && summary.pending_drafts > 0 && (
            <span className="nav-count">{summary.pending_drafts}</span>
          )}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'reminders' ? 'page' : undefined}
          onClick={() => switchTab('reminders')}
        >
          {tab === 'reminders' && <span className="nav-active-bar" data-flip-id="rail-active-bar" aria-hidden="true" />}
          <IconCalendar size={16} />
          <span>Tâches</span>
          {summary && summary.open_tasks > 0 && (
            <span className="nav-count">{summary.open_tasks}</span>
          )}
        </button>

        <span className="rail-section-label">Système</span>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'sources' ? 'page' : undefined}
          onClick={() => switchTab('sources')}
        >
          {tab === 'sources' && <span className="nav-active-bar" data-flip-id="rail-active-bar" aria-hidden="true" />}
          <IconLink size={16} />
          <span>Sources</span>
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'import' ? 'page' : undefined}
          onClick={() => switchTab('import')}
        >
          {tab === 'import' && <span className="nav-active-bar" data-flip-id="rail-active-bar" aria-hidden="true" />}
          <IconUpload size={16} />
          <span>Importer</span>
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={tab === 'settings' ? 'page' : undefined}
          onClick={() => switchTab('settings')}
        >
          {tab === 'settings' && <span className="nav-active-bar" data-flip-id="rail-active-bar" aria-hidden="true" />}
          <IconSettings size={16} />
          <span>Paramètres</span>
        </button>

        <div className="rail-footer">
          <span className="rail-vault-meta" title="Chiffrement local · Aucun envoi autonome">
            <IconShield size={13} />
            <span>E2E · Manuel</span>
          </span>
          <div className="rail-footer-actions">
            <button
              type="button"
              className="btn btn-icon btn-ghost"
              aria-label={theme === 'dark' ? 'Passer en mode clair' : 'Passer en mode sombre'}
              title={theme === 'dark' ? 'Mode clair' : 'Mode sombre'}
              onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            >
              {theme === 'dark' ? <IconSun size={15} /> : <IconMoon size={15} />}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={handleLogout}
              title="Se déconnecter"
            >
              Sortir
            </button>
          </div>
        </div>
      </aside>

      {/* Main Column */}
      <div className="main-column">
        {/* Integrated Flush Top Bar (52px, zero pills) */}
        <header className="topbar">
          <div className="topbar-breadcrumb">
            <span className="topbar-title">{TAB_LABELS[tab]}</span>
            {tab === 'inbox' && messages && (
              <span className="topbar-sub">{messages.total} éléments</span>
            )}
          </div>

          <button
            type="button"
            className="cmd-trigger"
            onClick={() => setCmdOpen(true)}
            aria-label="Ouvrir la recherche rapide"
          >
            <IconSearch size={14} />
            <span>Rechercher ou exécuter une action…</span>
            <span className="cmd-kbd">Ctrl K</span>
          </button>

          <div className="topbar-actions">
            {(tab === 'home' || tab === 'inbox') && (
              <span className="sync-inline" title="Actualisation automatique toutes les 15 secondes">
                <span className="status-dot status-dot-live" />
                <span>15s{lastRefreshedAt ? ` · ${lastRefreshedAt}` : ''}</span>
              </span>
            )}
            <button
              type="button"
              className="btn btn-icon btn-ghost mobile-only"
              aria-label={theme === 'dark' ? 'Activer le mode clair' : 'Activer le mode sombre'}
              title={theme === 'dark' ? 'Mode clair' : 'Mode sombre'}
              onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            >
              {theme === 'dark' ? <IconSun size={16} /> : <IconMoon size={16} />}
            </button>
          </div>
        </header>

        <main className={tab === 'inbox' ? 'workspace workspace-inbox' : 'workspace'}>
          {offline && (
            <div className="error-banner" role="status" style={tab === 'inbox' ? { margin: '10px 16px 0' } : undefined}>
              <span>Mode hors ligne : shell disponible, aucune donnée privée en cache.</span>
            </div>
          )}
          {errorMsg && (
            <div className="error-banner" role="alert" style={tab === 'inbox' ? { margin: '10px 16px 0' } : undefined}>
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

          <div ref={viewRef} key={tab} style={tab === 'inbox' ? { display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 } : undefined}>
            {/* ===============================================================
                SCREEN 1 — TABLEAU DE BORD (ACTIONABLE SPLIT COMMAND CENTER)
               =============================================================== */}
            {tab === 'home' && (
              <section aria-label="Tableau de bord">
                {/* 4-Cell Hairline Command Telemetry Strip (~70px height) */}
                <div className="telemetry-strip" data-animate="enter">
                  <button
                    type="button"
                    className="telemetry-cell"
                    onClick={() => jumpToInboxFilter({ priority: 'P1' })}
                  >
                    <div>
                      <span className="telemetry-label-row">
                        <span className="status-dot status-dot-p1" />
                        <span>P1 Urgents</span>
                      </span>
                      <span className="telemetry-sub">Décisions prioritaires</span>
                    </div>
                    <TelemetryValue value={summary?.counts.P1 ?? 0} animate={!kpiAnimatedOnce} />
                  </button>

                  <button
                    type="button"
                    className="telemetry-cell"
                    onClick={() => jumpToInboxFilter({ priority: 'review' })}
                  >
                    <div>
                      <span className="telemetry-label-row">
                        <span className="status-dot status-dot-review" />
                        <span>À vérifier</span>
                      </span>
                      <span className="telemetry-sub">Incertitude IA</span>
                    </div>
                    <TelemetryValue value={summary?.counts.review ?? 0} animate={!kpiAnimatedOnce} />
                  </button>

                  <button
                    type="button"
                    className="telemetry-cell"
                    onClick={() => jumpToInboxFilter({ read: 'unread' })}
                  >
                    <div>
                      <span className="telemetry-label-row">
                        <span className="status-dot status-dot-p2" />
                        <span>Non lus</span>
                      </span>
                      <span className="telemetry-sub">File active</span>
                    </div>
                    <TelemetryValue value={summary?.unread_messages ?? 0} animate={!kpiAnimatedOnce} />
                  </button>

                  <button
                    type="button"
                    className="telemetry-cell"
                    onClick={() => switchTab('reminders')}
                  >
                    <div>
                      <span className="telemetry-label-row">
                        <span className="status-dot status-dot-live" />
                        <span>Tâches ouvertes</span>
                      </span>
                      <span className="telemetry-sub">Rappels & échéances</span>
                    </div>
                    <TelemetryValue value={summary?.open_tasks ?? 0} animate={!kpiAnimatedOnce} />
                  </button>
                </div>

                {/* Main Split Workspace: 7fr Focus Queue / 5fr Deadlines & Channel Pulse */}
                <div className="command-split" data-animate="enter">
                  {/* LEFT (7fr): Priority Focus Queue */}
                  <section className="panel-flush" style={{ marginBottom: 0 }}>
                    <div className="panel-head">
                      <span className="panel-title">File prioritaire · Focus 5 minutes</span>
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        onClick={() => switchTab('inbox')}
                      >
                        Boîte complète →
                      </button>
                    </div>

                    {loadingTab && !summary ? (
                      <div style={{ padding: 18 }}>
                        <div className="shimmer-box" style={{ height: 96 }} />
                      </div>
                    ) : heroFocus ? (
                      <>
                        <div className="focus-expanded">
                          <div className="meta-line">
                            <PriorityBadge priority={heroFocus.priority} />
                            <span>
                              {sourceById.get(heroFocus.source_id)
                                ? sourceKindLabel(sourceById.get(heroFocus.source_id)!.kind)
                                : 'Source'}
                            </span>
                            {heroFocus.has_due && (
                              <>
                                <span className="meta-sep">·</span>
                                <span>Échéance détectée</span>
                              </>
                            )}
                            {!heroFocus.is_read && (
                              <>
                                <span className="meta-sep">·</span>
                                <span>Non lu</span>
                              </>
                            )}
                            <span className="meta-sep">·</span>
                            <span className="mono">{formatDateTime(heroFocus.received_at)}</span>
                          </div>

                          <h2 className="focus-subject">
                            {heroFocus.subject || '(Sans sujet)'}
                          </h2>
                          <p className="focus-excerpt">
                            {heroFocus.content
                              ? heroFocus.content.slice(0, 220)
                              : 'Contenu absent — placé en « À vérifier » sans extrapolation.'}
                          </p>

                          <div className="cluster">
                            <button
                              type="button"
                              className="btn btn-primary"
                              onClick={() => void generateDraftForMessage(heroFocus.id)}
                            >
                              <IconDraft size={15} />
                              <span>Ouvrir le brouillon</span>
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost"
                              onClick={() => void openOriginMessage(heroFocus.id)}
                            >
                              Voir le fil
                            </button>
                          </div>
                        </div>

                        {remainingFocus.length > 0 && (
                          <div>
                            {remainingFocus.map((m) => {
                              const src = sourceById.get(m.source_id);
                              return (
                                <button
                                  key={m.id}
                                  type="button"
                                  className="hairline-row"
                                  onClick={() => void openOriginMessage(m.id)}
                                >
                                  <span className="hairline-row-main">
                                    <span
                                      className={`status-dot ${
                                        m.priority === 'P1'
                                          ? 'status-dot-p1'
                                          : m.priority === 'P2'
                                            ? 'status-dot-p2'
                                            : m.priority === 'review'
                                              ? 'status-dot-review'
                                              : 'status-dot-p3'
                                      }`}
                                    />
                                    <strong
                                      className="truncate"
                                      style={{ fontWeight: m.is_read ? 500 : 600 }}
                                    >
                                      {m.subject || '(Sans sujet)'}
                                    </strong>
                                    {src && (
                                      <span className="text-xs desktop-only">
                                        · {sourceKindLabel(src.kind)}
                                      </span>
                                    )}
                                  </span>
                                  <span className="text-xs mono">
                                    {formatDateTime(m.received_at)}
                                  </span>
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </>
                    ) : (
                      <div className="empty-state">
                        <IconCheck size={20} />
                        <h3>Aucune priorité urgente</h3>
                        <p className="muted" style={{ margin: 0 }}>
                          Toutes les décisions critiques sont traitées.
                        </p>
                      </div>
                    )}
                  </section>

                  {/* RIGHT (5fr): Today's Deadlines & Channel Pulse */}
                  <div>
                    <section className="panel-flush">
                      <div className="panel-head">
                        <span className="panel-title">Échéances & dates à confirmer</span>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          onClick={() => switchTab('reminders')}
                        >
                          Tout voir
                        </button>
                      </div>
                      {dashboardTasks.length === 0 ? (
                        <div style={{ padding: '14px 16px' }} className="text-xs">
                          Aucune échéance ouverte pour le moment.
                        </div>
                      ) : (
                        dashboardTasks.map((t) => (
                          <button
                            key={t.id}
                            type="button"
                            className="hairline-row"
                            onClick={() => switchTab('reminders')}
                          >
                            <span className="hairline-row-main">
                              <span
                                className={`status-dot ${
                                  t.reminder_state === 'review'
                                    ? 'status-dot-review'
                                    : 'status-dot-p2'
                                }`}
                              />
                              <span className="truncate">{t.title}</span>
                            </span>
                            <span className="text-xs mono">
                              {t.due_at ? formatDateTime(t.due_at) : 'À confirmer'}
                            </span>
                          </button>
                        ))
                      )}
                    </section>

                    <section className="panel-flush" style={{ marginBottom: 0 }}>
                      <div className="panel-head">
                        <span className="panel-title">Santé des canaux</span>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          onClick={() => switchTab('sources')}
                        >
                          Gérer
                        </button>
                      </div>
                      <table className="source-table" aria-label="Santé des sources">
                        <tbody>
                          {sources.map((s) => (
                            <tr key={s.id}>
                              <td>
                                <span className="cluster" style={{ gap: 8 }}>
                                  <span
                                    className={`status-dot ${
                                      s.status === 'connected'
                                        ? 'status-dot-live'
                                        : s.status === 'paused'
                                          ? 'status-dot-off'
                                          : 'status-dot-warn'
                                    }`}
                                  />
                                  <span>{sourceKindLabel(s.kind)}</span>
                                </span>
                              </td>
                              <td className="text-xs">{s.status}</td>
                              <td>{s.message_count}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </section>
                  </div>
                </div>
              </section>
            )}

            {/* ===============================================================
                SCREEN 2 — BOÎTE DE RÉCEPTION INTELLIGENTE (TRUE 3-PANE)
               =============================================================== */}
            {tab === 'inbox' && (
              <>
                <div className="inbox-bar" data-animate="enter">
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
                          captureInboxFlip();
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
                    placeholder="Rechercher…"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    style={{ flex: '1 1 180px', maxWidth: 260, minHeight: 32 }}
                  />

                  <select
                    aria-label="Filtrer par source"
                    value={filterSource}
                    onChange={(e) => {
                      captureInboxFlip();
                      setFilterSource(e.target.value);
                      setInboxOffset(0);
                    }}
                    style={{ width: 'auto', minWidth: 140, minHeight: 32 }}
                  >
                    <option value="">Toutes sources</option>
                    {sources.map((s) => (
                      <option key={s.id} value={s.id}>
                        {sourceKindLabel(s.kind)}
                      </option>
                    ))}
                  </select>

                  <select
                    aria-label="Filtrer par lecture"
                    value={filterRead}
                    onChange={(e) => {
                      captureInboxFlip();
                      setFilterRead(e.target.value as '' | 'unread' | 'read');
                      setInboxOffset(0);
                    }}
                    style={{ width: 'auto', minWidth: 115, minHeight: 32 }}
                  >
                    <option value="">Tous</option>
                    <option value="unread">Non lus</option>
                    <option value="read">Lus</option>
                  </select>

                  <label className="filter-check">
                    <input
                      type="checkbox"
                      checked={filterHasDue}
                      onChange={(e) => {
                        captureInboxFlip();
                        setFilterHasDue(e.target.checked);
                        setInboxOffset(0);
                      }}
                    />
                    <span>Échéance</span>
                  </label>

                  <label className="filter-check">
                    <input
                      type="checkbox"
                      checked={filterUnhandledOnly}
                      onChange={(e) => {
                        captureInboxFlip();
                        setFilterUnhandledOnly(e.target.checked);
                        setInboxOffset(0);
                      }}
                    />
                    <span>À traiter</span>
                  </label>

                  <span className="text-xs desktop-only" style={{ marginLeft: 'auto' }}>
                    <span className="kbd-key">J</span> / <span className="kbd-key">K</span>
                  </span>
                </div>

                {/* Pane 2 (Queue 360px) + Pane 3 (Detail + Inline AI Draft) */}
                <div
                  className={`inbox-panes${mobileDetailOpen && selectedMsg ? ' mobile-detail-open' : ''}`}
                  data-animate="enter"
                >
                  <div ref={inboxQueueRef} className="inbox-queue">
                    {messages && messages.items.length === 0 && (
                      <div className="empty-state">
                        <IconCheck size={20} />
                        <h3>File vide</h3>
                        <p className="muted" style={{ margin: 0 }}>
                          Aucun message pour ces filtres.
                        </p>
                      </div>
                    )}

                    {messages?.items.map((m) => {
                      const src = sourceById.get(m.source_id);
                      const isSel = selectedMsg?.id === m.id;
                      const stateNote = m.is_handled
                        ? 'Traité'
                        : m.has_due
                          ? 'Échéance à confirmer'
                          : m.priority === 'P1'
                            ? 'Réponse attendue'
                            : !m.is_read
                              ? 'Non lu'
                              : '';

                      return (
                        <article
                          key={m.id}
                          data-flip-id={m.id}
                          className={`msg-row${m.is_handled ? ' is-handled' : ''}${isSel ? ' is-selected' : ''}`}
                          onClick={() => void openMessage(m.id)}
                        >
                          <div className="row" style={{ gap: 6 }}>
                            <div className="meta-line">
                              <PriorityBadge priority={m.priority} />
                              {src && <span>{sourceKindLabel(src.kind)}</span>}
                              {stateNote && (
                                <>
                                  <span className="meta-sep">·</span>
                                  <span>{stateNote}</span>
                                </>
                              )}
                            </div>
                            <span className="text-xs mono">{formatDateTime(m.received_at)}</span>
                          </div>

                          <h3
                            className="msg-row-subject"
                            style={{ fontWeight: m.is_read ? 500 : 600 }}
                          >
                            {m.subject || '(Sans sujet)'}
                          </h3>
                          <p className="msg-row-preview">
                            {m.content || 'Contenu indisponible — acheminé dans « À vérifier ».'}
                          </p>
                        </article>
                      );
                    })}

                    {messages && messages.total > 0 && (
                      <div className="row" style={{ padding: '10px 14px', marginTop: 'auto', borderTop: '1px solid var(--border)' }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={inboxOffset === 0}
                          onClick={() => setInboxOffset((o) => Math.max(0, o - 20))}
                        >
                          Précédent
                        </button>
                        <span className="text-xs mono">
                          {messages.offset + 1}–{Math.min(messages.offset + messages.limit, messages.total)}/{messages.total}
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

                  {/* Pane 3: Live Message Detail + Inline Editable AI Draft */}
                  <section
                    ref={detailPaneRef}
                    className="inbox-detail"
                    aria-label="Détail du message"
                  >
                    {selectedMsg ? (
                      <>
                        <div className="row" style={{ marginBottom: 12 }}>
                          <button
                            type="button"
                            className="btn btn-sm mobile-only"
                            onClick={() => setMobileDetailOpen(false)}
                          >
                            <IconChevronLeft size={15} /> Retour
                          </button>
                          <div className="meta-line">
                            <PriorityBadge priority={selectedMsg.priority} />
                            <span>{selectedMsg.is_read ? 'Lu' : 'Non lu'}</span>
                            <span className="meta-sep">·</span>
                            <span>{selectedMsg.is_handled ? 'Traité' : 'À traiter'}</span>
                            <span className="meta-sep">·</span>
                            <span className="mono">{formatDateTime(selectedMsg.received_at)}</span>
                          </div>
                          <div className="cluster">
                            <button
                              type="button"
                              className="btn btn-sm"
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
                              className="btn btn-sm"
                              onClick={() =>
                                void updateMessageState(selectedMsg.id, {
                                  is_handled: !selectedMsg.is_handled,
                                })
                              }
                            >
                              {selectedMsg.is_handled ? 'Rouvrir' : 'Marquer traité'}
                            </button>
                          </div>
                        </div>

                        <h2 style={{ fontSize: '1.15rem', marginBottom: 6 }}>
                          {selectedMsg.subject || '(Sans sujet)'}
                        </h2>
                        {selectedMsg.sender && (
                          <div className="text-xs mono" style={{ marginBottom: 12 }}>
                            De : {selectedMsg.sender}
                          </div>
                        )}

                        <div className="rationale-bar">
                          <span className="eyebrow" style={{ marginBottom: 4 }}>
                            <IconSparkle size={12} /> Transparence IA
                          </span>
                          <div className="muted">
                            {selectedMsg.classifications[0]
                              ? selectedMsg.classifications[0].reason ||
                                `Classé ${selectedMsg.priority} · confiance ${Math.round(selectedMsg.classifications[0].confidence * 100)} %.`
                              : selectedMsg.content_state === 'missing'
                                ? 'Contenu absent — placé en « À vérifier » sans rien inventer.'
                                : 'En attente d’analyse ou classé manuellement.'}
                          </div>
                        </div>

                        <p style={{ whiteSpace: 'pre-wrap', lineHeight: 1.65, margin: '12px 0' }}>
                          {selectedMsg.content ||
                            'Contenu indisponible (SmartNotify AI n’invente jamais un message absent).'}
                        </p>

                        {selectedMsg.extractions.length > 0 && (
                          <div className="panel" style={{ marginTop: 14 }}>
                            <span className="eyebrow">Pièces jointes & extractions</span>
                            {selectedMsg.extractions.map((ex) => (
                              <p key={ex.id} className="muted" style={{ margin: '6px 0 0' }}>
                                <strong className="mono">[{ex.modality.toUpperCase()} · {ex.state}]</strong>{' '}
                                {ex.text || ex.error_code || 'Aucun texte extrait'}
                              </p>
                            ))}
                          </div>
                        )}

                        {/* Inline Editable AI Draft Panel (Absolute Human Control) */}
                        <div className="inline-draft-box">
                          <div className="row" style={{ marginBottom: 10 }}>
                            <span className="eyebrow" style={{ color: 'var(--accent)' }}>
                              <IconShield size={13} /> Brouillon IA modifiable · Aucun envoi automatique
                            </span>
                            <button
                              type="button"
                              className="btn btn-sm btn-primary"
                              disabled={draftBusy}
                              onClick={() => void generateDraftForMessage(selectedMsg.id, true)}
                            >
                              <IconDraft size={14} />
                              <span>{draftBusy ? 'Génération…' : inlineDraft ? 'Régénérer' : 'Préparer un brouillon'}</span>
                            </button>
                          </div>

                          {inlineDraft && (
                            <>
                              <textarea
                                aria-label="Brouillon IA en ligne"
                                rows={5}
                                value={inlineDraftText}
                                onChange={(e) => setInlineDraftText(e.target.value)}
                              />
                              <div className="cluster" style={{ marginTop: 10 }}>
                                <button
                                  ref={inlineCopyBtnRef}
                                  type="button"
                                  className="btn btn-primary btn-sm"
                                  onClick={() => void copyInlineDraft()}
                                >
                                  {inlineCopied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                                  <span>{inlineCopied ? 'Copié ✓' : 'Copier le brouillon'}</span>
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  onClick={() => void saveInlineDraft()}
                                >
                                  Enregistrer
                                </button>
                              </div>
                            </>
                          )}
                        </div>

                        <div className="cluster" style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                          <span className="text-xs mono">Corriger priorité :</span>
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
                      <div className="empty-state" style={{ marginTop: 48 }}>
                        <IconInbox size={22} />
                        <h3>Sélectionnez un message</h3>
                        <p className="muted" style={{ margin: 0 }}>
                          Utilisez <span className="kbd-key">J</span> / <span className="kbd-key">K</span> ou cliquez sur une ligne pour trier et préparer un brouillon.
                        </p>
                      </div>
                    )}
                  </section>
                </div>
              </>
            )}

            {/* ===============================================================
                SCREEN 3 — BROUILLONS IA
               =============================================================== */}
            {tab === 'drafts' && (
              <section aria-label="Brouillons IA">
                <div className="copilot-strip" data-animate="enter">
                  <span className="cluster">
                    <IconShield size={15} />
                    <span>Brouillon IA modifiable · Aucun envoi automatique</span>
                  </span>
                  <span className="text-xs mono" style={{ color: 'inherit' }}>
                    Relecture & copie manuelles obligatoires
                  </span>
                </div>

                {drafts.length === 0 && !selectedDraft ? (
                  <div className="panel empty-state" data-animate="enter">
                    <IconDraft size={22} />
                    <h3>Aucun brouillon préparé</h3>
                    <p className="muted">
                      Sélectionnez un message dans la Boîte de réception pour générer une proposition.
                    </p>
                    <button type="button" className="btn btn-primary" onClick={() => switchTab('inbox')}>
                      Ouvrir la Boîte
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="cluster" data-animate="enter" style={{ marginBottom: 14 }}>
                      {drafts.map((d) => (
                        <button
                          key={d.id}
                          type="button"
                          className={`btn btn-sm${selectedDraft?.id === d.id ? ' btn-primary' : ''}`}
                          onClick={() => void openDraft(d.id)}
                        >
                          <span>{d.subject || `Brouillon ${d.id.slice(0, 6)}`}</span>
                          <span className="mono" style={{ opacity: 0.75 }}>v{d.version}</span>
                        </button>
                      ))}
                    </div>

                    {selectedDraft && (
                      <div className="draft-split" data-animate="enter">
                        <article className="panel" style={{ marginBottom: 0 }}>
                          <div className="row" style={{ marginBottom: 10 }}>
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
                                <h3 style={{ marginBottom: 6 }}>
                                  {draftOriginMsg.subject || '(Sans sujet)'}
                                </h3>
                                {draftOriginMsg.sender && (
                                  <div className="text-xs mono" style={{ marginBottom: 10 }}>
                                    De : {draftOriginMsg.sender}
                                  </div>
                                )}
                                <p style={{ whiteSpace: 'pre-wrap' }}>
                                  {draftOriginMsg.content || 'Contenu indisponible.'}
                                </p>
                              </>
                            ) : (
                              <p className="muted">
                                Contexte disponible depuis la Boîte de réception.
                              </p>
                            )}
                          </div>
                        </article>

                        <article ref={draftCanvasRef} className="panel" style={{ marginBottom: 0 }}>
                          <div className="row" style={{ marginBottom: 12 }}>
                            <div className="meta-line">
                              <span className="status-tag status-tag-accent">Non envoyé</span>
                              <span className="mono">v{selectedDraft.version}</span>
                              <span className="meta-sep">·</span>
                              <span>{draftDirty ? 'Non enregistré' : 'Enregistré'}</span>
                            </div>
                            {activeDraftMeta && (
                              <span className="text-xs mono">
                                {activeDraftMeta.delivery_mode === 'copy_only'
                                  ? 'Copie manuelle'
                                  : 'Gmail (validation requise)'}
                              </span>
                            )}
                          </div>

                          <div className="row" style={{ marginBottom: 12 }}>
                            <span className="text-xs mono">Ton :</span>
                            <div className="segmented" role="group" aria-label="Sélecteur de ton">
                              {TONES.map((t) => (
                                <button
                                  key={t.id}
                                  type="button"
                                  className="seg-btn has-flip-pill"
                                  aria-pressed={draftTone === t.id}
                                  onClick={(e) => switchTone(t.id, e.currentTarget)}
                                >
                                  {draftTone === t.id && (
                                    <span
                                      className="seg-active-pill"
                                      data-flip-id="tone-active-pill"
                                      aria-hidden="true"
                                    />
                                  )}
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
                              {copiedJustNow ? <IconCheck size={15} /> : <IconCopy size={15} />}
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
                              className="btn btn-ghost"
                              disabled={draftBusy}
                              onClick={() => void regenerateSelectedDraft(draftTone)}
                            >
                              <IconSparkle size={14} />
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
                      className="seg-btn has-flip-pill"
                      aria-pressed={taskViewMode === 'list'}
                      onClick={() => switchTaskView('list')}
                    >
                      {taskViewMode === 'list' && (
                        <span
                          className="seg-active-pill"
                          data-flip-id="taskview-active-pill"
                          aria-hidden="true"
                        />
                      )}
                      Liste
                    </button>
                    <button
                      type="button"
                      className="seg-btn has-flip-pill"
                      aria-pressed={taskViewMode === 'calendar'}
                      onClick={() => switchTaskView('calendar')}
                    >
                      {taskViewMode === 'calendar' && (
                        <span
                          className="seg-active-pill"
                          data-flip-id="taskview-active-pill"
                          aria-hidden="true"
                        />
                      )}
                      Calendrier
                    </button>
                  </div>

                  <div className="cluster">
                    <select
                      aria-label="Filtrer tâches par source"
                      value={taskFilterSource}
                      onChange={(e) => setTaskFilterSource(e.target.value)}
                      style={{ width: 'auto', minWidth: 145 }}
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
                      style={{ width: 'auto', minWidth: 130 }}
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

                {taskGroups.ambiguous.length > 0 && (
                  <section
                    className="ambiguous-panel"
                    data-animate="enter"
                    aria-label="Dates ambiguës à confirmer"
                  >
                    <div className="cluster" style={{ marginBottom: 8 }}>
                      <IconClock size={16} />
                      <h3 className="panel-title">Dates ambiguës à confirmer</h3>
                      <span className="status-tag status-tag-review">
                        {taskGroups.ambiguous.length}
                      </span>
                    </div>
                    <p className="muted" style={{ marginTop: 0, marginBottom: 12 }}>
                      Ces échéances détectées manquent de précision (ex. « vendredi »). Confirmez la date exacte avant qu’un rappel ne soit planifié.
                    </p>
                    {taskGroups.ambiguous.map(renderTaskRow)}
                  </section>
                )}

                <form className="panel" data-animate="enter" onSubmit={createTask}>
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
                      style={{ width: 'auto', minWidth: 205 }}
                    />
                    <button className="btn btn-primary">Ajouter</button>
                  </div>
                </form>

                <div ref={taskViewRef}>
                  {unifiedTasks.length === 0 && (
                    <div className="panel empty-state">
                      <IconCheck size={20} />
                      <h3>Aucune tâche en attente</h3>
                      <p className="muted" style={{ margin: 0 }}>
                        Les réunions et échéances confirmées apparaîtront ici.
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
                          <h4>{formatDayHeading(dayKey)}</h4>
                          {items.map((item) => (
                            <div key={item.id} className="calendar-item">
                              <strong style={{ display: 'block', fontSize: '0.84rem' }}>{item.title}</strong>
                              <div className="text-xs mono" style={{ marginTop: 4 }}>
                                {formatDateTime(item.due_at)} · {sourceKindLabel(item.source_kind)}
                              </div>
                              {item.message_id && (
                                <button
                                  type="button"
                                  className="btn btn-sm btn-ghost"
                                  style={{ marginTop: 6, paddingLeft: 0 }}
                                  onClick={() => void openOriginMessage(item.message_id!)}
                                >
                                  Message d’origine →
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
                {sources.map((s) => (
                  <article key={s.id} className="panel" data-animate="enter">
                    <div className="row">
                      <div className="cluster">
                        <span
                          className={`status-dot ${
                            s.status === 'connected'
                              ? 'status-dot-live'
                              : s.status === 'paused'
                                ? 'status-dot-off'
                                : 'status-dot-warn'
                          }`}
                        />
                        <strong>{s.label}</strong>
                        <span className="text-xs mono">· {sourceKindLabel(s.kind)}</span>
                      </div>
                      <span className="text-xs mono">
                        {s.status} · {s.message_count} messages
                      </span>
                    </div>
                    <p className="muted" style={{ margin: '8px 0 12px' }}>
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
                        className="btn btn-sm btn-danger"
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
                IMPORTER
               =============================================================== */}
            {tab === 'import' && (
              <section aria-label="Import volontaire">
                <form className="panel" data-animate="enter" onSubmit={submitShare}>
                  <label htmlFor="imp-subj" className="text-xs mono" style={{ display: 'block', marginBottom: 5 }}>
                    Sujet (optionnel)
                  </label>
                  <input
                    id="imp-subj"
                    value={shareSubject}
                    onChange={(e) => setShareSubject(e.target.value)}
                  />
                  <label htmlFor="imp-text" className="text-xs mono" style={{ display: 'block', margin: '12px 0 5px' }}>
                    Texte ou extrait copié
                  </label>
                  <textarea
                    id="imp-text"
                    rows={4}
                    value={shareText}
                    onChange={(e) => setShareText(e.target.value)}
                  />
                  <label htmlFor="imp-file" className="text-xs mono" style={{ display: 'block', margin: '12px 0 5px' }}>
                    Fichier (PDF, PNG/JPEG/WEBP, audio, .txt ≤ 10 Mio)
                  </label>
                  <input
                    id="imp-file"
                    type="file"
                    onChange={(e) => setShareFile(e.target.files?.[0] ?? null)}
                  />
                  <button className="btn btn-primary" style={{ marginTop: 14 }}>
                    <IconUpload size={15} /> Importer dans SmartNotify
                  </button>
                </form>
              </section>
            )}

            {/* ===============================================================
                PARAMÈTRES, VIP, MFA & RGPD
               =============================================================== */}
            {tab === 'settings' && (
              <section aria-label="Paramètres et sécurité">
                {prefs && (
                  <div className="panel" data-animate="enter">
                    <h3 className="panel-title" style={{ marginBottom: 10 }}>Apprentissage personnalisé</h3>
                    <label className="filter-check" style={{ width: '100%' }}>
                      <input
                        type="checkbox"
                        checked={prefs.training_opt_in}
                        onChange={(e) => {
                          const next = { ...prefs, training_opt_in: e.target.checked };
                          setPrefs(next);
                          void runSafe(async () => {
                            await api.request('/preferences', { method: 'PATCH', body: next });
                            showToast('Préférence enregistrée');
                            await loadTab('settings', true);
                          });
                        }}
                      />
                      <span>Autoriser l’entraînement personnalisé opt-in sur mes corrections consenties</span>
                    </label>
                    {insights && (
                      <div style={{ marginTop: 10 }}>
                        <p className="muted mono" style={{ margin: '0 0 8px' }}>
                          {insights.active_version} · {insights.training_status} ({insights.eligible_feedback_count}/{insights.min_required_feedback})
                        </p>
                        <div className="cluster">
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() =>
                              void runSafe(async () => {
                                await api.request('/classification/train', { method: 'POST' });
                                showToast('Évaluation terminée');
                                await loadTab('settings', true);
                              })
                            }
                          >
                            Entraîner candidat
                          </button>
                          {insights.can_rollback && (
                            <button
                              type="button"
                              className="btn btn-sm btn-danger"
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

                <div className="panel" data-animate="enter">
                  <h3 className="panel-title" style={{ marginBottom: 10 }}>Contacts VIP</h3>
                  {vips.map((v) => (
                    <div key={v.id} className="row" style={{ padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
                      <span>
                        <strong>{v.name}</strong> {v.address ? <span className="text-xs mono">· {v.address}</span> : ''}
                      </span>
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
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

                <div className="panel" data-animate="enter">
                  <h3 className="panel-title" style={{ marginBottom: 10 }}>Confort & Accessibilité</h3>
                  <label className="filter-check">
                    <input
                      type="checkbox"
                      checked={reducedMotion}
                      onChange={(e) => {
                        setReducedMotion(e.target.checked);
                        showToast(
                          e.target.checked
                            ? 'Animations réduites activées'
                            : 'Animations réactivées',
                        );
                      }}
                    />
                    <span>Réduire les animations (transitions douces sans déplacement)</span>
                  </label>
                </div>

                <div className="panel" data-animate="enter">
                  <h3 className="panel-title" style={{ marginBottom: 10 }}>Double authentification (MFA TOTP)</h3>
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
                          showToast('Secret TOTP généré');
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
                      className="btn btn-sm btn-ghost"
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
                    <p className="muted mono" style={{ marginTop: 10 }}>
                      Clé : {mfaSecret} · Secours : {mfaRecovery.join(', ')}
                    </p>
                  )}
                </div>

                <div className="panel" data-animate="enter">
                  <h3 className="panel-title" style={{ marginBottom: 10 }}>Confidentialité, Rétention & Purge</h3>
                  {retention && (
                    <p className="muted mono" style={{ marginTop: 0 }}>
                      brut {retention.raw_days}j · normalisé {retention.normalized_days}j · pièces jointes {retention.attachment_days}j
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
                      className="btn btn-sm btn-danger"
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

      {/* iPhone 5-Tab Bottom Bar (Safe Area & >= 44px touch targets) */}
      <nav className="bottom-nav" aria-label="Navigation mobile">
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'home' ? 'page' : undefined}
          onClick={() => switchTab('home')}
        >
          {tab === 'home' && <span className="bottom-nav-bar" data-flip-id="mobile-active-bar" aria-hidden="true" />}
          <IconHome size={18} />
          <span>Accueil</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'inbox' ? 'page' : undefined}
          onClick={() => switchTab('inbox')}
        >
          {tab === 'inbox' && <span className="bottom-nav-bar" data-flip-id="mobile-active-bar" aria-hidden="true" />}
          <IconInbox size={18} />
          <span>Boîte</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'drafts' ? 'page' : undefined}
          onClick={() => switchTab('drafts')}
        >
          {tab === 'drafts' && <span className="bottom-nav-bar" data-flip-id="mobile-active-bar" aria-hidden="true" />}
          <IconDraft size={18} />
          <span>Brouillons</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={tab === 'reminders' ? 'page' : undefined}
          onClick={() => switchTab('reminders')}
        >
          {tab === 'reminders' && <span className="bottom-nav-bar" data-flip-id="mobile-active-bar" aria-hidden="true" />}
          <IconCalendar size={18} />
          <span>Tâches</span>
        </button>
        <button
          type="button"
          className="bottom-nav-btn"
          aria-current={
            tab === 'sources' || tab === 'import' || tab === 'settings' ? 'page' : undefined
          }
          onClick={() => switchTab(tab === 'settings' ? 'sources' : 'settings')}
        >
          {(tab === 'sources' || tab === 'import' || tab === 'settings') && (
            <span className="bottom-nav-bar" data-flip-id="mobile-active-bar" aria-hidden="true" />
          )}
          <IconSettings size={18} />
          <span>Système</span>
        </button>
      </nav>

      {/* Floating Overlays */}
      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        actions={commandActions}
        onQuickSearch={(q) => {
          setSearchQuery(q);
          switchTab('inbox');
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
