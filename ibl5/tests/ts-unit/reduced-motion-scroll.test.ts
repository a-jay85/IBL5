import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { fileURLToPath } from 'node:url';

const jslib = fileURLToPath(new URL('../../jslib/', import.meta.url));

type Handler = (event: unknown) => void;

function load(file: string, sandbox: Record<string, unknown>): void {
  runInNewContext(readFileSync(`${jslib}${file}`, 'utf8'), sandbox);
}

function mediaQuery(state: { reduce: boolean }) {
  return (query: string) => {
    expect(query).toBe('(prefers-reduced-motion: reduce)');
    return { matches: state.reduce };
  };
}

describe('schedule-scroll.js reduced motion', () => {
  function setup(state: { reduce: boolean }) {
    const calls: Array<{ behavior: string }> = [];
    const handlers: Handler[] = [];
    class FakeElement {}
    const target = { getBoundingClientRect: () => ({ top: 100, height: 20 }) };
    const trigger = {
      getAttribute: () => 'tgt',
      hasAttribute: () => false,
    };
    const origin = Object.assign(new FakeElement(), { closest: () => trigger });
    const win: Record<string, unknown> = {
      pageYOffset: 0,
      innerHeight: 800,
      matchMedia: mediaQuery(state),
      scrollTo: (opts: { behavior: string }) => calls.push(opts),
    };
    load('schedule-scroll.js', {
      window: win,
      Element: FakeElement,
      document: {
        documentElement: { scrollTop: 0 },
        getElementById: () => target,
        addEventListener: (_: string, h: Handler) => handlers.push(h),
      },
    });
    return { calls, click: () => handlers[0]({ target: origin, preventDefault: () => {} }) };
  }

  it('uses smooth scrolling by default and auto when reduced motion is on, evaluated per click', () => {
    const state = { reduce: false };
    const { calls, click } = setup(state);
    click();
    state.reduce = true;
    click();
    expect(calls.map((c) => c.behavior)).toEqual(['smooth', 'auto']);
  });
});

describe('trade-review-preview.js reduced motion', () => {
  function setup(state: { reduce: boolean }) {
    const calls: Array<{ behavior: string }> = [];
    const panel = {
      hidden: true,
      querySelectorAll: () => [],
      querySelector: () => null,
      scrollIntoView: (opts: { behavior: string }) => calls.push(opts),
    };
    const button = {
      handler: null as null | (() => void),
      textContent: '',
      getAttribute: () => '1',
      addEventListener(_: string, h: () => void) {
        this.handler = h;
      },
    };
    const sandbox: Record<string, unknown> = {
      window: {
        IBL_TRADE_REVIEW_CONFIGS: { 1: { userTeamId: 1, fromTeamId: 1, toTeamId: 2, rosterPreviewApiBaseUrl: '' } },
        innerWidth: 500,
        matchMedia: mediaQuery(state),
      },
      document: {
        readyState: 'complete',
        getElementById: () => panel,
        querySelectorAll: (sel: string) => (sel === '[data-preview-offer]' ? [button] : []),
        addEventListener: () => {},
      },
      fetch: () => new Promise(() => {}),
      AbortController,
    };
    load('trade-preview-view.js', sandbox);
    load('trade-review-preview.js', sandbox);
    return {
      calls,
      toggle: () => {
        panel.hidden = true; // force the "show" branch each time
        button.handler?.call(button);
      },
    };
  }

  it('uses smooth scrolling by default and auto when reduced motion is on, evaluated per toggle', () => {
    const state = { reduce: false };
    const { calls, toggle } = setup(state);
    toggle();
    state.reduce = true;
    toggle();
    expect(calls.map((c) => c.behavior)).toEqual(['smooth', 'auto']);
  });
});

describe('block-fa-admin.js reduced motion', () => {
  function setup(state: { reduce: boolean }, hasMessage = true) {
    const calls: Array<{ behavior: string; block: string }> = [];
    const loadHandlers: Array<() => void> = [];
    const message = {
      scrollIntoView: (opts: { behavior: string; block: string }) => calls.push(opts),
    };
    load('block-fa-admin.js', {
      window: {
        matchMedia: mediaQuery(state),
        addEventListener: (type: string, h: () => void) => {
          if (type === 'load') loadHandlers.push(h);
        },
      },
      document: {
        getElementById: (id: string) => (hasMessage && id === 'actionMessage' ? message : null),
        addEventListener: () => {},
      },
    });
    return {
      calls,
      fireLoad: () => {
        expect(loadHandlers).toHaveLength(1);
        loadHandlers[0]();
      },
    };
  }

  it('uses smooth scrolling by default and auto when reduced motion is on, evaluated per load', () => {
    const state = { reduce: false };
    const { calls, fireLoad } = setup(state);
    fireLoad();
    state.reduce = true;
    fireLoad();
    expect(calls.map((c) => c.behavior)).toEqual(['smooth', 'auto']);
    expect(calls.map((c) => c.block)).toEqual(['start', 'start']);
  });

  it('does not scroll or throw when the page has no action message', () => {
    const { calls, fireLoad } = setup({ reduce: false }, false);
    expect(fireLoad).not.toThrow();
    expect(calls).toHaveLength(0);
  });
});
