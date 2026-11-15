<script lang="ts">
  import type { RetailChain } from '#lib/contracts.ts';
  let { chains, id = 'store-logo-credits' }: { chains: (RetailChain | null | undefined)[]; id?: string } = $props();
  const logos = $derived(chains.flatMap((chain) => chain?.logo ? [chain.logo] : [])
    .filter((logo, index, assets) => assets.findIndex((asset) => asset.asset_id === logo.asset_id) === index));
</script>

<div class="store-logo-attribution">
  <p>Store names and logos identify recorded branches. They imply no affiliation or endorsement, and do not confirm live stock or current operating status.</p>
  {#if logos.length > 0}
    <details {id} class="store-logo-credits"><summary>Store logo credits <span>{logos.length}</span></summary>
      <ul>{#each logos as logo (logo.asset_id)}<li><strong>{logo.title}</strong><span>By {logo.author}.</span>
        <a href={logo.source_url} target="_blank" rel="noreferrer">Logo source<span class="sr-only"> (opens in a new tab)</span></a>
        {#if logo.license_name === 'Retailer artwork'}<span>Retailer artwork</span>
        {:else}<a href={logo.license_url} target="_blank" rel="noreferrer">{logo.license_name}<span class="sr-only"> (opens in a new tab)</span></a>{/if}
        <span>{logo.changes}</span><span>{logo.trademark_notice}</span>
      </li>{/each}</ul>
    </details>
  {/if}
</div>
