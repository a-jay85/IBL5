// Single owner of the pngjs + pixelmatch comparison the VR gate trusts
// (ADR-0062 Update 2026-12-06). Every pixelmatch call in the VR stack goes
// through countChangedPixels, so comparerSelfTest measures the code the gallery uses.
import pixelmatch from 'pixelmatch';
import { PNG } from 'pngjs';

type PmArgs = Parameters<typeof pixelmatch>;
export type CountChangedPixels = (
  a: PmArgs[0], b: PmArgs[1], out: PmArgs[2], width: number, height: number, options?: PmArgs[5],
) => number;

export const countChangedPixels: CountChangedPixels = (a, b, out, width, height, options) => {
  return pixelmatch(a, b, out, width, height, options);
};

export const COMPARER_SELFTEST_FIELD = 'comparerSelfTest';
export const COMPARER_SELFTEST_PASS = 'pass';

const SIDE = 16;
const BLOCK = 4;
export const PLANTED_PIXELS = BLOCK * BLOCK;

function solidGrey(): PNG {
  const png = new PNG({ width: SIDE, height: SIDE });
  for (let i = 0; i < png.data.length; i += 4) { png.data[i] = 128; png.data[i + 1] = 128; png.data[i + 2] = 128; png.data[i + 3] = 255; }
  return png;
}
function plantBlock(base: PNG): PNG {
  const png = new PNG({ width: SIDE, height: SIDE });
  base.data.copy(png.data);
  for (let y = 6; y < 6 + BLOCK; y++) for (let x = 6; x < 6 + BLOCK; x++) {
    const i = (y * SIDE + x) * 4; png.data[i] = 255; png.data[i + 1] = 0; png.data[i + 2] = 0; png.data[i + 3] = 255;
  }
  return png;
}
const pngRoundTrip = (png: PNG): PNG => PNG.sync.read(PNG.sync.write(png));

export interface SelfTestDeps { compare?: CountChangedPixels; roundTrip?: (png: PNG) => PNG }

/** null when the comparer still catches a planted change at `threshold`; otherwise the failed check. */
export function comparerSelfTest(threshold: number, deps: SelfTestDeps = {}): string | null {
  const compare = deps.compare ?? countChangedPixels;
  const roundTrip = deps.roundTrip ?? pngRoundTrip;
  const run = (a: PNG, b: PNG): number => compare(a.data, b.data, undefined, SIDE, SIDE, { threshold });
  const base = solidGrey();
  const planted = plantBlock(base);
  const same = run(base, solidGrey());
  if (same !== 0) {
    return `identical images: ${same} changed pixels, want 0`;
  }
  const hit = run(base, planted);
  if (hit !== PLANTED_PIXELS) {
    return `planted block: ${hit} changed pixels, want ${PLANTED_PIXELS}`;
  }
  const decoded = roundTrip(planted);
  if (Buffer.compare(decoded.data, planted.data) !== 0) {
    return 'pngjs round trip changed the pixel data';
  }
  const decodedHit = run(roundTrip(base), decoded);
  if (decodedHit !== PLANTED_PIXELS) {
    return `decoded pair: ${decodedHit} changed pixels, want ${PLANTED_PIXELS}`;
  }
  return null;
}

/** null when a parsed gallery carries the passing self-test marker. */
export function galleryComparerSelfTestError(gallery: unknown): string | null {
  const marker = (gallery as Record<string, unknown> | null)?.[COMPARER_SELFTEST_FIELD];
  if (marker !== COMPARER_SELFTEST_PASS) {
    return `${COMPARER_SELFTEST_FIELD} is ${JSON.stringify(marker)}, want "${COMPARER_SELFTEST_PASS}"`;
  }
  return null;
}
