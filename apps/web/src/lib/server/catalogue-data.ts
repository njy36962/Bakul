import { z } from 'zod';
import { catalogueSchema, comparisonAreas, dataStatusSchema, isoDate, locationsSchema,
  type CatalogueScreenData } from '../contracts';
import { catalogueUrl, malaysiaToday } from '../format';

export async function loadCatalogue(
  fetcher: typeof fetch, origin: string, url: URL, { includeItems = true } = {},
): Promise<CatalogueScreenData> {
  const params = url.searchParams;
  const data: CatalogueScreenData = {
    districtId: params.get('district') ?? 'pilot-district-1',
    asOf: params.get('as_of') || malaysiaToday(), today: malaysiaToday(),
    q: (params.get('q') || '').trim(), category: (params.get('category') || '').trim(),
    cursor: params.get('cursor'), status: null, locations: null, catalogue: null,
    problem: null, invalidQuery: null, backUrl: null,
  };
  const release = params.get('release_id');
  if (!isoDate.safeParse(data.asOf).success || data.q.length > 120 || data.category.length > 100 ||
      (release !== null && !z.uuid().safeParse(release).success) ||
      (data.cursor !== null && (!data.cursor || data.cursor.length > 1024))) {
    data.invalidQuery = 'Check the search, comparison date and release, then start a new search.';
    return data;
  }
  async function request<T>(path: string, schema: z.ZodType<T>, timeout = 5000) {
    const response = await fetcher(new URL(path, origin), {
      headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(timeout),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return schema.parse(await response.json());
  }
  try {
    const statusParams = new URLSearchParams({ include_daily: 'false' });
    if (release) statusParams.set('release_id', release);
    data.status = await request(`/api/v1/data-status?${statusParams}`, dataStatusSchema);
    if (release && data.status.release_id !== release) throw new Error('Release mismatch');
    data.today = data.status.as_of;
    if (!params.get('as_of')) data.asOf = data.today;
    if (data.asOf > data.today) {
      data.invalidQuery = 'Choose today or an earlier comparison date.';
      return data;
    }
    const pinned = data.status.release_id;
    data.locations = await request(`/api/v1/locations?${new URLSearchParams({ release_id: pinned })}`, locationsSchema);
    if (data.locations.release_id !== pinned || data.locations.as_of !== data.today)
      throw new Error('Location context mismatch');
    if (!comparisonAreas(data.locations).some((place) => place.district_id === data.districtId)) {
      data.invalidQuery = 'Choose a state or district from the catalogue.';
      return data;
    }
    if (!includeItems) return data;
    const filters = { district: data.districtId, as_of: data.asOf, q: data.q,
      category: data.category, release_id: pinned };
    const query = new URLSearchParams({ district: filters.district, as_of: filters.as_of,
      release_id: pinned, ...(data.q ? { q: data.q } : {}),
      ...(data.category ? { category: data.category } : {}),
      ...(data.cursor ? { cursor: data.cursor } : {}) });
    const result = await request(`/api/v1/items?${query}`, catalogueSchema, 15_000);
    if (result.release_id !== pinned || result.as_of !== data.asOf ||
        result.district.district_id !== data.districtId || result.q !== data.q.toLowerCase() ||
        (result.category ?? '') !== data.category) throw new Error('Catalogue context mismatch');
    data.catalogue = result;
    data.backUrl = data.cursor ? catalogueUrl(filters) : null;
  } catch (error) {
    data.catalogue = null;
    data.problem = error instanceof Error && /HTTP (404|422)/.test(error.message) ?
      'This search or release is no longer available. Start a new search.' :
      'The item catalogue could not be loaded. Please try again.';
  }
  return data;
}
