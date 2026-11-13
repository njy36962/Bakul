import { describe, expect, it } from 'vitest';
import { itemMediaSchema, itemSchema } from '../../src/lib/contracts';
import { catalogueUrl, itemUrl } from '../../src/lib/format';

const image = {
  asset_id: '4b850f04-f8a4-5a18-9e89-804317f69aef', kind: 'illustrative_photo',
  alt: 'Illustrative ginger photograph', title: 'Ginger', author: 'Example photographer',
  source_url: 'https://commons.wikimedia.org/wiki/File:Ginger.jpg',
  license_name: 'CC BY-SA 4.0', license_url: 'https://creativecommons.org/licenses/by-sa/4.0/',
  changes: 'Resized and converted to WebP', variants: [
    { url: '/media/items/95/example/160.webp', width: 160, height: 120 },
    { url: 'https://cdn.example.test/items/95/320.webp', width: 320, height: 240 },
  ],
};
const item = { item_code: 95, item: 'HALIA BASAH (TUA)', unit: '1kg',
  item_group: 'Fresh', item_category: 'SAYUR-SAYURAN' };

describe('optional reviewed item media', () => {
  it('does not pin an unverified default date during outage recovery', () => {
    expect(itemUrl(1, 'pilot-district-1', 30, '')).not.toContain('as_of');
    expect(catalogueUrl({ district: 'pilot-district-1', as_of: '' })).not.toContain('as_of');
    expect(itemUrl(1, 'pilot-district-1', 30, '2026-11-05')).toContain('as_of=2026-11-05');
  });
  it('accepts local and CDN variants while retaining exact identity and credits', () => {
    const parsed = itemSchema.parse({ ...item, image });
    expect(parsed.image?.author).toBe(image.author);
    expect(parsed.unit).toBe('1kg');
    expect(parsed.image?.variants).toHaveLength(2);
  });
  it.each(['javascript:alert(1)', '//tracking.example.test/image.webp', 'http://external.test/image.webp',
    'https://user:password@external.test/image.webp'])(
    'rejects unsafe image URL %s without losing the item', (url) => {
      const value = { ...image, variants: [{ url, width: 160, height: 120 }] };
      expect(itemMediaSchema.safeParse(value).success).toBe(false);
      expect(itemSchema.parse({ ...item, image: value }).image).toBeNull();
    });
  it('rejects invalid credits or variant ordering, and supports absent media', () => {
    expect(itemMediaSchema.safeParse({ ...image, source_url: 'javascript:bad' }).success).toBe(false);
    expect(itemMediaSchema.safeParse({ ...image, variants: [...image.variants].reverse() }).success).toBe(false);
    expect(itemSchema.parse({ ...item, image: { broken: true } }).image).toBeNull();
    expect(itemSchema.parse(item).image).toBeUndefined();
  });
});
