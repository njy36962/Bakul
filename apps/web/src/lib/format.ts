export function formatDate(value: string, includeYear = false, locale = 'en-MY'): string {
  return new Intl.DateTimeFormat(locale, {
    day: 'numeric', month: 'short', ...(includeYear ? { year: 'numeric' } : {}),
    timeZone: 'Asia/Kuala_Lumpur',
  }).format(new Date(`${value}T00:00:00+08:00`));
}

export function formatMoney(value: string | number, median = false): string {
  return new Intl.NumberFormat('en-MY', {
    style: 'currency', currency: 'MYR', minimumFractionDigits: 2,
    maximumFractionDigits: median ? 3 : 2,
  }).format(Number(value)).replace(/\u00a0/g, ' ');
}

export function addDays(value: string, count: number): string {
  const day = new Date(`${value}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + count);
  return day.toISOString().slice(0, 10);
}

export function malaysiaToday(): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    year: 'numeric', month: '2-digit', day: '2-digit', timeZone: 'Asia/Kuala_Lumpur',
  }).formatToParts(new Date());
  const field = (name: string) => parts.find((part) => part.type === name)!.value;
  return `${field('year')}-${field('month')}-${field('day')}`;
}

type BrowseContext = { q?: string; category?: string; release_id?: string };

export function catalogueUrl(values: BrowseContext & {
  district: string; as_of: string; cursor?: string;
}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
  return `/?${params}`;
}

export function itemUrl(itemCode: number, district: string, days: number, asOf: string,
  browse: BrowseContext = {}): string {
  const params = new URLSearchParams({ district, days: String(days) });
  if (asOf) params.set('as_of', asOf);
  for (const [key, value] of Object.entries(browse)) if (value) params.set(key, value);
  return `/items/${itemCode}?${params}`;
}

export function contextNavigationUrl(path: '/' | '/basket' | '/ask' | '/about-data', search: Pick<URLSearchParams, 'get'>): string {
  const params = new URLSearchParams();
  for (const key of ['district', 'as_of', 'release_id']) {
    const value = search.get(key);
    if (value) params.set(key, value);
  }
  return path + (params.size ? `?${params}` : '');
}
