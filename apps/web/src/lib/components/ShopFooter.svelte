<script lang="ts">
  import { asset } from '$app/paths';
  import { useLanguage } from '#lib/language.ts';
  const { t } = useLanguage();
</script>

<footer class="site-footer">
  <div>
    <img src={asset('brand/anyam-horizontal.svg')} width="154" height="28" alt="Bakul Bijak" />
    <p>{t('An independent grocery comparison project.', 'Projek perbandingan harga barang dapur bebas.')}</p>
  </div>
  <p>{t('Source data', 'Sumber data')}: KPDN / DOSM,
    <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a>.
    <br />{t('Bakul Bijak processes and evaluates these data independently.', 'Bakul Bijak memproses dan menilai data ini secara bebas.')}
  </p>
</footer>
