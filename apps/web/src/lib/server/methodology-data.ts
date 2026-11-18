import {z} from 'zod';
import {catalogueSchema, dataStatusSchema, isoDate, storeLocationsSchema, type Catalogue, type DataStatus, type StoreLocations} from '#lib/contracts.ts';
import {modelPerformanceSchema, type ModelPerformance} from '#lib/performance-contract.ts';
import {malaysiaToday} from '#lib/format.ts';

export type MethodologyData = {
  districtId: string; asOf: string; today: string; status: DataStatus | null; catalogue: Catalogue | null;
  storeLocations: StoreLocations | null; performance: ModelPerformance | null;
  problems: {source: string | null; coverage: string | null; locations: string | null; performance: string | null}; invalidQuery: string | null;
};
export async function loadMethodology(fetcher: typeof fetch, origin: string, url: URL): Promise<MethodologyData> {
  const release = url.searchParams.get('release_id'); const requestedDate = url.searchParams.get('as_of');
  const data: MethodologyData = {districtId: url.searchParams.get('district') ?? 'pilot-district-1', asOf: requestedDate || malaysiaToday(), today: malaysiaToday(),
    status: null, catalogue: null, storeLocations: null, performance: null, problems: {source: null, coverage: null, locations: null, performance: null}, invalidQuery: null};
  const valid = /^[a-zA-Z0-9-]{1,80}$/.test(data.districtId) && (!release || z.uuid().safeParse(release).success) && (!requestedDate || isoDate.safeParse(requestedDate).success);
  if (!valid) data.invalidQuery = 'Choose a valid pilot district, comparison date and release.';
  async function request<T>(path: string, schema: z.ZodType<T>): Promise<T> {
    const response = await fetcher(new URL(path, origin), {headers: {accept: 'application/json'}, signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw new Error('Upstream unavailable');
    return schema.parse(await response.json());
  }
  const [source, performance] = await Promise.allSettled([
    valid ? request(`/api/v1/data-status${release ? `?release_id=${release}` : ''}`, dataStatusSchema) : Promise.reject(new Error('Invalid query')),
    request('/api/v1/model-performance', modelPerformanceSchema),
  ]);
  if (performance.status === 'fulfilled' && performance.value.as_of === malaysiaToday() &&
      (!performance.value.report || performance.value.report.scope.item_code === null && performance.value.report.scope.district_id === null)) data.performance = performance.value;
  else data.problems.performance = 'Evaluation results could not be loaded or verified. Recorded-price services are separate.';
  if (!valid) return data;
  if (source.status !== 'fulfilled' || release && source.value.release_id !== release) {
    data.problems.source = 'Source freshness and coverage are temporarily unavailable. The evaluation report remains independent.'; return data;
  }
  data.status = source.value; data.today = source.value.as_of; data.asOf = requestedDate || data.today;
  if (data.asOf > data.today || !data.status.districts.some(row => row.district_id === data.districtId)) {
    data.invalidQuery = 'Choose a pilot district and today or an earlier comparison date.'; return data;
  }
  const query = new URLSearchParams({district: data.districtId, release_id: data.status.release_id});
  const selected = data.status.districts.find(row => row.district_id === data.districtId)!;
  const [catalogue, locations] = await Promise.allSettled([
    request(`/api/v1/items?${query}&as_of=${data.asOf}`, catalogueSchema), request(`/api/v1/store-locations?${query}`, storeLocationsSchema),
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
