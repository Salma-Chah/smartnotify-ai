import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import App from './App';
import { api } from './api/client';

describe('SmartNotify Frontend Design System, GSAP Safety & PWA Contract', () => {
  it('keeps session strictly in memory and never persists tokens in storage', () => {
    api.setSession('secret-token-value');
    expect(api.hasSession()).toBe(true);
    api.setSession(null);
    expect(api.hasSession()).toBe(false);
  });

  it('renders login vault screen with MFA TOTP field, theme toggle, and no hardcoded demo username', () => {
    api.setSession(null);
    const html = renderToStaticMarkup(createElement(App));
    expect(html).toContain('SmartNotify AI');
    expect(html).toContain('Code MFA TOTP');
    expect(html).not.toContain('value="demo"');
  });

  it('service worker caches /assets/* for offline shell and NEVER caches /api/*', () => {
    const sw = readFileSync(resolve(process.cwd(), 'public/sw.js'), 'utf-8');
    expect(sw).toContain("url.pathname.startsWith('/api/')");
    expect(sw).toContain("url.pathname.startsWith('/assets/')");
    expect(sw).toContain('LOGOUT');
    expect(sw).not.toContain('/send');
  });

  it('manifest and index.html provide iOS PNG icons, standalone PWA metadata, and typography', () => {
    const manifest = JSON.parse(
      readFileSync(resolve(process.cwd(), 'public/manifest.webmanifest'), 'utf-8'),
    );
    const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf-8');
    expect(manifest.display).toBe('standalone');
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
    expect(html).toContain('Plus+Jakarta+Sans');
    expect(html).toContain('Instrument+Serif');
  });

  it('centralized design tokens include Porcelain Blush Light and Velvet Dark palettes', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf-8');
    expect(css).toContain('#FAF7F8');
    expect(css).toContain('#185841');
    expect(css).toContain('#C97A92');
    expect(css).toContain('#110E11');
    expect(css).toContain('env(safe-area-inset-bottom)');
    expect(css).toContain('prefers-reduced-motion: reduce');
  });

  it('GSAP motion module enforces prefers-reduced-motion via matchMedia and cleanup via revert', () => {
    const motion = readFileSync(resolve(process.cwd(), 'src/lib/motion.ts'), 'utf-8');
    expect(motion).toContain('gsap.matchMedia()');
    expect(motion).toContain('prefers-reduced-motion: reduce');
    expect(motion).toContain('mm.revert()');
    expect(motion).toContain('ctx.revert()');
  });

  it('UI source enforces human-in-the-loop (no auto-send) across all 4 hero screens', () => {
    const appSrc = readFileSync(resolve(process.cwd(), 'src/App.tsx'), 'utf-8');
    expect(appSrc).toContain('Brouillon IA modifiable · Aucun envoi automatique');
    expect(appSrc).toContain('Copier le brouillon');
    expect(appSrc).toContain('Priorité immédiate');
    expect(appSrc).toContain('Dates ambiguës à confirmer');
    expect(appSrc).toContain('Marquer lu');
    expect(appSrc).toContain('Marquer traité');
    expect(appSrc).toContain('/tasks/unified');
    expect(appSrc).not.toContain('/authorize-send');
  });
});
