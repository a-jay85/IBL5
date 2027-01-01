import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { fileURLToPath } from 'node:url';

type Handler = (event: unknown) => void;

/** An element with one attribute, a live class list and working clicks. */
export function stubElement(attribute: string, value: string, classes: string[] = []) {
  const handlers: Handler[] = [];
  const active = new Set(classes);
  return {
    textContent: '',
    classes: active,
    classList: {
      add: (name: string) => active.add(name),
      remove: (name: string) => active.delete(name),
      toggle: (name: string, on: boolean) => (on ? active.add(name) : active.delete(name)),
    },
    getAttribute: (name: string) => (name === attribute ? value : null),
    addEventListener: (_type: string, handler: Handler) => handlers.push(handler),
    click() {
      handlers.forEach((handler) => handler.call(this, {}));
    },
  };
}

/** The dropdown the API would serve for a table showing `view`. */
function stubDropdown(view: string) {
  const select = {
    value: view,
    options: ['ratings', 'total_s', 'split:home'].map((value) => ({ value })),
    removeAttribute: () => {},
    setAttribute: () => {},
    focusCalls: [] as unknown[],
    focus(options?: unknown) {
      this.focusCalls.push(options);
    },
  };
  return { select, querySelector: () => select, closest: () => null };
}

type StubDropdown = ReturnType<typeof stubDropdown>;

/**
 * A preview panel as an htmx history snapshot restores it: a split was picked
 * and the second team was on screen, so no tab is active, the slot holds the
 * old dropdown and the second logo is the active one.
 */
export function stubRestoredPanel(hidden: boolean, teamIds: [number, number]) {
  const tabs = ['ratings', 'total_s'].map((view) => stubElement('data-display', view));
  const logos = teamIds.map((id, i) =>
    stubElement('data-team-id', String(id), i === 1 ? ['trade-roster-preview__logo--active'] : []),
  );
  const slot = {
    dropdown: stubDropdown('split:home') as StubDropdown | null,
    focused: false,
    contains() {
      return this.focused;
    },
    replaceChildren(next?: StubDropdown) {
      this.dropdown = next ?? null;
    },
    querySelector() {
      return this.dropdown?.select ?? null;
    },
    addEventListener: () => {},
  };
  const container = {
    innerHTML: 'split:home',
    style: {},
    closest: () => null,
    // The fetch stub answers with the view name in place of a table.
    querySelector() {
      return stubDropdown(this.innerHTML);
    },
    querySelectorAll: () => [],
  };
  const colors: Record<string, string> = {};
  const tabBar = {
    style: {
      setProperty: (name: string, value: string) => {
        colors[name] = value;
      },
    },
  };
  return {
    hidden,
    tabs,
    slot,
    container,
    colors,
    querySelector(selector: string) {
      if (selector === '.table-scroll-container') return container;
      if (selector === '.trade-roster-preview__view') return slot;
      if (selector === '.trade-roster-preview__tabs') return tabBar;
      return null;
    },
    querySelectorAll: (selector: string) => (selector.includes('logo') ? logos : tabs),
    activeTabs: () =>
      tabs
        .filter((tab) => tab.classes.has('ibl-tab--active'))
        .map((tab) => tab.getAttribute('data-display')),
    activeTeams: () =>
      logos
        .filter((logo) => logo.classes.has('trade-roster-preview__logo--active'))
        .map((logo) => Number(logo.getAttribute('data-team-id'))),
  };
}

/** Load the view helper and one page script. Returns the preview requests. */
export function runPreviewScript(
  file: string,
  window: Record<string, unknown>,
  document: Record<string, unknown>,
): URLSearchParams[] {
  const requests: URLSearchParams[] = [];
  const context = {
    window,
    document: { readyState: 'complete', activeElement: null, ...document },
    AbortController,
    fetch: (url: string) => {
      const query = new URL(url, 'http://localhost/').searchParams;
      requests.push(query);
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ html: query.get('display') }),
      });
    },
  };
  for (const name of ['trade-preview-view.js', file]) {
    runInNewContext(
      readFileSync(fileURLToPath(new URL(`../../jslib/${name}`, import.meta.url)), 'utf8'),
      context,
    );
  }
  return requests;
}

/** Let the stubbed fetch chain finish. */
export function settle(): Promise<void> {
  return new Promise((resolve) => setImmediate(resolve));
}
