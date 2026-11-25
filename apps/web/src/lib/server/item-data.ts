import { z } from 'zod';
import { comparisonAreas, dataStatusSchema, forecastSchema, historySchema, isoDate, pricesSchema, type ItemScreenData } from '../contracts';
import { addDays, catalogueUrl, malaysiaToday } from '../format';

const pilotDistricts = [
  { district_id: 'pilot-district-1', state: 'Johor', district: 'Johor Bahru' },
  { district_id: 'pilot-district-2', state: 'Perak', district: 'Kinta' },
];

class UpstreamError extends Error {
  constructor(public status: number) { super('The price service could not supply a valid response'); }
}

async function request<T>(fetcher: typeof fetch, origin: string, path: string, schema: z.ZodType<T>) {
  const response = await fetcher(new URL(path, origin), {
    headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) throw new UpstreamError(response.status);
  return schema.parse(await response.json());
}

export async function loadItemScreen(
  fetcher: typeof fetch, origin: string, url: URL, itemCodeText: string,
): Promise<ItemScreenData> {
  const today = malaysiaToday();
  const data: ItemScreenData = {
    releaseId: url.searchParams.get('release_id'),
    itemCode: Number(itemCodeText), districtId: url.searchParams.get('district') ?? 'pilot-district-1',
    districts: pilotDistricts, days: url.searchParams.get('days') === '7' ? 7 : 30,
    asOf: today, today, status: null, prices: null, history: null, forecast: null,
    problems: { status: null, prices: null, history: null, forecast: null }, invalidQuery: null,
  };
  data.catalogueUrl = catalogueUrl({ district: data.districtId,
    as_of: url.searchParams.get('as_of') || today,
    q: url.searchParams.get('q') || '', category: url.searchParams.get('category') || '',
    release_id: data.releaseId || undefined });
  if (data.releaseId && !z.uuid().safeParse(data.releaseId).success) {
    data.invalidQuery = 'Choose a valid published release.';
    return data;
  }
  if (!/^\d+$/.test(itemCodeText) || !Number.isSafeInteger(data.itemCode) || data.itemCode < 1) {
    data.invalidQuery = 'Choose a valid catalogue item.';
    return data;
  }
  const days = url.searchParams.get('days');
  if (days !== null && !['7', '30'].includes(days)) {
    data.invalidQuery = 'Choose a 7-day or 30-day history window.';
    return data;
  }
  const requestedDate = url.searchParams.get('as_of');
  if (requestedDate && !isoDate.safeParse(requestedDate).success) {
    data.invalidQuery = 'Choose a valid comparison date.';
    return data;
  }
  try {
    data.status = await request(fetcher, origin,
      `/api/v1/data-status${data.releaseId ? `?release_id=${data.releaseId}` : ''}`, dataStatusSchema);
    if (data.releaseId && data.status.release_id !== data.releaseId) throw new Error('Release mismatch');
    data.today = data.status.as_of;
    data.asOf = requestedDate || data.today;
    data.districts = comparisonAreas(data.status);
  } catch {
    data.problems.status = 'The recorded prices cannot be loaded right now. Please try again.';
    return data;
  }
  if (!data.districts.some((district) => district.district_id === data.districtId)) {
    data.invalidQuery = 'Choose a state or district from the catalogue.';
    return data;
  }
  if (data.asOf > data.today) {
    data.invalidQuery = 'Choose today or an earlier comparison date.';
    return data;
  }
  const common = { district: data.districtId, release_id: data.status.release_id };
  const start = addDays(data.asOf, 1 - data.days);
  const results = await Promise.allSettled([
    request(fetcher, origin, `/api/v1/items/${data.itemCode}/prices?${new URLSearchParams({
      ...common, as_of: data.asOf, limit: '100',
    })}`, pricesSchema),
    request(fetcher, origin, `/api/v1/items/${data.itemCode}/history?${new URLSearchParams({
      ...common, start, end: data.asOf,
    })}`, historySchema),
    request(fetcher, origin, `/api/v1/items/${data.itemCode}/forecast?${new URLSearchParams({
      ...common, as_of: data.asOf,
    })}`, forecastSchema),
    data.releaseId ? request(fetcher, origin, '/api/v1/data-status', dataStatusSchema) : Promise.resolve(data.status),
  ]);
  const matchesContext = (result: { release_id: string; item: { item_code: number };
    district: { district_id: string } }) => result.release_id === data.status!.release_id &&
      result.item.item_code === data.itemCode && result.district.district_id === data.districtId;
  const [prices, history, forecast, active] = results;
  if (prices.status === 'fulfilled' && matchesContext(prices.value) && prices.value.as_of === data.asOf) {
    data.prices = prices.value;
  } else {
    data.problems.prices = prices.status === 'rejected' && prices.reason instanceof UpstreamError &&
      prices.reason.status === 404 ? 'This item is not available in the pilot catalogue.' :
      'Store prices could not be loaded. Please try again.';
  }
  if (history.status === 'fulfilled' && matchesContext(history.value) &&
      history.value.start === start && history.value.end === data.asOf) {
    data.history = history.value;
  } else {
    data.problems.history = 'Price history could not be loaded. Please try again.';
  }
  const identityConflict = data.prices && data.history && (data.prices.item.unit !== data.history.item.unit ||
    data.prices.item.item !== data.history.item.item);
  if (data.prices && data.history && data.prices.item.unit !== data.history.item.unit) {
    data.prices = null; data.history = null;
    data.problems.prices = data.problems.history = 'The item details are inconsistent. Please try again.';
  }
  const observedItem = data.prices?.item ?? data.history?.item;
  const selectedDistrict = data.districts.find((district) => district.district_id === data.districtId)!;
  if (forecast.status === 'fulfilled' && active.status === 'fulfilled' && matchesContext(forecast.value) &&
      forecast.value.as_of === data.asOf && forecast.value.rules_version === data.status.rules_version &&
      forecast.value.district.state === selectedDistrict.state && forecast.value.district.district === selectedDistrict.district &&
      active.value.as_of === data.today && !identityConflict &&
      (!observedItem || observedItem.item === forecast.value.item.item && observedItem.unit === forecast.value.item.unit)) {
    const expectedReason = data.asOf < data.today ? 'historical_comparison' :
      data.status.release_id !== active.value.release_id ? 'release_not_current' : 'evaluation_in_progress';
    if (forecast.value.reason === expectedReason) data.forecast = forecast.value;
  }
  if (!data.forecast) data.problems.forecast = 'The forecast status could not be loaded or verified. Recorded prices and history remain separate.';
  return data;
}
