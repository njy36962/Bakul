import { describe, expect, it } from 'vitest';
import {
  chatRequestSchema,
  chatResponseSchema,
  parseCitationSegments,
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
        heading: 'Three-day freshness rule',
        public_url: '/about-data#comparison-heading',
        excerpt: 'Only observations within three calendar days enter comparisons.',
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

    const segs = parseCitationSegments('Freshness is 3 days [S1]. Missing stays unknown [S2] and [S99].', citations);
    expect(segs).toEqual([
      { type: 'text', value: 'Freshness is 3 days ' },
      { type: 'citation', id: 'S1', index: 1, citation: citations[0] },
      { type: 'text', value: '. Missing stays unknown ' },
      { type: 'citation', id: 'S2', index: 2, citation: citations[1] },
      { type: 'text', value: ' and [S99].' },
    ]);
  });
});
