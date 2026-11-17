import type { BasketComparison, NearbyRequest } from '#lib/contracts.ts';
import { malaysiaToday } from '#lib/format.ts';

export function validateNearbyEcho(requested: NearbyRequest | undefined, result: BasketComparison, today = malaysiaToday()): void {
  const actual = result.nearby;
  if (requested ? !actual || actual.origin_latitude !== requested.latitude ||
    actual.origin_longitude !== requested.longitude || actual.radius_km !== requested.radius_km : actual !== null)
    throw new Error('Nearby comparison context mismatch');
  if (actual?.navigation_available && result.as_of !== today)
    throw new Error('Historical comparisons cannot offer directions');
}
