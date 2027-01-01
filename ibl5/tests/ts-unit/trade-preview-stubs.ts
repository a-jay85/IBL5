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

/** A select that, like a real one, takes only a value it offers. */
export function stubSelect(values: string[], selected: string) {
  const handlers: Handler[] = [];
  let options = values.map((value) => ({ value }));
  let current = selected;
  return {
    replaceCalls: 0,
    get options() {
      return options;
    },
    get children() {
      return options;
    },
    get value() {
      return current;
    },
    set value(next: string) {
      current = options.some((option) => option.value === next) ? next : '';
    },
    replaceChildren(...next: { value: string }[]) {
      this.replaceCalls += 1;
      options = next;
      current = next[0]?.value ?? '';
    },
    addEventListener: (_type: string, handler: Handler) => handlers.push(handler),
    /** What a GM does: pick an option, which fires `change`. */
    pick(view: string) {
      this.value = view;
      handlers.forEach((handler) => handler({}));
    },
  };
}

/** The page's own dropdown slot, with the colors written on it. */
export function stubSlot(select: ReturnType<typeof stubSelect>) {
  const colors: Record<string, string> = {};
  return {
    select,
    colors,
    style: {
      setProperty: (name: string, value: string) => {
        colors[name] = value;
      },
    },
    querySelector: () => select,
  };
}

/** A caption dropdown as the API serves it for a table showing `view`. */
export function stubServedDropdown(values: string[], view: string, captionText = '') {
  const select = stubSelect(values, view);
  const caption = {
    textContent: captionText,
    removed: false,
    remove() {
      this.removed = true;
    },
  };
  return {
    select,
    caption,
    removed: false,
    querySelector: () => select,
    closest: () => caption,
    remove() {
      this.removed = true;
    },
  };
}

const SERVED_VIEWS = ['ratings', 'total_s', 'contracts', 'split:home'];

/**
 * A preview panel as an htmx history snapshot restores it: a split was picked
 * and the second team was on screen, so the dropdown shows the split and the
 * second logo is the active one.
 */
export function stubRestoredPanel(hidden: boolean, teamIds: [number, number]) {
  const logos = teamIds.map((id, i) =>
    stubElement('data-team-id', String(id), i === 1 ? ['trade-roster-preview__logo--active'] : []),
  );
  const slot = stubSlot(stubSelect(SERVED_VIEWS, 'split:home'));
  const container = {
    innerHTML: 'split:home',
    style: {},
    closest: () => null,
    // The fetch stub answers with the view name in place of a table.
    querySelector() {
      return stubServedDropdown(SERVED_VIEWS, this.innerHTML);
    },
    querySelectorAll: () => [],
  };
  return {
    hidden,
    logos,
    slot,
    container,
    scrollIntoView: () => {},
    querySelector(selector: string) {
      if (selector === '.table-scroll-container') return container;
      if (selector === '.trade-roster-preview__view') return slot;
      return null;
    },
    querySelectorAll: () => logos,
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
