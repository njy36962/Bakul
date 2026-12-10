<script lang="ts">
  import { tick } from 'svelte';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import AskResponseCard from '#lib/components/AskResponseCard.svelte';
  import Icon from '#lib/components/Icon.svelte';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import {
    chatResponseSchema,
    type ChatClarification,
    type ChatResponse,
    type ChatSelection,
    type ChatTurn,
    type DistrictChoice,
    type ItemChoice,
  } from '#lib/chat-contracts.ts';
  import { useLanguage } from '#lib/language.ts';
  import type { PageData } from './$types';

  type ConversationEntry = {
    id: string;
    userLabel: string;
    requestMessage: string;
    selection: ChatSelection | null;
    response: ChatResponse | null;
    error: string | null;
    cancelled: boolean;
  };

  let { data }: { data: PageData } = $props();
  const { current, t } = useLanguage();

  let draft = $state('');
  let entries = $state<ConversationEntry[]>([]);
  let pendingId = $state<string | null>(null);
  let activeController: AbortController | null = null;
  let seq = 0;
  let streamEnd: HTMLDivElement | null = null;
  let inputEl: HTMLInputElement | null = null;

  function trackStreamEnd(node: HTMLDivElement) {
    streamEnd = node;
    return () => {
      if (streamEnd === node) streamEnd = null;
    };
  }

  function trackInput(node: HTMLInputElement) {
    inputEl = node;
    return () => {
      if (inputEl === node) inputEl = null;
    };
  }

  const starterPrompts = $derived(
    current() === 'ms'
      ? [
          {
            kind: 'methodology' as const,
            text: 'Berapa hari rekod harga dikira terkini?',
          },
          {
            kind: 'category' as const,
            text: 'Senaraikan semua sayur di Johor',
          },
          {
            kind: 'price' as const,
            text: 'Berapakah harga terendah ayam bersih standard di Johor Bahru?',
          },
          {
            kind: 'compare' as const,
            text: 'Bandingkan ayam bersih standard di Johor Bahru vs Kinta',
          },
        ]
      : [
          {
            kind: 'methodology' as const,
            text: 'How old can a price observation be to count as fresh?',
          },
          {
            kind: 'category' as const,
            text: 'List all vegetables available in Johor',
          },
          {
            kind: 'price' as const,
            text: 'What is the lowest recorded price for standard chicken in Johor Bahru?',
          },
          {
            kind: 'compare' as const,
            text: 'Compare standard chicken in Johor Bahru vs Kinta',
          },
        ],
  );

  const areaScopeText = $derived(
    data.areaLabel
      ? data.isStateArea
        ? t(`Selected area: All of ${data.areaLabel}`, `Kawasan dipilih: Seluruh ${data.areaLabel}`)
        : t(`Selected area: ${data.areaLabel}`, `Kawasan dipilih: ${data.areaLabel}`)
      : null,
  );

  const canSend = $derived(draft.trim().length > 0 && draft.trim().length <= 400);

  function buildHistory(): ChatTurn[] {
    const turns: ChatTurn[] = [];
    for (const entry of entries) {
      if (!entry.response) continue;
      if (entry.userLabel.trim()) {
        turns.push({ role: 'user', content: entry.userLabel.slice(0, 600) });
      }
      if (entry.response.answer.trim()) {
        turns.push({ role: 'assistant', content: entry.response.answer.slice(0, 600) });
      }
    }
    return turns.slice(-4);
  }

  function cancelPending() {
    if (!activeController) return;
    const cancellingId = pendingId;
    activeController.abort();
    activeController = null;
    pendingId = null;
    if (cancellingId) {
      entries = entries.map((entry) =>
        entry.id === cancellingId && !entry.response && !entry.error
          ? { ...entry, cancelled: true }
          : entry,
      );
    }
  }

  async function sendTurn(options: {
    userLabel: string;
    message: string;
    selection?: ChatSelection | null;
  }) {
    const trimmedMessage = options.message.trim();
    const selection = options.selection ?? null;
    if (!trimmedMessage && !selection) return;

    // Interruptibility: immediately abort any in-flight turn rather than locking out the user.
    if (activeController) {
      cancelPending();
    }

    const history = buildHistory();
    const turnId = `turn-${++seq}`;
    const controller = new AbortController();
    activeController = controller;
    pendingId = turnId;

    entries = [
      ...entries,
      {
        id: turnId,
        userLabel: options.userLabel,
        requestMessage: trimmedMessage,
        selection,
        response: null,
        error: null,
        cancelled: false,
      },
    ];

    await tick();
    streamEnd?.scrollIntoView({ behavior: 'smooth', block: 'end' });

    try {
      const response = await fetch('/ask/message', {
        method: 'POST',
        headers: { 'content-type': 'application/json', accept: 'application/json' },
        body: JSON.stringify({
          message: trimmedMessage,
          language: current(),
          district_id: data.districtId,
          history,
          selection,
          release_id: data.releaseId,
          as_of: data.asOf,
        }),
        signal: controller.signal,
      });

      const payload = await response.json().catch(() => null);
      if (controller.signal.aborted) return;

      if (!response.ok) {
        const message =
          typeof payload?.error?.message === 'string'
            ? payload.error.message
            : t(
                'Ask Bakul could not load a reply right now. Please try again.',
                'Tanya Bakul tidak dapat memuatkan jawapan sekarang. Sila cuba lagi.',
              );
        entries = entries.map((entry) =>
          entry.id === turnId ? { ...entry, error: message } : entry,
        );
        return;
      }

      const parsed = chatResponseSchema.parse(payload);
      entries = entries.map((entry) =>
        entry.id === turnId ? { ...entry, response: parsed } : entry,
      );
    } catch (err) {
      if (controller.signal.aborted || (err instanceof DOMException && err.name === 'AbortError')) {
        return;
      }
      entries = entries.map((entry) =>
        entry.id === turnId
          ? {
              ...entry,
              error: t(
                'Connection lost before a reply arrived. Please try again.',
                'Sambungan terputus sebelum jawapan tiba. Sila cuba lagi.',
              ),
            }
          : entry,
      );
    } finally {
      if (activeController === controller) {
        activeController = null;
        pendingId = null;
      }
      await tick();
      streamEnd?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }

  function handleSubmit(event: SubmitEvent) {
    event.preventDefault();
    if (!canSend) return;
    const text = draft.trim();
    draft = '';
    void sendTurn({ userLabel: text, message: text });
  }

  function handleStarter(promptText: string) {
    draft = '';
    void sendTurn({ userLabel: promptText, message: promptText });
  }

  function handlePickItem(item: ItemChoice, clarification: ChatClarification) {
    const label = current() === 'en' && item.en_name ? item.en_name : item.item;
    void sendTurn({
      userLabel: `${label} (${item.unit})`,
      message: '',
      selection: {
        item_code: item.item_code,
        district_id: clarification.resolved_district?.district_id ?? null,
        sort_mode: clarification.sort_mode ?? null,
        compare_areas: clarification.compare_areas ?? [],
        scope_state: clarification.scope_state ?? null,
      },
    });
  }

  function handlePickLocation(district: DistrictChoice, clarification: ChatClarification) {
    const label = district.is_state_area
      ? t(`All of ${district.state}`, `Seluruh ${district.state}`)
      : district.district;
    void sendTurn({
      userLabel: label,
      message: '',
      selection: {
        item_code: clarification.resolved_item?.item_code ?? null,
        district_id: district.district_id,
        sort_mode: clarification.sort_mode ?? null,
        category_query: clarification.category_query ?? null,
        compare_areas: [],
      },
    });
  }

  function handleRetry(entry: ConversationEntry) {
    void sendTurn({
      userLabel: entry.userLabel,
      message: entry.requestMessage,
      selection: entry.selection,
    });
  }

  function handleReset() {
    cancelPending();
    entries = [];
    draft = '';
    inputEl?.focus();
  }
</script>

<svelte:head>
  <title>{t('Ask Bakul — Bakul Bijak', 'Tanya Bakul — Bakul Bijak')}</title>
  <meta
    name="description"
    content={t(
      'Ask how Bakul Bijak compares recorded Malaysian grocery prices, or check the lowest recorded price for one item.',
      'Tanya cara Bakul Bijak membandingkan rekod harga barangan runcit Malaysia, atau semak harga rekod terendah bagi satu barang.',
    )}
  />
</svelte:head>

<a class="skip-link" href="#main">{t('Skip to content', 'Langkau ke kandungan')}</a>
<AppHeader />

<main id="main" class="page-shell ask-shell">
  <section class="ask-intro" aria-labelledby="ask-heading">
    <div class="ask-intro-top">
      <div class="ask-intro-copy">
        <h1 id="ask-heading">{t('Ask Bakul', 'Tanya Bakul')}</h1>
        <p class="ask-scope-note">
          {t(
            'Check lowest or highest prices, list categories by area, compare districts, or ask how Bakul works.',
            'Semak harga terendah atau tertinggi, senaraikan kategori ikut kawasan, bandingkan daerah, atau tanya cara Bakul berfungsi.',
          )}
        </p>
      </div>
      {#if entries.length > 0}
        <button
          type="button"
          class="button ask-reset-btn"
          onclick={handleReset}
          data-testid="ask-new-chat"
        >
          <Icon name="refresh" size={16} />
          <span>{t('New chat', 'Sembang baharu')}</span>
        </button>
      {/if}
    </div>
    <div class="ask-intro-meta">
      {#if areaScopeText}
        <span class="ask-area-pill" data-testid="ask-area-pill">{areaScopeText}</span>
      {/if}
      <span class="ask-session-note">
        {t(
          'Session only — messages clear when you reload.',
          'Sesi semasa sahaja — mesej dipadam apabila halaman dimuat semula.',
        )}
      </span>
    </div>
  </section>

  <section class="ask-stream" aria-label={t('Conversation', 'Perbualan')}>
    {#if entries.length === 0}
      <div class="ask-empty" data-testid="ask-empty">
        <h2 class="ask-starters-heading">
          {t('Try a question', 'Cuba satu soalan')}
        </h2>
        <div class="ask-starter-grid">
          {#each starterPrompts as starter (starter.text)}
            <button
              type="button"
              class="button secondary ask-starter-chip"
              data-starter-kind={starter.kind}
              onclick={() => handleStarter(starter.text)}
            >
              <span class="ask-starter-tag">
                {#if starter.kind === 'price'}
                  {t('Recorded price', 'Rekod harga')}
                {:else if starter.kind === 'category'}
                  {t('Category list', 'Senarai kategori')}
                {:else if starter.kind === 'compare'}
                  {t('Compare areas', 'Banding kawasan')}
                {:else}
                  {t('How Bakul works', 'Cara Bakul berfungsi')}
                {/if}
              </span>
              <span class="ask-starter-text">{starter.text}</span>
            </button>
          {/each}
        </div>
      </div>
    {:else}
      <ol class="ask-turns" data-testid="ask-turns">
        {#each entries as entry (entry.id)}
          <li class="ask-turn">
            <div class="ask-user-bubble" data-testid="ask-user-message">
              <p>{entry.userLabel}</p>
            </div>

            {#if entry.response}
              <AskResponseCard
                response={entry.response}
                turnId={entry.id}
                disabled={pendingId !== null}
                onpickitem={handlePickItem}
                onpicklocation={handlePickLocation}
                onprompt={handleStarter}
              />
            {:else if entry.error}
              <div class="notice error-notice ask-error-box" role="alert" data-testid="ask-error">
                <p>{entry.error}</p>
                <button
                  type="button"
                  class="button secondary ask-retry-btn"
                  onclick={() => handleRetry(entry)}
                >
                  {t('Try again', 'Cuba lagi')}
                </button>
              </div>
            {:else if entry.cancelled}
              <p class="ask-cancelled-note">
                {t('Stopped before a reply arrived.', 'Dihentikan sebelum jawapan tiba.')}
              </p>
            {:else if pendingId === entry.id}
              <div class="ask-pending" role="status" aria-live="polite" data-testid="ask-pending">
                <span>{t('Checking Bakul records…', 'Menyemak rekod Bakul…')}</span>
                <button
                  type="button"
                  class="button secondary ask-stop-btn"
                  onclick={cancelPending}
                >
                  <Icon name="stop" size={14} />
                  <span>{t('Stop', 'Henti')}</span>
                </button>
              </div>
            {/if}
          </li>
        {/each}
      </ol>
    {/if}
    <div {@attach trackStreamEnd} class="ask-stream-anchor" aria-hidden="true"></div>
  </section>

  <form
    class="ask-composer"
    onsubmit={handleSubmit}
    aria-label={t('Ask Bakul a question', 'Tanya soalan kepada Bakul')}
  >
    <div class="ask-composer-inner">
      <label class="sr-only" for="ask-input">
        {t('Ask a question about Bakul prices or methodology', 'Tanya soalan tentang harga atau metodologi Bakul')}
      </label>
      <input
        id="ask-input"
        {@attach trackInput}
        bind:value={draft}
        type="text"
        name="message"
        maxlength="400"
        autocomplete="off"
        autocapitalize="sentences"
        enterkeyhint="send"
        placeholder={t(
          'Ask about price rules or one item (e.g. chicken in JB)…',
          'Tanya peraturan harga atau satu barang (cth. ayam di JB)…',
        )}
        data-testid="ask-input"
      />
      <button
        type="submit"
        class="button primary ask-send-btn"
        disabled={!canSend}
        aria-label={t('Send question', 'Hantar soalan')}
        data-testid="ask-send"
      >
        <Icon name="send" size={18} />
        <span class="ask-send-label">{t('Send', 'Hantar')}</span>
      </button>
    </div>
    {#if draft.length >= 320}
      <p class="ask-char-count" aria-live="polite">
        {draft.length} / 400
      </p>
    {/if}
  </form>
</main>

<ShopFooter />

<style>
  .ask-shell {
    max-width: 840px;
    padding-top: 0;
    padding-bottom: var(--space-4);
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr) auto;
    min-height: calc(100dvh - 11rem);
  }

  .ask-intro {
    --focus-ring: var(--brand-yellow);
    margin-inline: calc(-1 * var(--page-gutter));
    padding: var(--space-4) var(--page-gutter);
    background: var(--brand-green);
    color: var(--paper);
  }

  .ask-intro-top {
    display: flex;
    flex-wrap: wrap;
    align-items: start;
    justify-content: space-between;
    gap: var(--space-3);
  }

  .ask-intro-copy {
    min-width: 0;
    flex: 1 1 14rem;
  }

  .ask-intro h1 {
    font-size: var(--text-4xl);
    font-weight: var(--weight-heading);
    letter-spacing: -0.035em;
    line-height: 1.08;
    color: var(--paper);
  }

  .ask-scope-note {
    margin-top: var(--space-2);
    font-size: var(--text-sm);
    line-height: 1.5;
    color: rgba(255, 255, 255, 0.92);
    max-width: 58ch;
  }

  .ask-reset-btn {
    min-height: var(--tap-target);
    padding: var(--space-2) var(--space-3);
    background: var(--brand-yellow);
    color: var(--brand-green);
    font-size: var(--text-sm);
    flex-shrink: 0;
  }

  @media (hover: hover) and (pointer: fine) {
    .ask-reset-btn:hover {
      background: var(--warning-surface);
    }
  }

  .ask-intro-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    margin-top: var(--space-3);
    padding-top: var(--space-2);
    border-top: 1px solid #a3baac;
    font-size: var(--text-xs);
    line-height: 1.45;
  }

  .ask-area-pill {
    display: inline-flex;
    align-items: center;
    padding: var(--space-05) var(--space-2);
    background: var(--brand-yellow);
    color: var(--brand-green);
    font-weight: var(--weight-strong);
  }

  .ask-session-note {
    color: rgba(255, 255, 255, 0.86);
  }

  .ask-stream {
    padding-block: var(--space-5) var(--space-6);
    min-width: 0;
  }

  .ask-starters-heading {
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    color: var(--muted);
    margin-bottom: var(--space-3);
  }

  .ask-starter-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }

  .ask-starter-chip {
    display: grid;
    justify-items: start;
    align-content: start;
    gap: var(--space-1);
    width: 100%;
    height: auto;
    min-height: var(--tap-target);
    padding: var(--space-3) var(--space-4);
    text-align: left;
    border-radius: var(--radius-xs);
    white-space: normal;
  }

  .ask-starter-tag {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    color: var(--muted);
  }

  .ask-starter-text {
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
    line-height: 1.4;
    overflow-wrap: anywhere;
  }

  .ask-turns {
    margin: 0;
    padding: 0;
    list-style: none;
    display: grid;
    gap: var(--space-5);
  }

  .ask-turn {
    display: grid;
    gap: var(--space-3);
    min-width: 0;
    transition: opacity 180ms var(--ease-out), transform 180ms var(--ease-out);
  }

  @starting-style {
    .ask-turn {
      opacity: 0;
      transform: translateY(4px);
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .ask-turn {
      transition: opacity 140ms ease;
    }

    @starting-style {
      .ask-turn {
        opacity: 0;
        transform: none;
      }
    }
  }

  .ask-user-bubble {
    justify-self: end;
    max-width: min(88%, 52ch);
    padding: var(--space-3) var(--space-4);
    background: var(--brand-green);
    color: var(--paper);
    border-radius: var(--radius-xs);
  }

  .ask-user-bubble p {
    font-size: var(--text-base);
    line-height: 1.45;
    overflow-wrap: anywhere;
  }

  .ask-pending {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    background: var(--surface-selected);
    border: 1px solid var(--line);
    color: var(--brand-green);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
  }

  .ask-stop-btn {
    min-height: var(--tap-target);
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-sm);
  }

  .ask-error-box {
    margin: 0;
    padding: var(--space-4);
  }

  .ask-error-box p {
    margin-top: 0;
    font-size: var(--text-sm);
  }

  .ask-retry-btn {
    margin-top: var(--space-3);
    min-height: var(--tap-target);
    padding: var(--space-2) var(--space-4);
    font-size: var(--text-sm);
  }

  .ask-cancelled-note {
    font-size: var(--text-xs);
    color: var(--muted);
  }

  .ask-stream-anchor {
    height: 1px;
    scroll-margin-bottom: 6.5rem;
  }

  .ask-composer {
    margin-top: auto;
    margin-inline: calc(-1 * var(--page-gutter));
    padding: var(--space-3) var(--page-gutter) calc(var(--space-3) + env(safe-area-inset-bottom, 0px));
    background: rgba(255, 255, 255, 0.9);
    backdrop-filter: blur(18px) saturate(160%);
    -webkit-backdrop-filter: blur(18px) saturate(160%);
    border-top: 1px solid var(--line);
  }

  @media (prefers-reduced-transparency: reduce), (prefers-contrast: more) {
    .ask-composer {
      background: var(--paper);
      backdrop-filter: none;
      -webkit-backdrop-filter: none;
    }
  }

  .ask-composer-inner {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .ask-composer input {
    flex: 1 1 auto;
    min-width: 0;
    height: var(--control-height);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--control-border);
    border-radius: var(--radius-xs);
    background: var(--paper);
    font-size: var(--text-base);
    line-height: 1.4;
  }

  .ask-send-btn {
    flex-shrink: 0;
    min-width: var(--control-height);
    min-height: var(--control-height);
    padding: var(--space-2) var(--space-3);
  }

  .ask-send-label {
    display: none;
  }

  .ask-char-count {
    margin-top: var(--space-1);
    font-size: var(--text-xs);
    color: var(--muted);
    text-align: right;
    font-variant-numeric: tabular-nums;
  }

  @media (min-width: 390px) {
    .ask-send-label {
      display: inline;
    }

    .ask-send-btn {
      padding-inline: var(--space-4);
    }
  }

  @media (min-width: 651px) {
    .ask-shell {
      padding-top: var(--space-5);
    }

    .ask-intro {
      margin-inline: 0;
      padding: var(--space-5) var(--space-6);
    }

    .ask-intro h1 {
      font-size: var(--text-5xl);
    }

    .ask-starter-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: var(--space-3);
    }

    .ask-composer {
      margin-inline: 0;
      padding: var(--space-3) var(--space-4);
      border: 1px solid var(--line);
    }
  }
</style>
