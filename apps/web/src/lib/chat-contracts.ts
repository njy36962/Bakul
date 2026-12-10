import { z } from 'zod';
import { isoDate, itemMediaSchema, retailChainSchema } from '#lib/contracts.ts';

const positiveMoney = (places: number) => z.string()
  .regex(new RegExp(`^\\d+(?:\\.\\d{1,${places}})?$`))
  .refine((value) => Number.isFinite(Number(value)) && Number(value) > 0);

const siteRelativeUrl = z.string().refine(
  (value) => value.startsWith('/') && !value.startsWith('//') && !value.includes('\\'),
  'Expected a site-relative URL',
);

export const chatLanguageSchema = z.enum(['en', 'ms']);
export type ChatLanguage = z.infer<typeof chatLanguageSchema>;

export const priceSortOrderSchema = z.enum(['lowest', 'highest', 'median']);
export type PriceSortOrder = z.infer<typeof priceSortOrderSchema>;

export const chatTurnSchema = z.object({
  role: z.enum(['user', 'assistant']),
  content: z.string().min(1).max(600),
});
export type ChatTurn = z.infer<typeof chatTurnSchema>;

export const chatSelectionSchema = z.object({
  item_code: z.number().int().positive().nullable().optional(),
  district_id: z.string().regex(/^[a-zA-Z0-9-]{1,80}$/).nullable().optional(),
  original_query: z.string().max(400).nullable().optional(),
  sort_mode: priceSortOrderSchema.nullable().optional(),
  category_query: z.string().max(120).nullable().optional(),
  compare_areas: z.array(z.string().max(100)).max(5).optional().default([]),
  scope_state: z.string().max(100).nullable().optional(),
});
export type ChatSelection = z.infer<typeof chatSelectionSchema>;

export const chatRequestSchema = z.object({
  message: z.string().max(400).default(''),
  language: chatLanguageSchema.default('en'),
  district_id: z.string().regex(/^[a-zA-Z0-9-]{1,80}$/).nullable().optional(),
  history: z.array(chatTurnSchema).max(4).default([]),
  selection: chatSelectionSchema.nullable().optional(),
  release_id: z.uuid().nullable().optional(),
  as_of: isoDate.nullable().optional(),
}).refine((body) => {
  const hasMessage = body.message.trim().length > 0;
  const hasSelection = Boolean(
    body.selection &&
      (body.selection.item_code != null ||
        body.selection.district_id != null ||
        body.selection.category_query != null),
  );
  return hasMessage || hasSelection;
}, 'Provide a question or choose an option');
export type ChatRequest = z.infer<typeof chatRequestSchema>;

export const itemChoiceSchema = z.object({
  item_code: z.number().int().positive(),
  item: z.string().min(1),
  en_name: z.string().nullable().optional().default(null),
  unit: z.string().min(1),
  item_group: z.string().nullable().optional().default(null),
  item_category: z.string().nullable().optional().default(null),
});
export type ItemChoice = z.infer<typeof itemChoiceSchema>;

export const districtChoiceSchema = z.object({
  district_id: z.string().min(1),
  state: z.string().min(1),
  district: z.string().min(1),
  is_state_area: z.boolean().optional().default(false),
});
export type DistrictChoice = z.infer<typeof districtChoiceSchema>;

export const storeOfferSummarySchema = z.object({
  premise_code: z.number().int().positive(),
  premise: z.string().min(1),
  address: z.string().nullable().optional().default(null),
  premise_type: z.string().nullable().optional().default(null),
  price: positiveMoney(2),
  observed_on: isoDate,
  age_days: z.number().int().min(0),
  chain: retailChainSchema.nullable().optional().catch(null),
});
export type StoreOfferSummary = z.infer<typeof storeOfferSummarySchema>;

export const priceCardItemSchema = z.object({
  item_code: z.number().int().positive(),
  item: z.string().min(1),
  en_name: z.string().nullable().optional().default(null),
  unit: z.string().min(1),
  item_group: z.string(),
  item_category: z.string(),
  image: itemMediaSchema.nullable().optional().catch(null),
});

export const recordedPriceCardSchema = z.object({
  status: z.enum(['available', 'no_fresh_price']),
  sort_mode: priceSortOrderSchema.optional().default('lowest'),
  release_id: z.uuid(),
  as_of: isoDate,
  max_age_days: z.number().int().min(0),
  used_default_area: z.boolean().default(false),
  item: priceCardItemSchema,
  district: districtChoiceSchema,
  lowest_price: positiveMoney(2).nullable().optional().default(null),
  median_price: positiveMoney(3).nullable().optional().default(null),
  premise: z.string().nullable().optional().default(null),
  address: z.string().nullable().optional().default(null),
  premise_type: z.string().nullable().optional().default(null),
  chain: retailChainSchema.nullable().optional().catch(null),
  observed_on: isoDate.nullable().optional().default(null),
  age_days: z.number().int().min(0).nullable().optional().default(null),
  fresh_premise_count: z.number().int().min(0).default(0),
  other_lowest_offers: z.array(storeOfferSummarySchema).default([]),
  has_older_history: z.boolean().default(false),
  latest_history_date: isoDate.nullable().optional().default(null),
  latest_history_median: positiveMoney(3).nullable().optional().default(null),
  history_observed_days: z.number().int().min(0).default(0),
  item_url: siteRelativeUrl,
  history_url: siteRelativeUrl,
});
export type RecordedPriceCard = z.infer<typeof recordedPriceCardSchema>;

export const categoryItemSummarySchema = z.object({
  item_code: z.number().int().positive(),
  item: z.string().min(1),
  en_name: z.string().nullable().optional().default(null),
  unit: z.string().min(1),
  status: z.enum(['available', 'unavailable']),
  lowest_price: positiveMoney(2).nullable().optional().default(null),
  fresh_premise_count: z.number().int().min(0).default(0),
  last_observed_on: isoDate.nullable().optional().default(null),
  image: itemMediaSchema.nullable().optional().catch(null),
  item_url: siteRelativeUrl,
});
export type CategoryItemSummary = z.infer<typeof categoryItemSummarySchema>;

export const categoryListCardSchema = z.object({
  category_code: z.string().min(1),
  category_en: z.string().min(1),
  district: districtChoiceSchema,
  release_id: z.uuid(),
  as_of: isoDate,
  max_age_days: z.number().int().min(0),
  used_default_area: z.boolean().default(false),
  sort_mode: z.enum(['lowest', 'highest', 'name']).default('lowest'),
  total_items: z.number().int().min(0),
  available_count: z.number().int().min(0),
  items: z.array(categoryItemSummarySchema).default([]),
  browse_url: siteRelativeUrl,
});
export type CategoryListCard = z.infer<typeof categoryListCardSchema>;

export const areaComparisonRowSchema = z.object({
  district: districtChoiceSchema,
  status: z.enum(['available', 'no_fresh_price']),
  price: positiveMoney(2).nullable().optional().default(null),
  premise: z.string().nullable().optional().default(null),
  observed_on: isoDate.nullable().optional().default(null),
  fresh_premise_count: z.number().int().min(0).default(0),
  item_url: siteRelativeUrl,
});
export type AreaComparisonRow = z.infer<typeof areaComparisonRowSchema>;

export const areaComparisonCardSchema = z.object({
  item: priceCardItemSchema,
  sort_mode: z.enum(['lowest', 'highest']).default('lowest'),
  scope_label: z.string().min(1),
  release_id: z.uuid(),
  as_of: isoDate,
  max_age_days: z.number().int().min(0),
  best_district_id: z.string().nullable().optional().default(null),
  rows: z.array(areaComparisonRowSchema).default([]),
});
export type AreaComparisonCard = z.infer<typeof areaComparisonCardSchema>;

export const chatCitationSchema = z.object({
  id: z.string().regex(/^S\d+$/),
  doc_id: z.string().min(1),
  section_id: z.string().min(1),
  title: z.string().min(1),
  heading: z.string().min(1),
  public_url: siteRelativeUrl,
  excerpt: z.string(),
  score: z.number(),
});
export type ChatCitation = z.infer<typeof chatCitationSchema>;

export const chatClarificationSchema = z.object({
  kind: z.enum(['clarify_item', 'clarify_location', 'item_not_found']),
  resolved_item: itemChoiceSchema.nullable().optional().default(null),
  resolved_district: districtChoiceSchema.nullable().optional().default(null),
  item_candidates: z.array(itemChoiceSchema).default([]),
  location_candidates: z.array(districtChoiceSchema).default([]),
  browse_url: siteRelativeUrl.default('/'),
  sort_mode: priceSortOrderSchema.nullable().optional().default(null),
  category_query: z.string().nullable().optional().default(null),
  compare_areas: z.array(z.string()).default([]),
  scope_state: z.string().nullable().optional().default(null),
});
export type ChatClarification = z.infer<typeof chatClarificationSchema>;

export const chatMetaSchema = z.object({
  release_id: z.uuid().nullable().optional().default(null),
  as_of: isoDate.nullable().optional().default(null),
  retrieval_method: z.string().nullable().optional().default(null),
  model: z.string().nullable().optional().default(null),
  latency_ms: z.number().min(0),
});

export const chatResponseSchema = z.object({
  kind: z.enum([
    'cited_answer',
    'price_result',
    'category_list',
    'area_comparison',
    'clarification',
    'greeting',
    'out_of_scope',
    'unavailable',
  ]),
  reply_language: chatLanguageSchema.optional().default('en'),
  reason: z.string().nullable().optional().default(null),
  answer: z.string(),
  citations: z.array(chatCitationSchema).default([]),
  price_card: recordedPriceCardSchema.nullable().optional().default(null),
  category_card: categoryListCardSchema.nullable().optional().default(null),
  comparison_card: areaComparisonCardSchema.nullable().optional().default(null),
  clarification: chatClarificationSchema.nullable().optional().default(null),
  meta: chatMetaSchema,
});
export type ChatResponse = z.infer<typeof chatResponseSchema>;

export type InlineToken =
  | { type: 'text'; value: string }
  | { type: 'bold'; value: string }
  | { type: 'italic'; value: string }
  | { type: 'code'; value: string };

export type AnswerBlock =
  | { type: 'paragraph'; tokens: InlineToken[] }
  | { type: 'list'; ordered: boolean; items: InlineToken[][] };

/** Strip internal [S#] citation markers and tidy spacing before punctuation. */
export function stripCitationMarkers(answer: string): string {
  return answer
    .replace(/\s*\[S\d+(?:\s*,\s*S\d+)*\]/g, '')
    .replace(/[ \t]+([.,;:!?])/g, '$1')
    .replace(/[ \t]{2,}/g, ' ')
    .trim();
}

/** Parse inline **bold**, *italic*, and `code` spans safely without innerHTML. */
export function parseInlineMarkdown(text: string): InlineToken[] {
  const tokens: InlineToken[] = [];
  const pattern = /(\*\*([^*\n]+)\*\*|`([^`\n]+)`|\*([^*\n]+)\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({ type: 'text', value: text.slice(lastIndex, match.index) });
    }
    if (match[2] !== undefined) {
      tokens.push({ type: 'bold', value: match[2] });
    } else if (match[3] !== undefined) {
      tokens.push({ type: 'code', value: match[3] });
    } else if (match[4] !== undefined) {
      tokens.push({ type: 'italic', value: match[4] });
    }
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    tokens.push({ type: 'text', value: text.slice(lastIndex) });
  }
  return tokens;
}

/** Parse a model answer into paragraphs and ordered/unordered lists with safe inline formatting. */
export function parseAnswerBlocks(answer: string): AnswerBlock[] {
  const cleaned = stripCitationMarkers(answer);
  if (!cleaned) return [];
  const lines = cleaned.split(/\r?\n/);
  const blocks: AnswerBlock[] = [];
  let paragraphLines: string[] = [];
  let activeList: { ordered: boolean; items: InlineToken[][] } | null = null;

  const flushParagraph = () => {
    if (paragraphLines.length === 0) return;
    blocks.push({ type: 'paragraph', tokens: parseInlineMarkdown(paragraphLines.join(' ')) });
    paragraphLines = [];
  };

  const flushList = () => {
    if (!activeList) return;
    blocks.push({ type: 'list', ordered: activeList.ordered, items: activeList.items });
    activeList = null;
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushParagraph();
      flushList();
      continue;
    }
    const orderedMatch = line.match(/^\d+[.)]\s+(.+)$/);
    const bulletMatch = line.match(/^[-*•]\s+(.+)$/);
    if (orderedMatch || bulletMatch) {
      flushParagraph();
      const ordered = Boolean(orderedMatch);
      const itemText = (orderedMatch ? orderedMatch[1] : bulletMatch![1]).trim();
      if (!activeList || activeList.ordered !== ordered) {
        flushList();
        activeList = { ordered, items: [] };
      }
      activeList.items.push(parseInlineMarkdown(itemText));
    } else {
      flushList();
      paragraphLines.push(line);
    }
  }

  flushParagraph();
  flushList();
  return blocks;
}

export type AnswerSegment =
  | { type: 'text'; value: string }
  | { type: 'citation'; id: string; index: number; citation: ChatCitation };

/** Split an answer string into plain text and verified [S#] citation pills without innerHTML. */
export function parseCitationSegments(answer: string, citations: ChatCitation[]): AnswerSegment[] {
  const byId = new Map(citations.map((entry, idx) => [entry.id, { citation: entry, index: idx + 1 }]));
  const segments: AnswerSegment[] = [];
  const regex = /\[(S\d+)\]/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(answer)) !== null) {
    const start = match.index;
    const id = match[1];
    const hit = byId.get(id);
    if (!hit) continue;
    if (start > lastIndex) {
      segments.push({ type: 'text', value: answer.slice(lastIndex, start) });
    }
    segments.push({ type: 'citation', id, index: hit.index, citation: hit.citation });
    lastIndex = start + match[0].length;
  }
  if (lastIndex < answer.length) {
    segments.push({ type: 'text', value: answer.slice(lastIndex) });
  }
  return segments;
}
