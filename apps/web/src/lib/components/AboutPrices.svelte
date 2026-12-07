<script lang="ts">
  import { useLanguage } from '#lib/language.ts';
  const { t } = useLanguage();
</script>

<details class="shop-settings price-methodology">
  <summary>{t('About these prices', 'Tentang harga ini')}</summary>
  <p>{t('Bakul Bijak uses recorded PriceCatcher observations from KPDN and DOSM. Matches use the exact item and unit. Open the price history to see earlier prices and gaps.', 'Bakul Bijak menggunakan rekod PriceCatcher daripada KPDN dan DOSM. Perbandingan menggunakan barang dan unit yang tepat. Lihat sejarah harga untuk rekod terdahulu dan tarikh tanpa rekod.')}</p>
  <a class="text-link" href="https://data.gov.my/data-catalogue/pricecatcher" target="_blank" rel="noreferrer">{t('Official data source', 'Sumber data rasmi')}<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a>
</details>
