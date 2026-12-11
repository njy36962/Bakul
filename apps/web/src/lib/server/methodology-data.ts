import {z} from 'zod';
import {catalogueSchema, comparisonAreas, dataStatusSchema, isoDate, storeLocationsSchema, type Catalogue, type DataStatus, type StoreLocations} from '#lib/contracts.ts';
import {malaysiaToday} from '#lib/format.ts';

export type MethodologyData = {
  districtId: string; asOf: string; today: string; status: DataStatus | null; catalogue: Catalogue | null;
  storeLocations: StoreLocations | null;
  problems: {source: string | null; coverage: string | null; locations: string | null}; invalidQuery: string | null;
};

export async function loadMethodology(fetcher: typeof fetch, origin: string, url: URL): Promise<MethodologyData> {
  const release = url.searchParams.get('release_id'); const requestedDate = url.searchParams.get('as_of');
  const data: MethodologyData = {
    districtId: url.searchParams.get('district') ?? 'pilot-district-1',
    asOf: requestedDate || malaysiaToday(),
    today: malaysiaToday(),
    status: null, catalogue: null, storeLocations: null,
    problems: {source: null, coverage: null, locations: null},
    invalidQuery: null,
  };
  const valid = /^[a-zA-Z0-9-]{1,80}$/.test(data.districtId) && (!release || z.uuid().safeParse(release).success) && (!requestedDate || isoDate.safeParse(requestedDate).success);
  if (!valid) {
    data.invalidQuery = 'Choose a valid area, comparison date and release.';
    return data;
  }
  async function request<T>(path: string, schema: z.ZodType<T>): Promise<T> {
    const response = await fetcher(new URL(path, origin), {headers: {accept: 'application/json'}, signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw new Error('Upstream unavailable');
    return schema.parse(await response.json());
  }
  let source: DataStatus;
  try {
    const statusParams = new URLSearchParams({ include_daily: 'false' });
    if (release) statusParams.set('release_id', release);
    source = await request(`/api/v1/data-status?${statusParams}`, dataStatusSchema);
    if (release && source.release_id !== release) throw new Error('Release mismatch');
  } catch {
    data.problems.source = 'Source freshness and coverage are temporarily unavailable.';
    return data;
  }
  data.status = source; data.today = source.as_of; data.asOf = requestedDate || data.today;
  const selected = comparisonAreas(data.status).find(row => row.district_id === data.districtId);
  if (data.asOf > data.today || !selected) {
    data.invalidQuery = 'Choose a state or district and today or an earlier comparison date.'; return data;
  }
  const query = new URLSearchParams({district: data.districtId, release_id: data.status.release_id});
  const [catalogue, locations] = await Promise.allSettled([
    request(`/api/v1/items?${query}&as_of=${data.asOf}`, catalogueSchema),
    request(`/api/v1/store-locations?${query}`, storeLocationsSchema),
  ]);
  if (catalogue.status === 'fulfilled' && catalogue.value.release_id === data.status.release_id && catalogue.value.as_of === data.asOf &&
    catalogue.value.rules_version === data.status.rules_version && catalogue.value.district.district_id === data.districtId &&
    catalogue.value.district.district === selected.district && catalogue.value.district.state === selected.state &&
    catalogue.value.q === '' && catalogue.value.category === null) data.catalogue = catalogue.value;
  else data.problems.coverage = 'Item coverage could not be verified for this release and date.';
  if (locations.status === 'fulfilled' && locations.value.release_id === data.status.release_id && locations.value.as_of === data.today &&
    locations.value.rules_version === data.status.rules_version && locations.value.district.district_id === data.districtId &&
    locations.value.district.district === selected.district && locations.value.district.state === selected.state) data.storeLocations = locations.value;
  else data.problems.locations = 'Reviewed-location coverage could not be verified for this release.';
  return data;
}
