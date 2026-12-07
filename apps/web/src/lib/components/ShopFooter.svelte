<script lang="ts">
  import BasketMark from './BasketMark.svelte';
  import { useLanguage } from '#lib/language.ts';
  const { t } = useLanguage();
</script>

<footer class="site-footer">
  <div><span class="footer-brand"><BasketMark size={25} />Bakul Bijak</span><p>{t('An independent grocery comparison project.', 'Projek perbandingan harga barang dapur bebas.')}</p></div>
  <p>{t('Source data', 'Sumber data')}: KPDN / DOSM,
    <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a>.
    <br />{t('Bakul Bijak processes and evaluates these data independently.', 'Bakul Bijak memproses dan menilai data ini secara bebas.')}
  </p>
</footer>
