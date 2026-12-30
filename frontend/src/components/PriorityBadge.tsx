import type { Priority, SourceKind } from '../api/client';

export function priorityLabel(priority: Priority): string {
  if (priority === 'P1') return 'P1';
  if (priority === 'P2') return 'P2';
  if (priority === 'P3') return 'P3';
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
  const dotClass =
    priority === 'P1'
      ? 'status-dot-p1'
      : priority === 'P2'
        ? 'status-dot-p2'
        : priority === 'P3'
          ? 'status-dot-p3'
          : 'status-dot-review';

  return (
    <span className={`status-tag status-tag-${priority}`}>
      <span className={`status-dot ${dotClass}`} aria-hidden="true" />
      <span>{priorityLabel(priority)}</span>
    </span>
  );
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return 'À confirmer';
  try {
    return new Intl.DateTimeFormat('fr-FR', {
      dateStyle: 'short',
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
