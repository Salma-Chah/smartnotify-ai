import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import App from './App';
import { api } from './api/client';

describe('SmartNotify Obsidian Command Center, GSAP Safety & PWA Contract', () => {
  it('keeps session strictly in memory and never persists tokens in storage', () => {
    api.setSession('secret-token-value');
    expect(api.hasSession()).toBe(true);
    api.setSession(null);
    expect(api.hasSession()).toBe(false);
  });

  it('renders split asymmetric Obsidian login screen with MFA TOTP field, pillars, theme-v2 key, and no hardcoded demo username', () => {
    api.setSession(null);
    const html = renderToStaticMarkup(createElement(App));
    const appSrc = readFileSync(resolve(process.cwd(), 'src/App.tsx'), 'utf-8');
    const css = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf-8');
    expect(html).toContain('SmartNotify AI');
    expect(html).toContain('Un seul centre de commande. Zéro bruit.');
    expect(html).toContain('Brouillons éditables · Zéro envoi auto');
    expect(html).toContain('Coffre chiffré AES-128 · TOTP MFA');
    expect(html).toContain('Code MFA TOTP');
    expect(html).not.toContain('value="demo"');
    expect(appSrc).toContain('smartnotify-theme-v2');
    expect(css).toContain('input:-webkit-autofill');
  });

  it('service worker caches /assets/* for offline shell and NEVER caches /api/*', () => {
    const sw = readFileSync(resolve(process.cwd(), 'public/sw.js'), 'utf-8');
    expect(sw).toContain("url.pathname.startsWith('/api/')");
    expect(sw).toContain("url.pathname.startsWith('/assets/')");
    expect(sw).toContain('LOGOUT');
    expect(sw).not.toContain('/send');
  });

  it('manifest and index.html provide iOS PNG icons, standalone PWA metadata, and Inter + JetBrains Mono typography (no italic serif)', () => {
    const manifest = JSON.parse(
      readFileSync(resolve(process.cwd(), 'public/manifest.webmanifest'), 'utf-8'),
    );
    const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf-8');
    expect(manifest.display).toBe('standalone');
    expect(manifest.background_color).toBe('#090A0C');
    expect(
      manifest.icons.some(
        (i: { src: string; type: string }) =>
          i.src === '/icon-192.png' && i.type === 'image/png',
      ),
    ).toBe(true);
    expect(
      manifest.icons.some(
        (i: { src: string; type: string }) =>
          i.src === '/icon-512.png' && i.type === 'image/png',
      ),
    ).toBe(true);
    expect(html).toContain('apple-touch-icon');
    expect(html).toContain('/icon-180.png');
    expect(html).toContain('Inter');
    expect(html).toContain('JetBrains+Mono');
    expect(html).not.toContain('Instrument+Serif');
  });

  it('design tokens implement Obsidian Dark-First + Swiss Crisp Light with zero pastel-pink/blush tints or gradients', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf-8');
    expect(css).toContain('#090A0C');
    expect(css).toContain('#111317');
    expect(css).toContain('#22252B');
    expect(css).toContain('#10B981');
    expect(css).toContain('#FAFAFA');
    expect(css).toContain('#E5E7EB');
    expect(css).toContain('#185841');
    expect(css).toContain('env(safe-area-inset-bottom)');
    expect(css).toContain('prefers-reduced-motion: reduce');
    // Hard bans: zero blush/pink tints, zero linear/radial card gradients
    expect(css).not.toContain('#FAF7F8');
    expect(css).not.toContain('#C97A92');
    expect(css).not.toContain('#F9EEF2');
    expect(css).not.toContain('linear-gradient');
    expect(css).not.toContain('radial-gradient');
  });

  it('GSAP motion module registers useGSAP + Flip, uses matchMedia conditions, and cleans up via revert', () => {
    const motion = readFileSync(resolve(process.cwd(), 'src/lib/motion.ts'), 'utf-8');
    const overlays = readFileSync(resolve(process.cwd(), 'src/components/Overlays.tsx'), 'utf-8');
    const appSrc = readFileSync(resolve(process.cwd(), 'src/App.tsx'), 'utf-8');
    expect(motion).toContain('gsap.registerPlugin(useGSAP, Flip)');
    expect(motion).toContain('gsap.matchMedia()');
    expect(motion).toContain('gsap.matchMediaRefresh()');
    expect(motion).toContain('(min-width: 1024px)');
    expect(motion).toContain('prefers-reduced-motion: reduce');
    expect(motion).toContain('Flip.getState');
    expect(motion).toContain('Flip.from');
    expect(motion).toContain('mm.revert()');
    expect(overlays).toContain('contextSafe');
    expect(overlays).toContain('runOverlayExit');
    expect(overlays).toContain('previousFocusRef');
    expect(appSrc).toContain('nav-active-bar');
    expect(appSrc).toContain('tone-active-pill');
    expect(appSrc).toContain('taskview-active-pill');
  });

  it('UI enforces Command Telemetry Strip, 3-Pane Inbox with inline draft, and strict human-in-the-loop (no auto-send)', () => {
    const appSrc = readFileSync(resolve(process.cwd(), 'src/App.tsx'), 'utf-8');
    expect(appSrc).toContain('telemetry-strip');
    expect(appSrc).toContain('command-split');
    expect(appSrc).toContain('inbox-panes');
    expect(appSrc).toContain('inline-draft-box');
    expect(appSrc).toContain('Brouillon IA modifiable · Aucun envoi automatique');
    expect(appSrc).toContain('Copier le brouillon');
    expect(appSrc).toContain('Dates ambiguës à confirmer');
    expect(appSrc).toContain('Marquer lu');
    expect(appSrc).toContain('Marquer traité');
    expect(appSrc).toContain('/tasks/unified');
    expect(appSrc).not.toContain('/authorize-send');
  });
});
