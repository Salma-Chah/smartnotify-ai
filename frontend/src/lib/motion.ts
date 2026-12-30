/**
 * Centralized GSAP Motion Architecture for SmartNotify AI.
 * - GPU-composited properties only (transform, opacity).
 * - Mandatory prefers-reduced-motion handling via gsap.matchMedia().
 * - Strict lifecycle cleanup via gsap.context().
 * - Zero elastic bounce, zero idle loops, zero layout thrash.
 */

import gsap from 'gsap';

export const MOTION = {
  easePrimary: 'power3.out',
  easeSwitch: 'power2.out',
  durationEntrance: 0.34,
  durationSwitch: 0.2,
  durationToast: 0.24,
  staggerCalm: 0.045,
} as const;

function isReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return true;
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/**
 * Calm staggered entrance for a view container's `[data-animate="enter"]` children.
 * Returns a cleanup function that reverts gsap.matchMedia() safely on unmount.
 */
export function animateViewEntrance(scope: HTMLElement | null): () => void {
  if (!scope || typeof window === 'undefined') return () => {};
  const mm = gsap.matchMedia();

  mm.add('(prefers-reduced-motion: no-preference)', () => {
    const items = scope.querySelectorAll('[data-animate="enter"]');
    if (!items.length) return;
    gsap.fromTo(
      items,
      { opacity: 0, y: 10 },
      {
        opacity: 1,
        y: 0,
        duration: MOTION.durationEntrance,
        stagger: MOTION.staggerCalm,
        ease: MOTION.easePrimary,
        clearProps: 'transform',
      },
    );
  });

  mm.add('(prefers-reduced-motion: reduce)', () => {
    const items = scope.querySelectorAll('[data-animate="enter"]');
    if (!items.length) return;
    gsap.fromTo(items, { opacity: 0 }, { opacity: 1, duration: 0.12 });
  });

  return () => mm.revert();
}

/**
 * Subtle directional micro-crossfade when switching detail pane, calendar/list view, or tone.
 */
export function animatePanelSwitch(el: HTMLElement | null): () => void {
  if (!el || typeof window === 'undefined') return () => {};
  const mm = gsap.matchMedia();

  mm.add('(prefers-reduced-motion: no-preference)', () => {
    gsap.fromTo(
      el,
      { opacity: 0, y: 6 },
      {
        opacity: 1,
        y: 0,
        duration: MOTION.durationSwitch,
        ease: MOTION.easeSwitch,
        clearProps: 'transform',
      },
    );
  });

  mm.add('(prefers-reduced-motion: reduce)', () => {
    gsap.fromTo(el, { opacity: 0 }, { opacity: 1, duration: 0.12 });
  });

  return () => mm.revert();
}

/**
 * Floating overlay reveal (Cmd/Ctrl+K palette, confirmation modal, toast).
 */
export function animateOverlayReveal(el: HTMLElement | null): () => void {
  if (!el || typeof window === 'undefined') return () => {};
  const mm = gsap.matchMedia();

  mm.add('(prefers-reduced-motion: no-preference)', () => {
    gsap.fromTo(
      el,
      { opacity: 0, scale: 0.98, y: 8 },
      {
        opacity: 1,
        scale: 1,
        y: 0,
        duration: 0.22,
        ease: MOTION.easePrimary,
        clearProps: 'transform',
      },
    );
  });

  mm.add('(prefers-reduced-motion: reduce)', () => {
    gsap.fromTo(el, { opacity: 0 }, { opacity: 1, duration: 0.12 });
  });

  return () => mm.revert();
}

/**
 * Crisp tactile press on primary actions such as "Copier le brouillon".
 */
export function pulseTactilePress(el: HTMLElement | null): void {
  if (!el || isReducedMotion()) return;
  gsap.fromTo(
    el,
    { scale: 0.97 },
    { scale: 1, duration: 0.16, ease: MOTION.easeSwitch, clearProps: 'transform' },
  );
}

/**
 * Subtle initial tabular-nums count-up for Dashboard KPI elements.
 */
export function animateKpiCount(
  el: HTMLElement | null,
  target: number,
  enabled: boolean,
): () => void {
  if (!el || typeof window === 'undefined') return () => {};
  if (!enabled || isReducedMotion() || target <= 0) {
    el.textContent = String(target);
    return () => {};
  }
  const obj = { val: 0 };
  const ctx = gsap.context(() => {
    gsap.to(obj, {
      val: target,
      duration: 0.45,
      ease: MOTION.easePrimary,
      onUpdate: () => {
        el.textContent = String(Math.round(obj.val));
      },
    });
  }, el);
  return () => ctx.revert();
}
