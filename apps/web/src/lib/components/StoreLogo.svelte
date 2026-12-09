<script lang="ts">
  import type { RetailChain } from '#lib/contracts.ts';
  import Icon from './Icon.svelte';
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
    <Icon name="storefront" size={24} />
  {/if}
</span>
