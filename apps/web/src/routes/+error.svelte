<script lang="ts">
  import { page } from '$app/state';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import { useLanguage } from '#lib/language.ts';
  const { t } = useLanguage();
</script>

<svelte:head><title>{t('Page unavailable', 'Halaman tidak tersedia')} | Bakul Bijak</title></svelte:head>
<a href="#main-content" class="skip-link">{t('Skip to content', 'Langkau ke kandungan')}</a>
<AppHeader />
<main id="main-content" class="page-shell error-page">
  <div class="notice error-notice"><h1>{page.status === 404 ? t('This page is not available', 'Halaman ini tidak tersedia') : t('The page could not be loaded', 'Halaman tidak dapat dimuatkan')}</h1><p>{t('Return to the price comparison to explore recorded grocery prices.', 'Kembali ke perbandingan untuk melihat rekod harga barang dapur.')}</p><a class="button primary" href="/">{t('Browse items', 'Cari barang')}</a></div>
</main>
<ShopFooter />
