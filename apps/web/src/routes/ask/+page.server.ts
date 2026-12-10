import { z } from 'zod';
import { apiOrigin } from '#lib/api-origin.server.ts';
import { comparisonAreas, isoDate, locationsSchema } from '#lib/contracts.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, url }) => {
  const rawDistrict = url.searchParams.get('district');
  const rawAsOf = url.searchParams.get('as_of');
  const rawRelease = url.searchParams.get('release_id');

  const districtId = rawDistrict && /^[a-zA-Z0-9-]{1,80}$/.test(rawDistrict) ? rawDistrict : null;
  const asOf = rawAsOf && isoDate.safeParse(rawAsOf).success ? rawAsOf : null;
  const releaseId = rawRelease && z.uuid().safeParse(rawRelease).success ? rawRelease : null;

  let areaLabel: string | null = null;
  let isStateArea = false;

  if (districtId) {
    try {
      const query = releaseId ? `?release_id=${releaseId}` : '';
      const response = await fetch(new URL(`/api/v1/locations${query}`, apiOrigin), {
        headers: { accept: 'application/json' },
        signal: AbortSignal.timeout(3_000),
      });
      if (response.ok) {
        const locs = locationsSchema.parse(await response.json());
        const match = comparisonAreas(locs).find((area) => area.district_id === districtId);
        if (match) {
          areaLabel = match.district;
          isStateArea = match.district_id.startsWith('state-');
        }
      }
    } catch {
      // Never block /ask if locations lookup times out.
    }
  }

  return {
    districtId,
    areaLabel,
    isStateArea,
    asOf,
    releaseId,
  };
};
