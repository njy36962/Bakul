import {describe, expect, it} from 'vitest';
import {addLine, BASKET_KEY, readBasket, setQuantity, writeBasket} from '../../src/lib/basket-storage.ts';
import type {Item} from '../../src/lib/contracts.ts';
import {contextNavigationUrl} from '../../src/lib/format.ts';

const item: Item = {item_code: 1, item: 'Chicken', unit: '1kg', item_group: 'Fresh', item_category: 'AYAM'};
function memory() {
  const values = new Map<string, string>();
  return {getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => {values.set(key, value);}};
}
describe('browser basket storage', () => {
  it('retains comparison context across basket and catalogue navigation', () => {
    expect(contextNavigationUrl('/basket', new URLSearchParams({district:'pilot-district-2',as_of:'2026-11-11',
      release_id:'release',q:'fish',cursor:'2',days:'7'}))).toBe('/basket?district=pilot-district-2&as_of=2026-11-11&release_id=release');
    expect(contextNavigationUrl('/',new URLSearchParams())).toBe('/');
  });
  it('persists source identities and quantities without prices', () => {
    const storage = memory(); const lines = addLine([], item);
    expect(writeBasket(storage, lines)).toBeNull();
    expect(readBasket(storage).lines).toEqual(lines);
    expect(JSON.parse(storage.getItem(BASKET_KEY)!)).toEqual({version: 1, lines});
    expect(readBasket(storage).lines[0]).not.toHaveProperty('price');
  });
  it('adds exact-code quantities, preserves hundredths and caps merged quantities', () => {
    let lines = setQuantity(addLine([], item), 1, '0.01');
    expect(addLine(lines, item)[0].quantity).toBe('1.01');
    lines = setQuantity(lines, 1, '100');
    expect(() => addLine(lines, item)).toThrow('100');
    expect(() => addLine(lines, {...item, unit: '5kg'})).toThrow('changed');
  });
  it.each(['0', '-1', '1e1', '1.001', '01', '101', ' 1'])('rejects invalid draft %s', value => {
    expect(() => setQuantity(addLine([], item), 1, value)).toThrow();
  });
  it('handles corrupt, unsupported, duplicate and unavailable storage', () => {
    for (const raw of ['{', '{"version":2,"lines":[]}', JSON.stringify({version:1, lines:[...addLine([],item),...addLine([],item)]})]) {
      const storage = memory(); storage.setItem(BASKET_KEY, raw);
      expect(readBasket(storage).lines).toEqual([]);
      expect(readBasket(storage).notice).toBeTruthy();
    }
    const blocked = {getItem: () => {throw new Error('blocked');}, setItem: () => {throw new Error('quota');}};
    expect(readBasket(blocked).notice).toContain('this visit');
    expect(writeBasket(blocked, addLine([],item))).toContain('could not be saved');
  });
});
