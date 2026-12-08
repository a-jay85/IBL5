import { readFileSync } from 'node:fs';
import { galleryComparerSelfTestError } from '../vr-pixel-compare';
import { galleryRenderedViewsError } from './rendered-views';

const path = process.argv[2];
if (path === undefined || path === '') {
  console.error('usage: assert-gallery.ts <vr-gallery.json>');
  process.exit(2);
}
const gallery: unknown = JSON.parse(readFileSync(path, 'utf8'));
const err = galleryRenderedViewsError(gallery);
if (err !== null) {
  console.error(`::error::${err}`);
  process.exit(1);
}
const selfTestErr = galleryComparerSelfTestError(gallery);
if (selfTestErr !== null) {
  console.error(`::error::${selfTestErr}`);
  process.exit(1);
}
console.log('renderedViewFiles present');
console.log('comparerSelfTest marker present');
