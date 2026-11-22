import { describe, expect, it } from 'vitest';
import { displayItemName, languageTag, preferredLanguage } from '../../src/lib/language';

describe('shop language', () => {
  const chicken = {item_code: 1, item: 'AYAM BERSIH - STANDARD', unit: '1kg'};

  it('uses English by default and applies Malay only from a valid stored preference', () => {
    expect(preferredLanguage(undefined)).toBe('en');
    expect(preferredLanguage('wrong')).toBe('en');
    expect(languageTag(preferredLanguage('ms'))).toBe('ms-MY');
  });

  it('matches exact source name and unit before using a translation', () => {
    expect(displayItemName(chicken, 'en')).toBe('Standard chicken');
    expect(displayItemName(chicken, 'ms')).toBe(chicken.item);
    expect(displayItemName({...chicken, unit: '2kg'}, 'en')).toBe(chicken.item);
    expect(displayItemName({...chicken, item: 'AYAM BERSIH - SUPER'}, 'en')).toBe('AYAM BERSIH - SUPER');
    expect(displayItemName({...chicken, item_code: 4000}, 'en')).toBe(chicken.item);
  });
});
