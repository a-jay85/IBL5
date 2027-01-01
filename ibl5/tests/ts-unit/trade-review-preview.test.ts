import { describe, it, expect } from 'vitest';
import { runPreviewScript, settle, stubElement, stubRestoredPanel } from './trade-preview-stubs';

const FROM_TEAM_ID = 13;
const TO_TEAM_ID = 2;

/** Run the review page script on one offer whose panel is open or closed. */
function setup(hidden: boolean) {
  const panel = stubRestoredPanel(hidden, [FROM_TEAM_ID, TO_TEAM_ID]);
  const button = stubElement('data-preview-offer', '7');
  const requests = runPreviewScript(
    'trade-review-preview.js',
    {
      innerWidth: 1280,
      IBL_TRADE_REVIEW_CONFIGS: {
        7: {
          rosterPreviewApiBaseUrl: 'api.php?op=roster',
          fromTeam: 'Lakers',
          toTeam: 'Celtics',
          fromTeamId: FROM_TEAM_ID,
          toTeamId: TO_TEAM_ID,
          fromPids: [501],
          toPids: [502],
          fromCash: { 1: 100 },
          toCash: { 1: 30 },
          cashStartYear: 1,
          cashEndYear: 1,
          fromColor1: '111111',
          toColor1: '222222',
          fromTextColor: 'aaaaaa',
          toTextColor: 'bbbbbb',
          userTeamId: FROM_TEAM_ID,
        },
      },
    },
    { getElementById: () => panel, querySelectorAll: () => [button] },
  );
  return { panel, button, requests };
}

/**
 * Open the preview, pick Contracts and, when `logoIndex` is given, switch to
 * that team. Returns the query of the last preview request.
 */
function contractsQuery(logoIndex?: number): URLSearchParams {
  const { panel, button, requests } = setup(true);
  button.click();
  panel.slot.select.pick('contracts');
  if (logoIndex !== undefined) {
    panel.logos[logoIndex].click();
  }
  return requests[requests.length - 1];
}

// The API reads userCash as what userTeamId sends and flips the sides itself
// when the viewed team is the other one, so the script must not flip them too.
describe('trade-review-preview.js contracts cash params', () => {
  it.each([
    ['from', undefined, FROM_TEAM_ID],
    ['to', 1, TO_TEAM_ID],
  ])('keeps the sender order when viewing the %s team', (_, logoIndex, teamId) => {
    const query = contractsQuery(logoIndex);

    expect(query.get('teamid')).toBe(String(teamId));
    expect(query.get('userTeamId')).toBe(String(FROM_TEAM_ID));
    expect(query.get('userCash1')).toBe('100');
    expect(query.get('partnerCash1')).toBe('30');
  });
});

describe('trade-review-preview.js init after an htmx history restore', () => {
  it('fetches an open panel again so team, dropdown and table agree', async () => {
    const { panel, button, requests } = setup(false);
    await settle();

    expect(requests.map((query) => query.get('display'))).toEqual(['ratings']);
    expect(requests[0].get('teamid')).toBe(String(FROM_TEAM_ID));
    expect(panel.container.innerHTML).toBe('ratings');
    expect(panel.slot.select.value).toBe('ratings');
    expect(panel.activeTeams()).toEqual([FROM_TEAM_ID]);
    expect(panel.slot.colors['--team-color-primary']).toBe('#111111');

    panel.slot.select.pick('total_s');
    panel.slot.select.pick('ratings');
    expect(requests.map((query) => query.get('display'))).toEqual(['ratings', 'total_s', 'ratings']);

    // Closing and reopening keeps the loaded table.
    button.click();
    button.click();
    expect(requests).toHaveLength(3);
  });

  it('sends nothing for a closed panel until Preview is pressed', async () => {
    const { panel, button, requests } = setup(true);
    await settle();

    expect(requests).toHaveLength(0);
    expect(panel.slot.select.value).toBe('ratings');
    expect(panel.activeTeams()).toEqual([FROM_TEAM_ID]);

    button.click();
    expect(requests.map((query) => query.get('display'))).toEqual(['ratings']);
  });

  it('colors the dropdown for the team on screen', () => {
    const { panel } = setup(false);

    panel.logos[1].click();
    expect(panel.slot.colors).toEqual({
      '--team-color-primary': '#222222',
      '--team-color-on-primary': '#bbbbbb',
    });

    panel.logos[0].click();
    expect(panel.slot.colors).toEqual({
      '--team-color-primary': '#111111',
      '--team-color-on-primary': '#aaaaaa',
    });
  });
});
