import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { fileURLToPath } from 'node:url';

const source = readFileSync(
  fileURLToPath(new URL('../../jslib/trade-preview-view.js', import.meta.url)),
  'utf8',
);

function buildParams(view: string): string {
  const window: { IBL_tradePreviewView?: { buildParams(view: string): string } } = {};
  runInNewContext(source, { window });
  if (window.IBL_tradePreviewView === undefined) {
    throw new Error('trade-preview-view.js did not register its helper');
  }
  return window.IBL_tradePreviewView.buildParams(view);
}

describe('trade-preview-view.js buildParams', () => {
  it.each([
    ['split:home', '&display=split&split=home'],
    ['chunk', '&display=chunk'],
    ['splits', '&display=splits'],
    ['split', '&display=split'],
    ['xsplit:home', '&display=xsplit%3Ahome'],
    ['split:', '&display=split&split='],
  ])('sends %s as %s', (view, expected) => {
    expect(buildParams(view)).toBe(expected);
  });
});
