import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { setState } from '../helpers/test-state';
import { runUpdater } from '../helpers/updater';

// Presses "Update All The Things" with two drafted players who share a name, then
// reads the saved ibl_plr.college of each. Each must get the college on his own
// draft-class row.
//
// The updater reads ibl_settings straight from the DB, so this uses setState.
test.describe.configure({ mode: 'serial', timeout: 120_000 });

test.describe('Updater college fill for same-name players', () => {
  let previousSettings: Record<string, string> = {};

  test.beforeEach(async ({ request }) => {
    // A killed worker never reaches afterEach, so clear its leftovers first.
    await request.delete('test-state.php?action=college-namesake-restore');
    const result = await setState(request, {
      'Current Season Phase': 'Playoffs',
    });
    previousSettings = result.previous;
  });

  test.afterEach(async ({ request }) => {
    await request.delete('test-state.php?action=college-namesake-restore');
    await setState(request, previousSettings);
  });

  test('each same-name player is saved with his own college', async ({
    page,
    request,
  }) => {
    const planted = await request.delete(
      'test-state.php?action=college-namesake-plant',
    );
    expect(planted.ok(), await planted.text()).toBe(true);
    const readColleges = async (): Promise<Record<string, string>> => {
      const response = await request.get(
        'test-state.php?action=college-namesake-read',
      );
      expect(response.ok(), await response.text()).toBe(true);
      return ((await response.json()) as { colleges: Record<string, string> })
        .colleges;
    };
    expect(await readColleges()).toEqual({ '89780': '', '89781': '' });

    await runUpdater(page);

    await assertNoPhpErrors(page);
    expect(await readColleges()).toEqual({
      '89780': 'E2E Duke',
      '89781': 'E2E Kansas',
    });
  });
});
