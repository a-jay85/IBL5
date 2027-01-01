import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { fileURLToPath } from 'node:url';
import { stubSelect, stubServedDropdown, stubSlot } from './trade-preview-stubs';

const source = readFileSync(
  fileURLToPath(new URL('../../jslib/trade-preview-view.js', import.meta.url)),
  'utf8',
);

type Slot = ReturnType<typeof stubSlot>;

interface ViewHelper {
  buildParams(view: string): string;
  sync(slot: Slot | null, view: string): void;
  setColors(slot: Slot | null, color: string, textColor: string): void;
  adopt(slot: Slot | null, container: { querySelector(selector: string): unknown }): void;
  bind(slot: Slot | null, onPick: (view: string) => void): void;
}

function loadHelper(): ViewHelper {
  const window: { IBL_tradePreviewView?: ViewHelper } = {};
  runInNewContext(source, { window });
  if (window.IBL_tradePreviewView === undefined) {
    throw new Error('trade-preview-view.js did not register its helper');
  }
  return window.IBL_tradePreviewView;
}

const helper = loadHelper();
const values = (slot: Slot) => slot.select.options.map((option) => option.value);

describe('trade-preview-view.js buildParams', () => {
  it.each([
    ['split:home', '&display=split&split=home'],
    ['chunk', '&display=chunk'],
    ['splits', '&display=splits'],
    ['split', '&display=split'],
    ['xsplit:home', '&display=xsplit%3Ahome'],
    ['split:', '&display=split&split='],
  ])('sends %s as %s', (view, expected) => {
    expect(helper.buildParams(view)).toBe(expected);
  });
});

describe('trade-preview-view.js adopt', () => {
  it('takes the served options and view, then drops the served dropdown', () => {
    const slot = stubSlot(stubSelect(['ratings', 'contracts'], 'ratings'));
    const served = stubServedDropdown(['ratings', 'contracts', 'split:home'], 'split:home');

    helper.adopt(slot, { querySelector: () => served });

    expect(values(slot)).toEqual(['ratings', 'contracts', 'split:home']);
    expect(slot.select.value).toBe('split:home');
    expect(served.removed).toBe(true);
    expect(served.caption.removed).toBe(true);
  });

  it('leaves the options alone when the served list is the same', () => {
    const slot = stubSlot(stubSelect(['ratings', 'contracts'], 'ratings'));
    const served = stubServedDropdown(['ratings', 'contracts'], 'contracts');

    helper.adopt(slot, { querySelector: () => served });

    expect(slot.select.replaceCalls).toBe(0);
    expect(slot.select.value).toBe('contracts');
  });

  it('keeps a caption that holds other text', () => {
    const slot = stubSlot(stubSelect(['ratings'], 'ratings'));
    const served = stubServedDropdown(['ratings'], 'ratings', 'Team totals');

    helper.adopt(slot, { querySelector: () => served });

    expect(served.removed).toBe(true);
    expect(served.caption.removed).toBe(false);
  });

  it('keeps the page dropdown when the answer has none', () => {
    const slot = stubSlot(stubSelect(['ratings', 'contracts'], 'contracts'));

    helper.adopt(slot, { querySelector: () => null });

    expect(values(slot)).toEqual(['ratings', 'contracts']);
    expect(slot.select.value).toBe('contracts');
  });
});

describe('trade-preview-view.js sync, setColors and bind', () => {
  it('shows an offered view and ignores one it does not offer', () => {
    const slot = stubSlot(stubSelect(['ratings', 'contracts'], 'ratings'));

    helper.sync(slot, 'contracts');
    expect(slot.select.value).toBe('contracts');

    helper.sync(slot, 'split:home');
    expect(slot.select.value).toBe('contracts');
  });

  it('writes both team colors on the slot', () => {
    const slot = stubSlot(stubSelect(['ratings'], 'ratings'));

    helper.setColors(slot, '552583', 'FDB927');

    expect(slot.colors).toEqual({
      '--team-color-primary': '#552583',
      '--team-color-on-primary': '#FDB927',
    });
  });

  it('reports each pick', () => {
    const slot = stubSlot(stubSelect(['ratings', 'contracts'], 'ratings'));
    const picks: string[] = [];

    helper.bind(slot, (view) => picks.push(view));
    slot.select.pick('contracts');
    slot.select.pick('ratings');

    expect(picks).toEqual(['contracts', 'ratings']);
  });
});
