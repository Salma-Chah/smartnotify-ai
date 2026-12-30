import { useEffect, useRef, useState } from 'react';
import { animateOverlayReveal } from '../lib/motion';
import { IconCheck, IconSearch, IconShield } from './Icons';

export interface CommandAction {
  id: string;
  label: string;
  hint: string;
  run: () => void;
}

export function CommandPalette({
  open,
  onClose,
  actions,
  onQuickSearch,
}: {
  open: boolean;
  onClose: () => void;
  actions: CommandAction[];
  onQuickSearch: (query: string) => void;
}) {
  const cardRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (!open) return;
    setQuery('');
    const cleanup = animateOverlayReveal(cardRef.current);
    const timer = setTimeout(() => inputRef.current?.focus(), 20);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('keydown', onKey);
      cleanup();
    };
  }, [open, onClose]);

  if (!open) return null;

  const trimmed = query.trim().toLowerCase();
  const filtered = trimmed
    ? actions.filter(
        (a) =>
          a.label.toLowerCase().includes(trimmed) ||
          a.hint.toLowerCase().includes(trimmed),
      )
    : actions;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Recherche rapide et commandes"
      onClick={onClose}
    >
      <div
        ref={cardRef}
        className="modal-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="cluster" style={{ marginBottom: 12 }}>
          <IconSearch size={18} />
          <input
            ref={inputRef}
            aria-label="Rechercher un message ou une vue"
            placeholder="Rechercher un message, filtrer P1, ouvrir Brouillons…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && query.trim()) {
                onQuickSearch(query.trim());
                onClose();
              }
            }}
            style={{ flex: 1 }}
          />
        </div>
        {query.trim() && (
          <button
            type="button"
            className="queue-row"
            onClick={() => {
              onQuickSearch(query.trim());
              onClose();
            }}
          >
            <span>
              Rechercher <strong>« {query.trim()} »</strong> dans la boîte de réception
            </span>
            <span className="text-xs">Entrée</span>
          </button>
        )}
        <div style={{ maxHeight: 280, overflowY: 'auto' }}>
          {filtered.map((item) => (
            <button
              key={item.id}
              type="button"
              className="queue-row"
              onClick={() => {
                item.run();
                onClose();
              }}
            >
              <span>{item.label}</span>
              <span className="text-xs">{item.hint}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

export function ConfirmSourceModal({
  title,
  description,
  confirmLabel,
  onConfirm,
  onCancel,
}: {
  title: string;
  description: string;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const cardRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const cleanup = animateOverlayReveal(cardRef.current);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCancel();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      cleanup();
    };
  }, [onCancel]);

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onCancel}
    >
      <div
        ref={cardRef}
        className="modal-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="cluster" style={{ marginBottom: 8 }}>
          <IconShield size={20} />
          <h3 style={{ margin: 0 }}>{title}</h3>
        </div>
        <p className="muted" style={{ marginTop: 4 }}>{description}</p>
        <div className="cluster" style={{ justifyContent: 'flex-end', marginTop: 18 }}>
          <button type="button" className="btn" onClick={onCancel}>
            Annuler
          </button>
          <button type="button" className="btn btn-primary" onClick={onConfirm}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export function FloatingToast({ message }: { message: string }) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!message) return;
    return animateOverlayReveal(ref.current);
  }, [message]);

  if (!message) return null;

  return (
    <div ref={ref} className="toast-floating" role="status" aria-live="polite">
      <IconCheck size={16} />
      <span>{message}</span>
    </div>
  );
}
