import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { runInNewContext } from 'node:vm';
import { describe, expect, it } from 'vitest';

// Runs the real jslib script against a minimal fake DOM holding one leader
// runner-up link, the only element that uses both name helpers.
const source = readFileSync(resolve(__dirname, '../../jslib/name-abbreviation.js'), 'utf8');

const CHAR_WIDTH = 10;

/** Text the script leaves in a link that is `available` px wide. */
function render(fullName: string, innerWidth: number, available: number): string {
    const link = {
        textContent: fullName,
        dataset: {} as Record<string, string>,
        getBoundingClientRect: () => ({ width: available }),
    };
    runInNewContext(source, {
        window: {
            innerWidth,
            getComputedStyle: () => ({}),
            addEventListener: () => {},
        },
        document: {
            readyState: 'complete',
            querySelectorAll: (selector: string) =>
                selector === '.leaders-tabbed__runner-name' ? [link] : [],
            createElement: () => ({
                getContext: () => ({
                    measureText: (text: string) => ({ width: text.length * CHAR_WIDTH }),
                }),
            }),
        },
    });

    return link.textContent;
}

/** Desktop with no room: the abbreviated form stays. */
const abbreviated = (fullName: string): string => render(fullName, 1200, 0);

/** Mobile with room for `expected` only, so the abbreviated form does not fit. */
const lastNameOnly = (fullName: string, expected: string): string =>
    render(fullName, 400, expected.length * CHAR_WIDTH);

describe('name abbreviation surname particles', () => {
    it.each([
        ['Nick Van Exel', 'N. Van Exel'],
        ['Nick VAN Exel', 'N. VAN Exel'],
        ['Nick Van Exel Jr.', 'N. Van Exel Jr.'],
        ['Keith Van De Horn', 'K. Van De Horn'],
        ['John Paul Jones', 'J.P. Jones'],
        ['Michael Jordan', 'M. Jordan'],
        ['Nene', 'Nene'],
        ['John Smith Jr.', 'J. Smith Jr.'],
        ['Van Johnson', 'V. Johnson'],
    ])('abbreviates %s as %s', (fullName, expected) => {
        expect(abbreviated(fullName)).toBe(expected);
    });

    it.each([
        ['Nick Van Exel', 'Van Exel'],
        ['Nick van Exel Jr.', 'van Exel Jr.'],
        ['Michael Jordan', 'Jordan'],
        ['Van Johnson', 'Johnson'],
    ])('shortens %s to the surname %s', (fullName, expected) => {
        expect(lastNameOnly(fullName, expected)).toBe(expected);
    });
});
