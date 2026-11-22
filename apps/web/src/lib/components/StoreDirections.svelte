<script lang="ts">
  import { useLanguage } from '#lib/language.ts';
  const { t } = useLanguage();
  import type { BasketStore } from '#lib/contracts.ts';
  let { directions }: { directions: BasketStore['directions'] } = $props();
</script>
{#if directions}<div class="store-directions"><span>{t("Directions", "Panduan arah")}</span><a href={directions.google_maps} target="_blank" rel="noreferrer">Google Maps<span class="sr-only">{t(" (opens in a new tab)", " (dibuka dalam tab baharu)")}</span></a><a href={directions.waze} target="_blank" rel="noreferrer">Waze<span class="sr-only">{t(" (opens in a new tab)", " (dibuka dalam tab baharu)")}</span></a></div>{/if}
