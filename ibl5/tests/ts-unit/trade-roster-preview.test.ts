import { describe, it, expect } from 'vitest';
import { runPreviewScript, settle, stubRestoredPanel } from './trade-preview-stubs';

const USER_TEAM_ID = 13;
const PARTNER_TEAM_ID = 2;

/** Run the offer form script on a form with one user player, ticked or not. */
function setup(hidden: boolean, ticked: boolean) {
  const panel = stubRestoredPanel(hidden, [USER_TEAM_ID, PARTNER_TEAM_ID]);
  const form = {
    elements: {
      check0: { type: 'checkbox', checked: ticked },
      type0: { value: '1' },
      index0: { value: '501' },
      contract0: { value: '100' },
    },
    addEventListener: () => {},
    querySelector: () => null,
  };
  const requests = runPreviewScript(
    'trade-roster-preview.js',
    {
      IBL_TRADE_CONFIG: {
        rosterPreviewApiBaseUrl: 'api.php?op=roster',
        userTeamId: USER_TEAM_ID,
        partnerTeamId: PARTNER_TEAM_ID,
        userTeamColor1: '111111',
        partnerTeamColor1: '222222',
        userTeamTextColor: 'aaaaaa',
        partnerTeamTextColor: 'bbbbbb',
        switchCounter: 1,
        cashStartYear: 1,
        cashEndYear: 1,
        hardCap: 7000,
        userFutureSalary: [0],
        partnerFutureSalary: [0],
      },
    },
    {
      getElementById: () => panel,
      querySelector: () => form,
      querySelectorAll: () => [],
    },
  );
  return { panel, requests };
}

describe('trade-roster-preview.js init after an htmx history restore', () => {
  it('fetches an open panel again so team, dropdown and table agree', async () => {
    const { panel, requests } = setup(false, true);
    await settle();

    expect(requests.map((query) => query.get('display'))).toEqual(['ratings']);
    expect(requests[0].get('teamid')).toBe(String(USER_TEAM_ID));
    expect(panel.container.innerHTML).toBe('ratings');
    expect(panel.slot.select.value).toBe('ratings');
    expect(panel.activeTeams()).toEqual([USER_TEAM_ID]);
    expect(panel.slot.colors['--team-color-primary']).toBe('#111111');

    panel.slot.select.pick('total_s');
    panel.slot.select.pick('ratings');
    expect(requests.map((query) => query.get('display'))).toEqual(['ratings', 'total_s', 'ratings']);
  });

  it('hides an open panel when the restored form holds no trade', async () => {
    const { panel, requests } = setup(false, false);
    await settle();

    expect(requests).toHaveLength(0);
    expect(panel.hidden).toBe(true);
    expect(panel.container.innerHTML).toContain('Select players');
    expect(panel.slot.select.value).toBe('ratings');
  });

  it('sends nothing for a closed panel, and resets its view and team', async () => {
    const { panel, requests } = setup(true, false);
    await settle();

    expect(requests).toHaveLength(0);
    expect(panel.hidden).toBe(true);
    expect(panel.slot.select.value).toBe('ratings');
    expect(panel.activeTeams()).toEqual([USER_TEAM_ID]);
  });

  it('colors the dropdown for the team on screen', () => {
    const { panel } = setup(false, true);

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
