<script lang="ts">
  import { useLanguage } from '#lib/language.ts';
  const { t } = useLanguage();
  import type { RetailChain } from '#lib/contracts.ts';
  let { chains, id = 'store-logo-credits' }: { chains: (RetailChain | null | undefined)[]; id?: string } = $props();
  const logos = $derived(chains.flatMap((chain) => chain?.logo ? [chain.logo] : [])
    .filter((logo, index, assets) => assets.findIndex((asset) => asset.asset_id === logo.asset_id) === index));
</script>

<div class="store-logo-attribution">
  <p>{t("Store names and logos identify recorded branches. They imply no affiliation or endorsement, and do not confirm live stock or current operating status.", "Nama dan logo kedai mengenal pasti cawangan dalam rekod. Logo tidak menandakan kaitan atau sokongan, dan tidak mengesahkan stok atau waktu operasi semasa.")}</p>
  {#if logos.length > 0}
    <details {id} class="store-logo-credits"><summary>{t('Store logo credits', 'Kredit logo kedai')} <span>{logos.length}</span></summary>
      <ul>{#each logos as logo (logo.asset_id)}<li><strong>{logo.title}</strong><span>{t('By', 'Oleh')} {logo.author}.</span>
        <a href={logo.source_url} target="_blank" rel="noreferrer">{t("Logo source", "Sumber logo")}<span class="sr-only">{t(" (opens in a new tab)", " (dibuka dalam tab baharu)")}</span></a>
        {#if logo.license_name === 'Retailer artwork'}<span>{t("Retailer artwork", "Karya grafik peruncit")}</span>
        {:else}<a href={logo.license_url} target="_blank" rel="noreferrer">{logo.license_name}<span class="sr-only">{t(" (opens in a new tab)", " (dibuka dalam tab baharu)")}</span></a>{/if}
        <span>{logo.changes}</span><span>{logo.trademark_notice}</span>
      </li>{/each}</ul>
    </details>
  {/if}
</div>
