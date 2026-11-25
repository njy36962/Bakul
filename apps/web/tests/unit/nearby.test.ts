import {readFileSync} from 'node:fs';
import {describe, expect, it} from 'vitest';
import {basketComparisonSchema, basketRequestSchema, directionsSchema, nearbyRequestSchema, storeLocationsSchema} from '../../src/lib/contracts.ts';
import {validateNearbyEcho} from '../../src/lib/server/nearby-validation.ts';

const example = () => JSON.parse(readFileSync(new URL('../fixtures/api/basket/example.json', import.meta.url), 'utf8').replace(/^\uFEFF/, ''));
const origin = {latitude: 1.5, longitude: 103.7, radius_km: 5 as const};
const maps = {google_maps: 'https://www.google.com/maps/dir/?api=1&destination=1.5,103.7',
  waze: 'https://www.waze.com/ul?ll=1.5,103.7&navigate=yes'};

describe('nearby trust boundary', () => {
  it('accepts only finite world origins and supported radii', () => {
    expect(nearbyRequestSchema.parse(origin)).toEqual(origin);
    for (const bad of [{...origin, latitude: NaN}, {...origin, longitude: Infinity}, {...origin, latitude: 91},
      {...origin, longitude: -181}, {...origin, radius_km: 4}, {...origin, extra: 1}])
      expect(nearbyRequestSchema.safeParse(bad).success).toBe(false);
    const request = {district: 'pilot-district-1', as_of: '2026-11-17', release_id: example().release_id,
      nearby: origin, items: [{item_code: 1, quantity: '1', expected_item: 'AYAM BERSIH - STANDARD', expected_unit: '1kg'}]};
    expect(basketRequestSchema.parse(request).nearby).toEqual(origin);
  });
  it('validates destination-only Google/Waze handoffs and rejects unsafe or disagreeing links', () => {
    expect(directionsSchema.safeParse(maps).success).toBe(true);
    for (const bad of [
      {...maps, google_maps: maps.google_maps.replace('www.google.com', 'google.com.evil.test')},
      {...maps, google_maps: maps.google_maps.replace('https:', 'http:')},
      {...maps, google_maps: maps.google_maps + '&origin=1.2,103.1'},
      {...maps, waze: maps.waze + '&ll=2,104'},
      {...maps, waze: maps.waze.replace('1.5,103.7', '2,104')},
      {...maps, waze: 'javascript:alert(1)'},
      {...maps, waze: maps.waze.replace('www.waze.com', 'user:secret@www.waze.com')},
    ]) expect(directionsSchema.safeParse(bad).success).toBe(false);
  });
  it('requires reviewed-location count integrity, unique premises and HTTPS source evidence', () => {
    const source = example();
    const value = {release_id: source.release_id, as_of: source.as_of, rules_version: source.rules_version,
      district: source.district, total_stores: 2, verified_count: 1, excluded_count: 1, locations: [{premise_code: 1,
        premise: 'Exact store', address: null, ...{latitude: 1.5, longitude: 103.7}, reviewed_on: '2026-11-17',
        precision: 'building', source_name: 'Official branch source', source_url: 'https://example.com/branch'}]};
    expect(storeLocationsSchema.safeParse(value).success).toBe(true);
    expect(storeLocationsSchema.safeParse({...value, verified_count: 2}).success).toBe(false);
    expect(storeLocationsSchema.safeParse({...value, locations: [...value.locations, ...value.locations], verified_count: 2, excluded_count: 0}).success).toBe(false);
    expect(storeLocationsSchema.safeParse({...value, locations: [{...value.locations[0], source_url: 'http://example.com/branch'}]}).success).toBe(false);
    expect(storeLocationsSchema.safeParse({...value, verified_count: 0, estimated_count: 1,
      locations: [{...value.locations[0], precision: 'approximate'}]}).success).toBe(true);
  });
  it('preserves old district responses but requires matching nearby echo and historical navigation restrictions', () => {
    const result = basketComparisonSchema.parse(example());
    expect(result.nearby).toBe(null);
    expect(() => validateNearbyEcho(undefined, result)).not.toThrow();
    expect(() => validateNearbyEcho(origin, result)).toThrow(/context/);
    result.nearby = {origin_latitude: 1.5, origin_longitude: 103.7, radius_km: 5, district_store_count: 3,
      verified_location_count: 2, estimated_location_count: 0, estimated_within_radius_count: 0,
      excluded_location_count: 1, within_radius_count: 1, outside_radius_count: 1,
      distance_method: 'great_circle', navigation_available: false};
    expect(() => validateNearbyEcho(origin, result, '2026-11-17')).not.toThrow();
    expect(() => validateNearbyEcho({...origin, latitude: 2}, result)).toThrow(/context/);
    expect(() => validateNearbyEcho(undefined, result)).toThrow(/context/);
    result.nearby.navigation_available = true;
    expect(() => validateNearbyEcho(origin, result, '2099-01-01')).toThrow(/Historical/);
    result.complete_stores[0].directions = {...maps, waze: 'https://bad.test'};
    expect(basketComparisonSchema.safeParse(result).success).toBe(false);
  });
  it('requires store-card distances while accepting optional navigation omitted from historical multi-store lines', () => {
    const value = example();
    const within = value.complete_count + value.partial_count + value.unavailable_count;
    value.nearby = {origin_latitude: 1.5, origin_longitude: 103.7, radius_km: 5, district_store_count: within + 2,
      verified_location_count: within + 1, excluded_location_count: 1, within_radius_count: within, outside_radius_count: 1,
      distance_method: 'great_circle', navigation_available: false};
    expect(basketComparisonSchema.safeParse(value).success).toBe(false);
    for (const store of [...value.complete_stores, ...value.partial_stores]) store.distance_km = 1;
    const parsed = basketComparisonSchema.parse(value);
    for (const line of parsed.multi_store.lines) { expect(line).not.toHaveProperty('distance_km'); expect(line).not.toHaveProperty('directions'); }
    value.nearby.within_radius_count++;
    expect(basketComparisonSchema.safeParse(value).success).toBe(false);
  });
});
