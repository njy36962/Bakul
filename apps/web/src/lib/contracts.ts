import { z } from 'zod';

export const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/).refine((value) => {
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}, 'Expected a real calendar date');

const money = (places: number) => z.string()
  .regex(new RegExp(`^\\d+(?:\\.\\d{1,${places}})?$`))
  .refine((value) => Number.isFinite(Number(value)) && Number(value) > 0);

const context = z.object({
  release_id: z.uuid(), as_of: isoDate, rules_version: z.string().min(1),
});

const publicImageUrl = z.string().refine((value) => {
  if (value.startsWith('/') && !value.startsWith('//')) return !value.includes('\\');
  try { const url = new URL(value); return url.protocol === 'https:' && !url.username && !url.password; }
  catch { return false; }
}, 'Expected a local media path or public HTTPS URL');
const creditUrl = z.url().refine((value) => {
  const url = new URL(value); return url.protocol === 'https:' && !url.username && !url.password;
});
export const itemMediaSchema = z.object({
  asset_id: z.uuid(), kind: z.enum(['illustrative_photo', 'official_product_photo']),
  alt: z.string().min(1), title: z.string().min(1), author: z.string().min(1),
  source_url: creditUrl, license_name: z.string().min(1), license_url: creditUrl,
  changes: z.string().min(1), variants: z.array(z.object({
    url: publicImageUrl, width: z.number().int().positive(), height: z.number().int().positive(),
  })).min(1).max(3),
}).refine((value) => value.variants.every((variant, index) =>
  index === 0 || variant.width > value.variants[index - 1].width), 'Variants must have ascending widths');
export type ItemMedia = z.infer<typeof itemMediaSchema>;

export const chainLogoSchema = z.object({...itemMediaSchema.shape,
  kind:z.literal('retail_chain_logo'), trademark_notice:z.string().min(1),
}).refine(value=>value.variants.every((variant,index)=>index===0||variant.width>value.variants[index-1].width),
  'Logo variants must have ascending widths');
export const retailChainSchema = z.object({
  chain_id:z.string().regex(/^[a-z0-9-]{1,80}$/),chain_name:z.string().min(1),
  logo:chainLogoSchema.nullable().catch(null),
});
export type ChainLogo = z.infer<typeof chainLogoSchema>;
export type RetailChain = z.infer<typeof retailChainSchema>;

export const itemSchema = z.object({
  item_code: z.number().int().positive(), item: z.string().min(1), unit: z.string().min(1),
  item_group: z.string(), item_category: z.string(),
  image: itemMediaSchema.nullable().optional().catch(null),
  quantity_rule: z.object({min: z.string(), max: z.string(), step: z.enum(['1', '0.01']), reviewed: z.boolean()}).optional(),
});
export const basketItemsSchema = z.object({
  release_id: z.uuid(),
  items: z.array(itemSchema.extend({ quantity_rule: itemSchema.shape.quantity_rule.unwrap() })).max(50),
});
export const districtSchema = z.object({
  district_id: z.string().min(1), state: z.string().min(1), district: z.string().min(1),
});

const itemContext = context.extend({
  item: itemSchema, district: districtSchema,
  status: z.enum(['available', 'unavailable']), reason: z.string().nullable(),
});

export const storePriceSchema = z.object({
  premise_code: z.number().int().positive(), premise: z.string().min(1),
  address: z.string().nullable(), premise_type: z.string().nullable(),
  price: money(2), observed_on: isoDate, age_days: z.number().int().min(0).max(3),
  chain: retailChainSchema.nullable().optional().catch(null),
});

export const pricesSchema = itemContext.extend({
  max_age_days: z.number().int().min(0).max(3), total: z.number().int().min(0),
  limit: z.number().int().min(1).max(100), offset: z.number().int().min(0),
  prices: z.array(storePriceSchema),
}).superRefine((value, ctx) => {
  if (value.total < value.prices.length || (value.status === 'available') !== (value.total > 0)) {
    ctx.addIssue({ code: 'custom', message: 'Inconsistent store coverage' });
  }
  for (const price of value.prices) {
    const age = Math.round((Date.parse(value.as_of) - Date.parse(price.observed_on)) / 86_400_000);
    if (age !== price.age_days || age < 0 || age > value.max_age_days) {
      ctx.addIssue({ code: 'custom', message: 'Invalid observation freshness' });
    }
  }
});

export const historyPointSchema = z.object({
  date: isoDate, median_price: money(3).nullable(), premise_count: z.number().int().min(0),
}).refine((point) => (point.median_price === null) === (point.premise_count === 0),
  'Missing prices must have zero contributing premises');

export const historySchema = itemContext.extend({
  series_kind: z.literal('observed_median'), start: isoDate, end: isoDate,
  observed_days: z.number().int().min(0), missing_days: z.number().int().min(0),
  points: z.array(historyPointSchema),
}).superRefine((value, ctx) => {
  const expected = Math.round((Date.parse(value.end) - Date.parse(value.start)) / 86_400_000) + 1;
  const observed = value.points.filter((point) => point.median_price !== null).length;
  if (expected < 1 || value.points.length !== expected || value.observed_days !== observed ||
      value.missing_days !== expected - observed) {
    ctx.addIssue({ code: 'custom', message: 'Inconsistent history coverage' });
  }
  value.points.forEach((point, index) => {
    if (Date.parse(point.date) !== Date.parse(value.start) + index * 86_400_000) {
      ctx.addIssue({ code: 'custom', message: 'History must preserve every calendar day in order' });
    }
  });
});

export const dataStatusSchema = context.extend({
  status: z.enum(['available', 'stale']), min_observed_on: isoDate, max_observed_on: isoDate,
  source_age_days: z.number().int().min(0), max_age_days: z.number().int().min(0).max(3),
  published_at: z.string(), row_count: z.number().int().positive(),
  last_successful_job_at: z.iso.datetime({offset: true}).nullable().optional(),
  pilot_quarantined: z.number().int().min(0), unresolved_item_rows: z.number().int().min(0),
  forecast_enabled: z.literal(false), districts: z.array(districtSchema).min(1),
  state_areas: z.array(districtSchema).optional(),
});

export type Item = z.infer<typeof itemSchema>;
export type District = z.infer<typeof districtSchema>;
export type StorePrice = z.infer<typeof storePriceSchema>;
export type Prices = z.infer<typeof pricesSchema>;
export type History = z.infer<typeof historySchema>;
export type HistoryPoint = z.infer<typeof historyPointSchema>;
export type DataStatus = z.infer<typeof dataStatusSchema>;

export const forecastSchema = context.extend({
  item: itemSchema.strict(), district: districtSchema.strict(),
  status: z.literal('unavailable'),
  reason: z.enum(['evaluation_in_progress', 'historical_comparison', 'release_not_current']),
  forecast_enabled: z.literal(false), series_kind: z.literal('fixed_store_panel_median'), forecast: z.null(),
}).strict();
export type Forecast = z.infer<typeof forecastSchema>;

export type ItemScreenData = {
  catalogueUrl?: string;
  releaseId?: string | null;
  itemCode: number;
  districtId: string;
  districts: District[];
  days: 7 | 30;
  asOf: string;
  today: string;
  status: DataStatus | null;
  prices: Prices | null;
  history: History | null;
  forecast: Forecast | null;
  problems: { status: string | null; prices: string | null; history: string | null; forecast: string | null };
  invalidQuery: string | null;
};

export const locationsSchema = context.extend({
  states: z.array(z.string()), districts: z.array(districtSchema).min(1),
  state_areas: z.array(districtSchema).optional(),
});

export function comparisonAreas(source: Pick<DataStatus, 'districts' | 'state_areas'> | null): District[] {
  return source ? [...source.districts, ...(source.state_areas ?? [])] : [];
}

export const isStateArea = (id: string) => id.startsWith('state-');
export const catalogueItemSchema = itemSchema.extend({
  lowest_price: money(2).nullable(), fresh_premise_count: z.number().int().nonnegative(),
  last_observed_on: isoDate.nullable(), status: z.enum(['available', 'unavailable']),
}).refine((item) => (item.fresh_premise_count > 0) === (item.lowest_price !== null) &&
  (item.status === 'available') === (item.fresh_premise_count > 0), 'Inconsistent item availability');
export const catalogueSchema = context.extend({
  district: districtSchema, max_age_days: z.number().int().min(0).max(3),
  q: z.string().max(120), category: z.string().nullable(),
  total: z.number().int().nonnegative(), limit: z.number().int().min(1).max(100),
  next_cursor: z.string().max(1024).nullable(),
  categories: z.array(z.object({
    category: z.string(), total: z.number().int().nonnegative(), item_group: z.string().nullish(),
  })),
  items: z.array(catalogueItemSchema),
}).superRefine((value, ctx) => {
  const codes = value.items.map((item) => item.item_code);
  if (value.items.length > value.limit || value.items.length > value.total ||
      codes.some((code, index) => index > 0 && code <= codes[index - 1])) {
    ctx.addIssue({ code: 'custom', message: 'Inconsistent catalogue pagination' });
  }
  for (const item of value.items) {
    const age = item.last_observed_on === null ? null :
      Math.round((Date.parse(value.as_of) - Date.parse(item.last_observed_on)) / 86_400_000);
    if ((age !== null && age < 0) ||
        (item.status === 'available' && (age === null || age > value.max_age_days))) {
      ctx.addIssue({ code: 'custom', message: 'Invalid catalogue freshness' });
    }
  }
});
export type Locations = z.infer<typeof locationsSchema>;
export type CatalogueItem = z.infer<typeof catalogueItemSchema>;
export type Catalogue = z.infer<typeof catalogueSchema>;
export type CatalogueScreenData = {
  districtId: string; asOf: string; today: string; q: string; category: string;
  cursor: string | null; status: DataStatus | null; locations: Locations | null;
  catalogue: Catalogue | null; problem: string | null; invalidQuery: string | null;
  backUrl: string | null;
};

const basketPriceLine = z.object({
  item_code: z.number().int().positive(), unit_price: money(2).nullable(),
  line_total: z.string().regex(/^\d+\.\d{2}$/).nullable(), observed_on: isoDate.nullable(),
  age_days: z.number().int().min(0).max(3).nullable(),
});
const latitude = z.number().finite().min(-90).max(90);
const longitude = z.number().finite().min(-180).max(180);
export const nearbyRequestSchema = z.object({
  latitude, longitude, radius_km: z.union([z.literal(3), z.literal(5), z.literal(10)]),
}).strict();
export type NearbyRequest = z.infer<typeof nearbyRequestSchema>;

function directionDestination(value: string, kind: 'google_maps' | 'waze'): number[] | null {
  try {
    const url = new URL(value);
    const google = kind === 'google_maps';
    if (url.protocol !== 'https:' || url.username || url.password || url.port || url.hash ||
      !((google ? ['www.google.com', 'google.com'] : ['www.waze.com', 'waze.com']).includes(url.hostname)) ||
      url.pathname !== (google ? '/maps/dir/' : '/ul') ||
      url.searchParams.get(google ? 'api' : 'navigate') !== (google ? '1' : 'yes')) return null;
    const allowed = google ? ['api', 'destination'] : ['ll', 'navigate'];
    if ([...url.searchParams.keys()].some((key) => !allowed.includes(key)) ||
        allowed.some((key) => url.searchParams.getAll(key).length !== 1)) return null;
    const target = url.searchParams.get(google ? 'destination' : 'll') ?? '';
    if (!/^-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?$/.test(target)) return null;
    const [lat, lon] = target.split(',').map(Number);
    return latitude.safeParse(lat).success && longitude.safeParse(lon).success ? [lat, lon] : null;
  } catch { return null; }
}
export const directionsSchema = z.object({google_maps: z.string(), waze: z.string()}).strict().refine((value) => {
  const google = directionDestination(value.google_maps, 'google_maps');
  const waze = directionDestination(value.waze, 'waze');
  return google !== null && waze !== null && google[0] === waze[0] && google[1] === waze[1];
}, 'Expected matching, destination-only Google Maps and Waze links');
export const storeLocationsSchema = context.extend({
  district: districtSchema, total_stores: z.number().int().nonnegative(),
  verified_count: z.number().int().nonnegative(), excluded_count: z.number().int().nonnegative(),
  estimated_count: z.number().int().nonnegative().default(0),
  locations: z.array(z.object({
    premise_code: z.number().int().positive(), premise: z.string().min(1), address: z.string().nullable(),
    latitude, longitude, reviewed_on: isoDate, precision: z.enum(['building', 'entrance', 'approximate']),
    source_name: z.string().min(1), source_url: creditUrl,
  })),
}).refine((value) => value.estimated_count === value.locations.filter(location => location.precision === 'approximate').length &&
  value.verified_count + value.estimated_count === value.locations.length &&
  value.total_stores === value.locations.length + value.excluded_count &&
  new Set(value.locations.map((location) => location.premise_code)).size === value.locations.length,
  'Inconsistent reviewed-store coverage');
export type StoreLocations = z.infer<typeof storeLocationsSchema>;
const nearbyCoverageSchema = z.object({
  origin_latitude: latitude, origin_longitude: longitude,
  radius_km: nearbyRequestSchema.shape.radius_km,
  district_store_count: z.number().int().nonnegative(), verified_location_count: z.number().int().nonnegative(),
  estimated_location_count: z.number().int().nonnegative().default(0),
  estimated_within_radius_count: z.number().int().nonnegative().default(0),
  excluded_location_count: z.number().int().nonnegative(), within_radius_count: z.number().int().nonnegative(),
  outside_radius_count: z.number().int().nonnegative(), distance_method: z.literal('great_circle'),
  navigation_available: z.boolean(),
}).refine((value) => value.district_store_count === value.verified_location_count + value.estimated_location_count + value.excluded_location_count &&
  value.verified_location_count + value.estimated_location_count === value.within_radius_count + value.outside_radius_count &&
  value.estimated_within_radius_count <= Math.min(value.estimated_location_count, value.within_radius_count),
  'Inconsistent nearby coverage');
const navigationFields = {
  distance_km: z.number().finite().min(0).max(21_000).nullable().optional().default(null),
  estimated_location: z.boolean().default(false),
  directions: directionsSchema.nullable().optional().default(null),
};
const basketSummary = z.object({
  covered_count: z.number().int().nonnegative(), missing_item_codes: z.array(z.number().int().positive()),
  total: z.string().regex(/^\d+\.\d{2}$/).nullable(), subtotal: z.string().regex(/^\d+\.\d{2}$/).nullable(),
  lines: z.array(basketPriceLine),
});
const basketStore = basketSummary.extend({
  ...navigationFields,
  premise_code: z.number().int().positive(), premise: z.string().min(1), address: z.string().nullable(),
  premise_type: z.string().nullable(), rank: z.number().int().positive().nullable(),
  chain: retailChainSchema.nullable().optional().catch(null),
});
export const basketRequestSchema = z.object({
  nearby: nearbyRequestSchema.optional(),
  district: z.string().regex(/^[a-zA-Z0-9-]{1,80}$/), as_of: isoDate, release_id: z.uuid(),
  limit: z.number().int().min(1).max(100).default(25),
  items: z.array(z.object({
    item_code: z.number().int().positive().max(Number.MAX_SAFE_INTEGER),
    quantity: z.string().max(6).regex(/^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,2})?$/),
    expected_item: z.string().min(1).max(500), expected_unit: z.string().min(1).max(100),
  }).strict()).min(1).max(200),
}).strict();
export const basketComparisonSchema = context.extend({
  nearby: nearbyCoverageSchema.nullable().optional().default(null),
  basket_rules_version: z.string().min(1), district: districtSchema,
  max_age_days: z.number().int().min(0).max(3), status: z.enum(['available', 'partial', 'unavailable']),
  items: z.array(z.object({item: itemSchema, quantity: z.string()})).min(1).max(50),
  complete_stores: z.array(basketStore).max(100), partial_stores: z.array(basketStore).max(100),
  complete_count: z.number().int().nonnegative(), partial_count: z.number().int().nonnegative(),
  unavailable_count: z.number().int().nonnegative(), limit: z.number().int().min(1).max(100),
  has_more_complete: z.boolean(), has_more_partial: z.boolean(),
  multi_store: basketSummary.extend({
    status: z.enum(['complete', 'partial', 'unavailable']), store_count: z.number().int().nonnegative(),
    lines: z.array(basketPriceLine.extend({premise_code: z.number().int().positive().nullable(), premise: z.string().nullable(),
      chain: retailChainSchema.nullable().optional().catch(null)})),
  }),
}).superRefine((value, ctx) => {
  const codes = value.items.map(line => line.item.item_code);
  if (new Set(codes).size !== codes.length) ctx.addIssue({code: 'custom', message: 'Duplicate basket identities'});
  const destinations = [...value.complete_stores, ...value.partial_stores];
  if (destinations.some((store) => (!value.nearby && (store.distance_km !== null || store.directions !== null)) ||
      (value.nearby && store.distance_km !== null && store.distance_km > value.nearby.radius_km) ||
      (store.estimated_location && (!value.nearby || store.distance_km === null || store.directions !== null)) ||
      (store.directions !== null && (!value.nearby?.navigation_available || store.distance_km === null))))
    ctx.addIssue({code: 'custom', message: 'Invalid nearby navigation context'});
  if (value.nearby && (value.complete_count + value.partial_count + value.unavailable_count !== value.nearby.within_radius_count ||
      [...value.complete_stores, ...value.partial_stores].some((store) => store.distance_km === null)))
    ctx.addIssue({code: 'custom', message: 'Nearby estimates must preserve reviewed-store coverage and distances'});
  for (const store of [...value.complete_stores, ...value.partial_stores, value.multi_store]) {
    const known = store.lines.filter(line => line.unit_price !== null);
    const missing = store.lines.filter(line => line.unit_price === null).map(line => line.item_code);
    if (store.lines.length !== codes.length || store.lines.some((line, index) => line.item_code !== codes[index]) ||
        store.covered_count !== known.length || JSON.stringify(missing) !== JSON.stringify(store.missing_item_codes) ||
        (store.total !== null) !== (missing.length === 0) || (store.subtotal !== null) !== (known.length > 0)) {
      ctx.addIssue({code: 'custom', message: 'Inconsistent basket coverage'});
    }
    for (const line of store.lines) {
      const present = line.unit_price !== null;
      if (present !== (line.line_total !== null && line.observed_on !== null && line.age_days !== null) ||
          (!present && (line.line_total !== null || line.observed_on !== null || line.age_days !== null)))
        ctx.addIssue({code: 'custom', message: 'Missing observations must remain unknown'});
      if (line.observed_on !== null && (Math.round((Date.parse(value.as_of) - Date.parse(line.observed_on)) / 86_400_000) !== line.age_days || line.age_days! > value.max_age_days))
        ctx.addIssue({code: 'custom', message: 'Invalid basket freshness'});
    }
  }
  if (value.complete_stores.some(store => store.total === null || store.rank === null) ||
      value.partial_stores.some(store => store.total !== null || store.rank !== null))
    ctx.addIssue({code: 'custom', message: 'Partial baskets cannot enter complete rankings'});
  if (value.complete_count < value.complete_stores.length || value.partial_count < value.partial_stores.length ||
      value.has_more_complete !== (value.complete_count > value.complete_stores.length) ||
      value.has_more_partial !== (value.partial_count > value.partial_stores.length) ||
      value.status !== (value.complete_count > 0 ? 'available' : value.partial_count > 0 ? 'partial' : 'unavailable'))
    ctx.addIssue({code: 'custom', message: 'Inconsistent comparison result groups'});
});
export type BasketComparison = z.infer<typeof basketComparisonSchema>;
export type BasketStore = z.infer<typeof basketStore>;
