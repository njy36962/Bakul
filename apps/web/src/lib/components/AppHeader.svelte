<script lang="ts">
  import { page } from '$app/state';
  import BasketMark from './BasketMark.svelte';
  import BasketNavigation from './BasketNavigation.svelte';
  import { useLanguage } from '#lib/language.ts';

  let { onhome }: { onhome?: () => void } = $props();
  const { current, t } = useLanguage();
</script>

<header class="site-header">
  <div class="header-inner translated-header">
    <a class="brand" href="/" aria-label={t('Bakul Bijak home', 'Laman utama Bakul Bijak')} onclick={onhome}>
      <BasketMark /><span>Bakul Bijak<span class="brand-note">{t('A clearer grocery shop.', 'Banding harga barang dapur.')}</span></span>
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
  .translated-header { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 0 16px; }
  .language-switch { display: flex; justify-self: end; border: 1px solid var(--line); border-radius: 8px; }
  .language-switch button { min-width: 44px; min-height: 44px; padding-inline: 8px; border-radius: 7px; font-size: 14px; font-weight: 650; color: var(--blue); cursor: pointer; }
  .language-switch button[aria-pressed='true'] { background: #edf2f8; cursor: default; }
  @container (max-width: 700px) {
    .translated-header { grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: 'brand language' 'navigation navigation'; }
    .brand { grid-area: brand; }
    .language-switch { grid-area: language; }
    .translated-navigation { grid-area: navigation; }
  }
</style>
