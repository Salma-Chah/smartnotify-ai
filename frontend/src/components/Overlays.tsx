import { useEffect, useRef, useState } from 'react';
import {
  runOverlayEnter,
  runOverlayExit,
  useGSAP,
} from '../lib/motion';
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
  const [rendered, setRendered] = useState(open);
  const [query, setQuery] = useState('');
  const backdropRef = useRef<HTMLDivElement | null>(null);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (open) {
      previousFocusRef.current =
        typeof document !== 'undefined' && document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      setQuery('');
      setRendered(true);
    }
  }, [open]);

  const { contextSafe } = useGSAP(
    () => {
      if (!rendered) return;
      if (open) {
        runOverlayEnter(cardRef.current, backdropRef.current);
      } else {
        runOverlayExit(cardRef.current, backdropRef.current, () => {
          setRendered(false);
          previousFocusRef.current?.focus();
          previousFocusRef.current = null;
        });
      }
    },
    { scope: backdropRef, dependencies: [open, rendered] },
  );

  const requestClose = contextSafe(() => {
    onClose();
  });

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => inputRef.current?.focus(), 25);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') requestClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('keydown', onKey);
    };
  }, [open, requestClose]);

  if (!rendered) return null;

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
      ref={backdropRef}
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Recherche rapide et commandes"
      onClick={requestClose}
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
                requestClose();
              }
            }}
            style={{ flex: 1 }}
          />
        </div>
        {query.trim() && (
          <button
            type="button"
            className="hairline-row"
            onClick={() => {
              onQuickSearch(query.trim());
              requestClose();
            }}
          >
            <span>
              Rechercher <strong>« {query.trim()} »</strong> dans la boîte de réception
            </span>
            <span className="kbd-key">Entrée</span>
          </button>
        )}
        <div style={{ maxHeight: 280, overflowY: 'auto' }}>
          {filtered.map((item) => (
            <button
              key={item.id}
              type="button"
              className="hairline-row"
              onClick={() => {
                item.run();
                requestClose();
              }}
            >
              <span>{item.label}</span>
              <span className="text-xs mono">{item.hint}</span>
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
  const backdropRef = useRef<HTMLDivElement | null>(null);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const closingRef = useRef(false);

  const { contextSafe } = useGSAP(
    () => {
      runOverlayEnter(cardRef.current, backdropRef.current);
    },
    { scope: backdropRef },
  );

  const exitThen = contextSafe((cb: () => void) => {
    if (closingRef.current) return;
    closingRef.current = true;
    runOverlayExit(cardRef.current, backdropRef.current, cb);
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') exitThen(onCancel);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [exitThen, onCancel]);

  return (
    <div
      ref={backdropRef}
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={() => exitThen(onCancel)}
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
          <button type="button" className="btn" onClick={() => exitThen(onCancel)}>
            Annuler
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => exitThen(onConfirm)}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export function FloatingToast({ message }: { message: string }) {
  const [renderedMsg, setRenderedMsg] = useState(message);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (message) setRenderedMsg(message);
  }, [message]);

  useGSAP(
    () => {
      if (!renderedMsg) return;
      if (message) {
        runOverlayEnter(ref.current);
      } else {
        runOverlayExit(ref.current, null, () => setRenderedMsg(''));
      }
    },
    { scope: ref, dependencies: [message, renderedMsg] },
  );

  if (!renderedMsg) return null;

  return (
    <div ref={ref} className="toast-floating" role="status" aria-live="polite">
      <IconCheck size={16} />
      <span>{renderedMsg}</span>
    </div>
  );
}
