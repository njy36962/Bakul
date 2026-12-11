import { describe, expect, it } from 'vitest';
import {
  chatRequestSchema,
  chatResponseSchema,
  parseAnswerBlocks,
  parseCitationSegments,
  stripCitationMarkers,
  type ChatCitation,
} from '#lib/chat-contracts.ts';

describe('chat contracts', () => {
  it('validates non-empty message or clarification selection and rejects empty/oversized payloads', () => {
    expect(chatRequestSchema.parse({ message: 'How fresh are prices?' }).language).toBe('en');
    expect(
      chatRequestSchema.parse({ message: '', selection: { item_code: 1, district_id: 'pilot-district-1' } })
        .selection?.item_code,
    ).toBe(1);

    expect(() => chatRequestSchema.parse({ message: '   ' })).toThrow();
    expect(() => chatRequestSchema.parse({ message: 'x'.repeat(401) })).toThrow();
    expect(() =>
      chatRequestSchema.parse({
        message: 'hi',
        history: Array.from({ length: 5 }, () => ({ role: 'user', content: 'turn' })),
      }),
    ).toThrow();
  });

  it('rejects external or protocol-relative citation and item URLs', () => {
    expect(() =>
      chatResponseSchema.parse({
        kind: 'cited_answer',
        answer: 'Test [S1].',
        citations: [
          {
            id: 'S1',
            doc_id: 'doc',
            section_id: 'doc#sec',
            title: 'Title',
            heading: 'Heading',
            public_url: 'https://evil.example/phish',
            excerpt: 'Excerpt',
            score: 0.9,
          },
        ],
        meta: { latency_ms: 12 },
      }),
    ).toThrow();
  });

  it('splits verified [S#] citation markers safely while leaving unverified text literal', () => {
    const citations: ChatCitation[] = [
      {
        id: 'S1',
        doc_id: 'price-comparisons-en',
        section_id: 'price-comparisons-en#freshness',
        title: 'Price comparisons',
        heading: 'Seven-day freshness rule',
        public_url: '/about-data#comparison-heading',
        excerpt: 'Only observations within seven calendar days enter comparisons.',
        score: 0.98,
      },
      {
        id: 'S2',
        doc_id: 'baskets-en',
        section_id: 'baskets-en#partial',
        title: 'Baskets',
        heading: 'Partial subtotals',
        public_url: '/basket',
        excerpt: 'Missing prices remain unknown.',
        score: 0.87,
      },
    ];

    const segs = parseCitationSegments('Freshness is 7 days [S1]. Missing stays unknown [S2] and [S99].', citations);
    expect(segs).toEqual([
      { type: 'text', value: 'Freshness is 7 days ' },
      { type: 'citation', id: 'S1', index: 1, citation: citations[0] },
      { type: 'text', value: '. Missing stays unknown ' },
      { type: 'citation', id: 'S2', index: 2, citation: citations[1] },
      { type: 'text', value: ' and [S99].' },
    ]);
  });

  it('strips [S#] citation markers and parses bold, code, and numbered lists safely', () => {
    expect(stripCitationMarkers('Use **Basket** [S1, S2].')).toBe('Use **Basket**.');

    const blocks = parseAnswerBlocks(
      'Bakul Bijak calls your cart a **Basket** [S1].\n1. Open **Browse** (`/`) and tap **Add** [S1].\n2. Open **Basket** (`/basket`) [S2].',
    );
    expect(blocks).toEqual([
      {
        type: 'paragraph',
        tokens: [
          { type: 'text', value: 'Bakul Bijak calls your cart a ' },
          { type: 'bold', value: 'Basket' },
          { type: 'text', value: '.' },
        ],
      },
      {
        type: 'list',
        ordered: true,
        items: [
          [
            { type: 'text', value: 'Open ' },
            { type: 'bold', value: 'Browse' },
            { type: 'text', value: ' (' },
            { type: 'code', value: '/' },
            { type: 'text', value: ') and tap ' },
            { type: 'bold', value: 'Add' },
            { type: 'text', value: '.' },
          ],
          [
            { type: 'text', value: 'Open ' },
            { type: 'bold', value: 'Basket' },
            { type: 'text', value: ' (' },
            { type: 'code', value: '/basket' },
            { type: 'text', value: ').' },
          ],
        ],
      },
    ]);
  });
});
