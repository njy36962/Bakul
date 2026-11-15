import { readFileSync } from 'node:fs';
import {expect, it} from 'vitest';
import {basketComparisonSchema} from '../../src/lib/contracts.ts';

const example = () => JSON.parse(readFileSync(new URL('../fixtures/api/basket/example.json', import.meta.url), 'utf8').replace(/^\uFEFF/, ''));
it('accepts the real basket API response and rejects invented missing prices or stale dates', () => {
  const data = example();
  expect(basketComparisonSchema.safeParse(data).success).toBe(true);
  data.partial_stores[0].total = '0.00';
  expect(basketComparisonSchema.safeParse(data).success).toBe(false);
  const stale = example(); stale.complete_stores[0].lines[0].observed_on = '2000-01-01';
  expect(basketComparisonSchema.safeParse(stale).success).toBe(false);
});
