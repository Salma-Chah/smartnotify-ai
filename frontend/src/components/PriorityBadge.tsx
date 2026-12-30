import type { Priority, SourceKind } from '../api/client';
import { IconAlert, IconCheck, IconClock, IconSparkle } from './Icons';

export function priorityLabel(priority: Priority): string {
  if (priority === 'P1') return 'P1 · Urgent';
  if (priority === 'P2') return 'P2 · À suivre';
  if (priority === 'P3') return 'P3 · Informatif';
  return 'À vérifier';
}

export function sourceKindLabel(kind: SourceKind): string {
  switch (kind) {
    case 'gmail':
      return 'Gmail';
    case 'telegram':
      return 'Telegram';
    case 'whatsapp_business':
      return 'WhatsApp';
    case 'linkedin_notification':
      return 'LinkedIn';
    case 'manual':
      return 'iPhone / Import';
  }
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <span className={`badge badge-${priority}`}>
      {priority === 'P1' && <IconAlert size={13} />}
      {priority === 'P2' && <IconClock size={13} />}
      {priority === 'P3' && <IconCheck size={13} />}
      {priority === 'review' && <IconSparkle size={13} />}
      <span>{priorityLabel(priority)}</span>
    </span>
  );
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return 'À confirmer';
  try {
    return new Intl.DateTimeFormat('fr-FR', {
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

export function calendarDayKey(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export function formatDayHeading(dayKey: string): string {
  const [y, m, d] = dayKey.split('-').map(Number);
  if (!y || !m || !d) return dayKey;
  return new Intl.DateTimeFormat('fr-FR', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  }).format(new Date(y, m - 1, d));
}
