<script lang="ts">
  import AreaComparisonCard from './AreaComparisonCard.svelte';
  import CategoryListCard from './CategoryListCard.svelte';
  import RecordedPriceCard from './RecordedPriceCard.svelte';
  import {
    parseCitationSegments,
    type ChatClarification,
    type ChatLanguage,
    type ChatResponse,
    type DistrictChoice,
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
  let sourcesOpen = $state(false);

  const lang = $derived<ChatLanguage>(response.reply_language ?? current());
  const say = (en: string, ms: string) => (lang === 'ms' ? ms : en);
  const segments = $derived(parseCitationSegments(response.answer, response.citations));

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

  function openSource(sourceId: string) {
    sourcesOpen = true;
    queueMicrotask(() => {
      const target = document.getElementById(`source-${turnId}-${sourceId}`);
      target?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });
  }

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

  <p class="ask-prose">
    {#each segments as seg, idx (`${turnId}-${idx}`)}
      {#if seg.type === 'text'}
        {seg.value}
      {:else}
        <button
          type="button"
          class="ask-cite-pill"
          aria-label={say(
            `Source ${seg.index}: ${seg.citation.heading}`,
            `Sumber ${seg.index}: ${seg.citation.heading}`,
          )}
          onclick={() => openSource(seg.id)}
        >
          [{seg.index}]
        </button>
      {/if}
    {/each}
  </p>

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

  {#if response.citations.length > 0}
    <details
      class="ask-sources"
      bind:open={sourcesOpen}
      data-testid="ask-sources"
    >
      <summary>
        {say(
          `Sources (${response.citations.length})`,
          `Sumber (${response.citations.length})`,
        )}
      </summary>
      <ol class="ask-source-list">
        {#each response.citations as cit, idx (cit.id)}
          <li id={`source-${turnId}-${cit.id}`}>
            <div class="ask-source-head">
              <span class="ask-source-num">[{idx + 1}]</span>
              <a class="text-link ask-source-link" href={cit.public_url}>
                {cit.title} — {cit.heading}
              </a>
            </div>
            <p class="ask-source-excerpt">{cit.excerpt}</p>
          </li>
        {/each}
      </ol>
    </details>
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
    font-size: var(--text-base);
    line-height: 1.55;
    color: var(--ink);
    max-width: 65ch;
    overflow-wrap: anywhere;
  }

  .ask-cite-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 1.625rem;
    min-height: 1.625rem;
    padding: 0 var(--space-1);
    margin-inline: 0.125rem 0.0625rem;
    border: 1px solid var(--line);
    border-radius: var(--radius-xs);
    background: var(--surface-selected);
    color: var(--brand-green);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    font-variant-numeric: tabular-nums;
    vertical-align: baseline;
    transition: background-color 120ms var(--ease-out), transform 100ms var(--ease-out);
  }

  @media (hover: hover) and (pointer: fine) {
    .ask-cite-pill:hover {
      background: var(--brand-yellow);
      border-color: var(--control-border);
    }
  }

  .ask-cite-pill:active {
    transform: scale(0.95);
    background: var(--brand-yellow);
  }

  @media (prefers-reduced-motion: reduce) {
    .ask-cite-pill:active {
      transform: none;
    }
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

  .ask-sources {
    margin-top: var(--space-3);
    padding-top: var(--space-2);
    border-top: 1px solid var(--line);
  }

  .ask-reply-unavailable .ask-sources {
    border-top-color: color-mix(in srgb, var(--warning-ink) 35%, transparent);
  }

  .ask-sources > summary {
    min-height: var(--tap-target);
    display: flex;
    align-items: center;
    width: fit-content;
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
  }

  .ask-source-list {
    margin: var(--space-2) 0 0;
    padding: 0;
    list-style: none;
    display: grid;
    gap: var(--space-3);
  }

  .ask-source-list > li {
    padding: var(--space-2) var(--space-3);
    background: var(--canvas);
    border: 1px solid var(--line);
  }

  .ask-reply-unavailable .ask-source-list > li {
    background: var(--paper);
  }

  .ask-source-head {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
  }

  .ask-source-num {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
    font-variant-numeric: tabular-nums;
    flex-shrink: 0;
  }

  .ask-source-link {
    font-size: var(--text-sm);
    line-height: 1.4;
    overflow-wrap: anywhere;
  }

  .ask-source-excerpt {
    margin-top: var(--space-1);
    font-size: var(--text-xs);
    line-height: 1.55;
    color: var(--muted);
    overflow-wrap: anywhere;
  }
</style>
