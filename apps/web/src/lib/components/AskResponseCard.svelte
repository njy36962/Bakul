<script lang="ts">
  import AreaComparisonCard from './AreaComparisonCard.svelte';
  import CategoryListCard from './CategoryListCard.svelte';
  import RecordedPriceCard from './RecordedPriceCard.svelte';
  import {
    parseAnswerBlocks,
    type ChatClarification,
    type ChatLanguage,
    type ChatResponse,
    type DistrictChoice,
    type InlineToken,
    type ItemChoice,
  } from '#lib/chat-contracts.ts';
  import { useLanguage } from '#lib/language.ts';

  let {
    response,
    turnId,
    disabled = false,
    onpickitem,
    onpicklocation,
    onprompt,
  }: {
    response: ChatResponse;
    turnId: string;
    disabled?: boolean;
    onpickitem?: (item: ItemChoice, clarification: ChatClarification) => void;
    onpicklocation?: (district: DistrictChoice, clarification: ChatClarification) => void;
    onprompt?: (promptText: string) => void;
  } = $props();

  const { current } = useLanguage();

  const lang = $derived<ChatLanguage>(response.reply_language ?? current());
  const say = (en: string, ms: string) => (lang === 'ms' ? ms : en);
  const blocks = $derived(parseAnswerBlocks(response.answer));

  const greetingSuggestions = $derived(
    lang === 'ms'
      ? [
          'Senaraikan semua sayur di Johor',
          'Bandingkan ayam bersih standard di Johor Bahru vs Kinta',
          'Harga telur paling mahal di Johor Bahru',
          'Berapa hari rekod harga dikira terkini?',
        ]
      : [
          'List all vegetables available in Johor',
          'Compare standard chicken in Johor Bahru vs Kinta',
          'Most expensive egg in Johor Bahru',
          'How old can a price observation be to count as fresh?',
        ],
  );

  function itemChipLabel(choice: ItemChoice): string {
    const label = lang === 'en' && choice.en_name ? choice.en_name : choice.item;
    return `${label} (${choice.unit})`;
  }

  function locationChipLabel(choice: DistrictChoice): string {
    if (choice.is_state_area) {
      return say(`All of ${choice.state}`, `Seluruh ${choice.state}`);
    }
    return choice.district === choice.state ? choice.district : `${choice.district}, ${choice.state}`;
  }
</script>

{#snippet inlineTokens(tokens: InlineToken[], keyPrefix: string)}
  {#each tokens as token, idx (`${keyPrefix}-${idx}`)}
    {#if token.type === 'bold'}
      <strong>{token.value}</strong>
    {:else if token.type === 'italic'}
      <em>{token.value}</em>
    {:else if token.type === 'code'}
      <code class="ask-inline-code">{token.value}</code>
    {:else}
      {token.value}
    {/if}
  {/each}
{/snippet}

<div
  class={[
    'ask-reply',
    response.kind === 'out_of_scope' && 'ask-reply-scope',
    response.kind === 'unavailable' && 'ask-reply-unavailable',
  ]}
  data-testid="ask-reply"
  data-kind={response.kind}
  data-reply-lang={lang}
>
  {#if response.kind === 'unavailable'}
    <p class="ask-status-tag">
      {say('Model offline — verified excerpts', 'Model luar talian — petikan disahkan')}
    </p>
  {:else if response.kind === 'out_of_scope'}
    <p class="ask-status-tag">{say('Outside Ask Bakul scope', 'Di luar skop Tanya Bakul')}</p>
  {/if}

  <div class="ask-prose">
    {#each blocks as block, bIdx (`${turnId}-b${bIdx}`)}
      {#if block.type === 'paragraph'}
        <p>{@render inlineTokens(block.tokens, `${turnId}-p${bIdx}`)}</p>
      {:else if block.ordered}
        <ol class="ask-list">
          {#each block.items as itemTokens, iIdx (`${turnId}-ol${bIdx}-${iIdx}`)}
            <li>{@render inlineTokens(itemTokens, `${turnId}-oli${bIdx}-${iIdx}`)}</li>
          {/each}
        </ol>
      {:else}
        <ul class="ask-list">
          {#each block.items as itemTokens, iIdx (`${turnId}-ul${bIdx}-${iIdx}`)}
            <li>{@render inlineTokens(itemTokens, `${turnId}-uli${bIdx}-${iIdx}`)}</li>
          {/each}
        </ul>
      {/if}
    {/each}
  </div>

  {#if response.kind === 'greeting'}
    <div class="ask-chip-group" role="group" aria-label={say('Try asking', 'Cuba tanya')}>
      {#each greetingSuggestions as suggestion (suggestion)}
        <button
          type="button"
          class="button secondary ask-choice-chip"
          {disabled}
          onclick={() => onprompt?.(suggestion)}
        >
          <span>{suggestion}</span>
        </button>
      {/each}
    </div>
  {/if}

  {#if response.kind === 'price_result' && response.price_card}
    <RecordedPriceCard card={response.price_card} replyLanguage={lang} />
  {/if}

  {#if response.kind === 'category_list' && response.category_card}
    <CategoryListCard card={response.category_card} replyLanguage={lang} />
  {/if}

  {#if response.kind === 'area_comparison' && response.comparison_card}
    <AreaComparisonCard card={response.comparison_card} replyLanguage={lang} />
  {/if}

  {#if response.kind === 'clarification' && response.clarification}
    {@const clar = response.clarification}
    {#if clar.kind === 'clarify_item' && clar.item_candidates.length > 0}
      <div class="ask-chip-group" role="group" aria-label={say('Matching items', 'Barang sepadan')}>
        {#each clar.item_candidates as item (item.item_code)}
          <button
            type="button"
            class="button secondary ask-choice-chip"
            {disabled}
            onclick={() => onpickitem?.(item, clar)}
          >
            <span>{itemChipLabel(item)}</span>
          </button>
        {/each}
      </div>
    {:else if clar.kind === 'clarify_location' && clar.location_candidates.length > 0}
      <div class="ask-chip-group" role="group" aria-label={say('Available areas', 'Kawasan tersedia')}>
        {#each clar.location_candidates as loc (loc.district_id)}
          <button
            type="button"
            class="button secondary ask-choice-chip"
            {disabled}
            onclick={() => onpicklocation?.(loc, clar)}
          >
            <span>{locationChipLabel(loc)}</span>
          </button>
        {/each}
      </div>
    {:else if clar.kind === 'item_not_found'}
      <div class="ask-inline-links">
        <a class="button secondary ask-nav-action" href={clar.browse_url}>
          {say('Browse recorded items', 'Semak barang direkod')}
        </a>
      </div>
    {/if}
  {/if}

  {#if response.kind === 'out_of_scope'}
    <div class="ask-inline-links">
      {#if response.reason === 'multi_item_basket'}
        <a class="text-link" href="/basket">{say('Open Basket comparison', 'Buka perbandingan Bakul')}</a>
      {:else}
        <a class="text-link" href="/about-data">{say('Read About data', 'Baca Tentang data')}</a>
        <a class="text-link" href="/">{say('Browse prices', 'Cari harga')}</a>
      {/if}
    </div>
  {/if}
</div>

<style>
  .ask-reply {
    background: var(--paper);
    border: 1px solid var(--line);
    border-radius: 0;
    padding: var(--space-4);
  }

  .ask-reply-scope {
    border-inline-start: 3px solid var(--control-border);
  }

  .ask-reply-unavailable {
    background: var(--warning-surface);
    border-color: var(--warning-ink);
  }

  .ask-status-tag {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    color: var(--muted);
    margin-bottom: var(--space-2);
  }

  .ask-reply-unavailable .ask-status-tag {
    color: var(--warning-ink);
  }

  .ask-prose {
    display: grid;
    gap: var(--space-2);
    font-size: var(--text-base);
    line-height: 1.55;
    color: var(--ink);
    overflow-wrap: anywhere;
  }

  .ask-prose strong {
    font-weight: 650;
    color: var(--ink);
  }

  .ask-inline-code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.9em;
    padding: 0.0625rem 0.3125rem;
    background: var(--canvas);
    border: 1px solid var(--line);
    border-radius: var(--radius-xs);
  }

  .ask-list {
    margin: 0;
    padding-inline-start: 1.35rem;
    display: grid;
    gap: var(--space-15);
  }

  ul.ask-list {
    list-style: disc;
  }

  ol.ask-list {
    list-style: decimal;
  }

  .ask-list li::marker {
    color: var(--brand-green);
    font-weight: var(--weight-strong);
  }

  .ask-chip-group {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-3);
  }

  .ask-choice-chip {
    min-height: var(--tap-target);
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-sm);
    text-align: left;
    justify-content: flex-start;
    height: auto;
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .ask-inline-links {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    margin-top: var(--space-3);
  }

  .ask-inline-links > a {
    display: inline-flex;
    align-items: center;
    min-height: var(--tap-target);
    font-size: var(--text-sm);
  }

  .ask-nav-action {
    padding: var(--space-2) var(--space-4);
  }
</style>
