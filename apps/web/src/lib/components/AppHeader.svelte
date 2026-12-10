<script lang="ts">
  import { asset } from '$app/paths';
  import { page } from '$app/state';
  import BasketNavigation from './BasketNavigation.svelte';
  import { useLanguage } from '#lib/language.ts';

  let { onhome }: { onhome?: () => void } = $props();
  const { current, t } = useLanguage();
</script>

<header class="site-header">
  <div class="header-inner translated-header">
    <a class="brand" href="/" aria-label={t('Bakul Bijak home', 'Laman utama Bakul Bijak')} onclick={onhome}>
      <img class="brand-lockup" src={asset('brand/anyam-horizontal.svg')} width="176" height="32" alt="" />
    </a>
    <div class="translated-navigation"><BasketNavigation /></div>
    <form class="language-switch" method="POST" action="/language" aria-label={t('Language', 'Bahasa')}>
      <input type="hidden" name="current" value={page.url.pathname + page.url.search} />
      <button type="submit" name="language" value="ms" aria-label="Bahasa Melayu" lang="ms"
        aria-pressed={current() === 'ms'} disabled={current() === 'ms'}>BM</button>
      <button type="submit" name="language" value="en" aria-label="English" lang="en"
        aria-pressed={current() === 'en'} disabled={current() === 'en'}>EN</button>
    </form>
  </div>
</header>

<style>
  .site-header { container-type: inline-size; }
  .translated-header {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas: 'brand language' 'navigation navigation';
    align-items: center;
    gap: var(--space-05) var(--space-3);
    padding-block: var(--space-1);
  }
  .brand {
    grid-area: brand;
    display: flex;
    align-items: center;
    justify-self: start;
    min-height: var(--tap-target);
    max-width: 100%;
  }
  .brand-lockup { display: block; width: 165px; max-width: 100%; height: auto; }
  .translated-navigation { grid-area: navigation; }
  .translated-navigation :global(.basket-navigation) {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-05);
  }
  .translated-navigation :global(.basket-navigation a) { padding-inline: var(--space-1); }
  @container (width < 360px) {
    .translated-navigation :global(.basket-navigation a) {
      font-size: var(--text-sm);
      padding-inline: var(--space-05);
    }
  }
  .language-switch {
    grid-area: language;
    display: flex;
    justify-self: end;
    border: 1px solid var(--control-border);
    border-radius: var(--radius-xs);
  }
  .language-switch button {
    min-width: var(--tap-target);
    min-height: var(--tap-target);
    padding-inline: var(--space-2);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
    cursor: pointer;
    transition: background-color var(--feedback-duration) ease;
  }
  @media (hover: hover) and (pointer: fine) {
    .language-switch button:not(:disabled):hover {
      background: var(--surface-selected);
    }
  }
  .language-switch button:not(:disabled):active {
    background: var(--surface-selected);
    transform: scale(0.97);
    transition: transform 100ms var(--ease-out), background-color 100ms ease;
  }
  @media (prefers-reduced-motion: reduce) {
    .language-switch button:not(:disabled):active {
      transform: none;
    }
  }
  .language-switch button[aria-pressed='true'] {
    background: var(--brand-yellow);
    text-decoration: underline;
    text-underline-offset: var(--space-05);
    cursor: default;
  }
  @container (width > 700px) {
    .translated-header {
      grid-template-columns: minmax(0, 1fr) auto auto;
      grid-template-areas: 'brand navigation language';
      gap: var(--space-4);
      padding-block: var(--space-4);
    }
    .brand-lockup { width: 176px; }
    .translated-navigation :global(.basket-navigation) { gap: var(--space-2); }
    .translated-navigation :global(.basket-navigation a) { padding-inline: var(--space-3); }
  }
</style>
