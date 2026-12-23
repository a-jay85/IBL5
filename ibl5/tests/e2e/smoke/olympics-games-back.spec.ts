import { test, expect } from '../fixtures/base';
import { readOlympicsTeamCard } from '../helpers/olympics-team-card';
import { publicStorageState } from '../helpers/public-storage-state';

// Olympics Team card — games back stored in the CI seed. Read only.
test.use({ storageState: publicStorageState() });

test.describe('Olympics Team card games back', () => {
  test('card games back matches the seeded group values', async ({ page }) => {
    const shown: number[] = [];
    for (const teamid of [1, 2, 3, 4]) {
      shown.push((await readOlympicsTeamCard(page, teamid)).gamesBack);
    }

    expect(shown).toEqual([0, 1, 0, 1]);
  });
});
