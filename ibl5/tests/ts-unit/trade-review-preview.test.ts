import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { fileURLToPath } from 'node:url';

const sources = ['trade-preview-view.js', 'trade-review-preview.js'].map((file) =>
  readFileSync(
    fileURLToPath(new URL(`../../jslib/${file}`, import.meta.url)),
    'utf8',
  ),
);

const FROM_TEAM_ID = 13;
const TO_TEAM_ID = 2;

/**
 * Run the review page script against a stub panel, open the preview, pick
 * Contracts and, when `logoTeamId` is given, switch to that team. Returns the
 * query of the last preview request.
 */
function contractsQuery(logoTeamId?: number): URLSearchParams {
  type Handler = () => void;
  const stub = (attribute: string, value: string) => {
    const handlers: Handler[] = [];
    return {
      textContent: '',
      classList: { add: () => {}, remove: () => {} },
      getAttribute: (name: string) => (name === attribute ? value : null),
      addEventListener: (_type: string, handler: Handler) =>
        handlers.push(handler),
      click() {
        handlers.forEach((handler) => handler.call(this));
      },
    };
  };
  const tab = stub('data-display', 'contracts');
  const logo = stub('data-team-id', String(logoTeamId));
  const button = stub('data-preview-offer', '7');
  const panel = {
    hidden: true,
    scrollIntoView: () => {},
    querySelector: (selector: string) =>
      selector === '.table-scroll-container' ? { innerHTML: '' } : null,
    querySelectorAll: (selector: string) =>
      selector.includes('logo') ? [logo] : [tab],
  };
  const urls: string[] = [];

  const window = {
    innerWidth: 1280,
    IBL_TRADE_REVIEW_CONFIGS: {
      7: {
        rosterPreviewApiBaseUrl: 'api.php?op=roster',
        fromTeam: 'Lakers',
        toTeam: 'Celtics',
        fromTeamId: FROM_TEAM_ID,
        toTeamId: TO_TEAM_ID,
        fromPids: [],
        toPids: [],
        fromCash: { 1: 100 },
        toCash: { 1: 30 },
        cashStartYear: 1,
        cashEndYear: 1,
        userTeamId: FROM_TEAM_ID,
      },
    },
  };
  const context = {
    window,
    document: {
      readyState: 'complete',
      getElementById: () => panel,
      querySelectorAll: () => [button],
    },
    AbortController,
    fetch: (url: string) => {
      urls.push(url);
      return new Promise(() => {});
    },
  };
  sources.forEach((source) => runInNewContext(source, context));

  button.click();
  tab.click();
  if (logoTeamId !== undefined) {
    logo.click();
  }

  return new URL(urls[urls.length - 1], 'http://localhost/').searchParams;
}

// The API reads userCash as what userTeamId sends and flips the sides itself
// when the viewed team is the other one, so the script must not flip them too.
describe('trade-review-preview.js contracts cash params', () => {
  it.each([
    ['from', undefined, FROM_TEAM_ID],
    ['to', TO_TEAM_ID, TO_TEAM_ID],
  ])('keeps the sender order when viewing the %s team', (_, logoId, teamId) => {
    const query = contractsQuery(logoId);

    expect(query.get('teamid')).toBe(String(teamId));
    expect(query.get('userTeamId')).toBe(String(FROM_TEAM_ID));
    expect(query.get('userCash1')).toBe('100');
    expect(query.get('partnerCash1')).toBe('30');
  });
});
