<script lang="ts">
  import type { RetailChain } from '#lib/contracts.ts';
  let { chain = null }: { chain?: RetailChain | null } = $props();
  const logo = $derived(chain?.logo ?? null);
  const variant = $derived(logo?.variants.find((entry) => entry.width === 96) ?? logo?.variants[0]);
  const sourceKey = $derived(logo && variant ? `${chain?.chain_id}:${logo.asset_id}:${variant.url}` : null);
  let failed = $derived(!sourceKey);

  function monitorLogo(node: HTMLImageElement) {
    const fail = () => { failed = true; };
    node.addEventListener('error', fail);
    if (node.complete && node.naturalWidth === 0) fail();
    return () => node.removeEventListener('error', fail);
  }
</script>

<span class={['store-logo-badge', (!logo || !variant || failed) && 'storefront-mark']} aria-hidden="true" data-testid={!logo || !variant || failed ? 'store-logo-fallback' : undefined}>
  {#if logo && variant && !failed}
    {#key sourceKey}<img {@attach monitorLogo} src={variant.url} width={variant.width} height={variant.height} alt="" loading="lazy" decoding="async" data-testid="store-logo" />{/key}
  {:else}
    <svg width="25" height="25" viewBox="0 0 28 28" fill="none"><path d="M5 11.5V24H23V11.5M4 11.5L6.5 4H21.5L24 11.5M4 11.5C4 13 6.5 14 8 11.5C9.5 14 12.5 14 14 11.5C15.5 14 18.5 14 20 11.5C21.5 14 24 13 24 11.5M11 24V17H17V24" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
  {/if}
</span>
