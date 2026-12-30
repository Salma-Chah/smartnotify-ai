/**
 * Centralized GSAP + @gsap/react (React 19) Motion Architecture for SmartNotify AI.
 * - Registers useGSAP and Flip once.
 * - GPU-composited properties only (transform, opacity).
 * - Mandatory prefers-reduced-motion + user preference toggle via gsap.matchMedia() + matchMediaRefresh().
 * - Strict React 19 Strict Mode cleanup via useGSAP({ scope }) / gsap.context().
 * - Zero elastic bounce, zero idle loops, zero layout thrash.
 */

import { useGSAP } from '@gsap/react';
import gsap from 'gsap';
import { Flip } from 'gsap/Flip';
import type { RefObject } from 'react';

gsap.registerPlugin(useGSAP, Flip);

export const DURATION = {
  fast: 0.18,
  switch: 0.22,
  overlay: 0.24,
  flip: 0.26,
  entrance: 0.28,
  kpi: 0.42,
  reduced: 0.12,
} as const;

export const EASE = {
  primary: 'power3.out',
  switch: 'power2.out',
  exit: 'power2.in',
} as const;

export const STAGGER = {
  calm: 0.04,
  tight: 0.03,
} as const;

export const MOTION_QUERIES = {
  isDesktop: '(min-width: 1024px)',
  isMobile: '(max-width: 1023px)',
  reduceMotion: '(prefers-reduced-motion: reduce)',
} as const;

export const REDUCED_MOTION_STORAGE_KEY = 'smartnotify_reduced_motion';

export function getReducedMotionPreference(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    return window.localStorage.getItem(REDUCED_MOTION_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

export function setReducedMotionPreference(enabled: boolean): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(REDUCED_MOTION_STORAGE_KEY, enabled ? 'true' : 'false');
  } catch {
    // Ignore storage restrictions.
  }
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute(
      'data-reduced-motion',
      enabled ? 'true' : 'false',
    );
  }
  gsap.matchMediaRefresh();
}

export function prefersReducedMotion(): boolean {
  if (getReducedMotionPreference()) return true;
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return true;
  }
  return window.matchMedia(MOTION_QUERIES.reduceMotion).matches;
}

/**
 * Calm choreographed entrance for a view's `[data-animate="enter"]` elements.
 * Uses useGSAP + gsap.matchMedia() conditions syntax so React 19 Strict Mode
 * cleans up cleanly and reduced-motion replaces translations with opacity crossfades.
 */
export function useViewEntrance(
  scopeRef: RefObject<HTMLElement | null>,
  deps: readonly unknown[],
  enabled = true,
): void {
  useGSAP(
    () => {
      if (!enabled || !scopeRef.current || typeof window === 'undefined') return;
      const scope = scopeRef.current;
      const mm = gsap.matchMedia();

      mm.add(MOTION_QUERIES, (context) => {
        const { reduceMotion, isMobile } = context.conditions ?? {};
        const items = scope.querySelectorAll('[data-animate="enter"]');
        if (!items.length) return;

        if (reduceMotion || getReducedMotionPreference()) {
          gsap.fromTo(
            items,
            { opacity: 0 },
            { opacity: 1, duration: DURATION.reduced, ease: EASE.switch },
          );
          return;
        }

        gsap.fromTo(
          items,
          { opacity: 0, y: isMobile ? 6 : 8 },
          {
            opacity: 1,
            y: 0,
            duration: DURATION.entrance,
            stagger: STAGGER.calm,
            ease: EASE.primary,
            clearProps: 'transform',
          },
        );
      });

      return () => mm.revert();
    },
    { scope: scopeRef, dependencies: [enabled, ...deps] },
  );
}

/**
 * Subtle directional crossfade for detail panes, Liste <-> Calendrier, and Draft tone changes.
 */
export function usePanelCrossfade(
  panelRef: RefObject<HTMLElement | null>,
  deps: readonly unknown[],
  enabled = true,
): void {
  useGSAP(
    () => {
      if (!enabled || !panelRef.current || typeof window === 'undefined') return;
      const target = panelRef.current;
      const mm = gsap.matchMedia();

      mm.add(MOTION_QUERIES, (context) => {
        const { reduceMotion } = context.conditions ?? {};
        if (reduceMotion || getReducedMotionPreference()) {
          gsap.fromTo(
            target,
            { opacity: 0 },
            { opacity: 1, duration: DURATION.reduced, ease: EASE.switch },
          );
          return;
        }

        gsap.fromTo(
          target,
          { opacity: 0, y: 6 },
          {
            opacity: 1,
            y: 0,
            duration: DURATION.switch,
            ease: EASE.switch,
            clearProps: 'transform',
          },
        );
      });

      return () => mm.revert();
    },
    { scope: panelRef, dependencies: [enabled, ...deps] },
  );
}

/**
 * Captures Flip state for a set of elements (e.g. Inbox rows or Nav indicator).
 */
export function captureFlipState(
  targets: gsap.DOMTarget | null,
): Flip.FlipState | null {
  if (!targets || typeof window === 'undefined' || prefersReducedMotion()) {
    return null;
  }
  return Flip.getState(targets);
}

/**
 * Plays a GPU-composited Flip transition for filtered/reordered Inbox rows.
 */
export function playInboxListFlip(state: Flip.FlipState | null): void {
  if (!state || typeof window === 'undefined' || prefersReducedMotion()) return;
  Flip.from(state, {
    duration: DURATION.flip,
    ease: EASE.switch,
    absolute: true,
    simple: true,
    stagger: 0.02,
    prune: true,
    onEnter: (elements) =>
      gsap.fromTo(
        elements,
        { opacity: 0, scale: 0.985 },
        {
          opacity: 1,
          scale: 1,
          duration: DURATION.switch,
          ease: EASE.switch,
          clearProps: 'transform',
        },
      ),
    onLeave: (elements) =>
      gsap.to(elements, {
        opacity: 0,
        scale: 0.985,
        duration: DURATION.fast,
        ease: EASE.exit,
      }),
  });
}

/**
 * Glides a shared active tab indicator cleanly between buttons using GSAP Flip.
 */
export function playNavIndicatorFlip(state: Flip.FlipState | null): void {
  if (!state || typeof window === 'undefined' || prefersReducedMotion()) return;
  Flip.from(state, {
    duration: DURATION.flip,
    ease: EASE.switch,
    absolute: true,
    simple: true,
  });
}

/**
 * Floating overlay entrance (Command Palette, Modals, Toasts).
 */
export function runOverlayEnter(
  cardEl: HTMLElement | null,
  backdropEl?: HTMLElement | null,
): void {
  if (!cardEl || typeof window === 'undefined') return;
  if (prefersReducedMotion()) {
    if (backdropEl) {
      gsap.fromTo(backdropEl, { opacity: 0 }, { opacity: 1, duration: DURATION.reduced });
    }
    gsap.fromTo(cardEl, { opacity: 0 }, { opacity: 1, duration: DURATION.reduced });
    return;
  }

  if (backdropEl) {
    gsap.fromTo(
      backdropEl,
      { opacity: 0 },
      { opacity: 1, duration: DURATION.fast, ease: EASE.switch },
    );
  }
  gsap.fromTo(
    cardEl,
    { opacity: 0, scale: 0.97, y: 8 },
    {
      opacity: 1,
      scale: 1,
      y: 0,
      duration: DURATION.overlay,
      ease: EASE.primary,
      clearProps: 'transform',
    },
  );
}

/**
 * Clean overlay exit animation — invokes onComplete so React unmounts only after exit finishes.
 */
export function runOverlayExit(
  cardEl: HTMLElement | null,
  backdropEl: HTMLElement | null,
  onComplete: () => void,
): void {
  if (!cardEl || typeof window === 'undefined') {
    onComplete();
    return;
  }
  if (prefersReducedMotion()) {
    gsap.to([cardEl, backdropEl].filter(Boolean), {
      opacity: 0,
      duration: DURATION.reduced,
      onComplete,
    });
    return;
  }

  const tl = gsap.timeline({ onComplete });
  tl.to(
    cardEl,
    {
      opacity: 0,
      scale: 0.97,
      y: 6,
      duration: DURATION.fast,
      ease: EASE.exit,
    },
    0,
  );
  if (backdropEl) {
    tl.to(
      backdropEl,
      { opacity: 0, duration: DURATION.fast, ease: EASE.exit },
      0,
    );
  }
}

/**
 * Crisp tactile press feedback (intended for use inside contextSafe()).
 */
export function runTactilePress(el: HTMLElement | null): void {
  if (!el || prefersReducedMotion()) return;
  gsap.fromTo(
    el,
    { scale: 0.965 },
    {
      scale: 1,
      duration: DURATION.fast,
      ease: EASE.switch,
      clearProps: 'transform',
    },
  );
}

/**
 * Subtle confirmation pulse when resolving an ambiguous date or completing a task.
 */
export function runConfirmationPop(el: HTMLElement | null): void {
  if (!el || prefersReducedMotion()) return;
  gsap.fromTo(
    el,
    { scale: 0.985, opacity: 0.85 },
    {
      scale: 1,
      opacity: 1,
      duration: DURATION.switch,
      ease: EASE.primary,
      clearProps: 'transform',
    },
  );
}

/**
 * Tabular-nums count-up for Dashboard KPI values on initial load only (useGSAP safe).
 */
export function useKpiCount(
  elRef: RefObject<HTMLElement | null>,
  target: number,
  animate: boolean,
): void {
  useGSAP(
    () => {
      const el = elRef.current;
      if (!el || typeof window === 'undefined') return;
      if (!animate || prefersReducedMotion() || target <= 0) {
        el.textContent = String(target);
        return;
      }
      const obj = { val: 0 };
      gsap.to(obj, {
        val: target,
        duration: DURATION.kpi,
        ease: EASE.primary,
        onUpdate: () => {
          el.textContent = String(Math.round(obj.val));
        },
      });
    },
    { scope: elRef, dependencies: [target, animate] },
  );
}

export type FlipState = Flip.FlipState;
export { Flip, gsap, useGSAP };
