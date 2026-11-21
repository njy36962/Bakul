<script lang="ts">
  import BasketMark from '#lib/components/BasketMark.svelte';
  import type { ItemMedia } from '#lib/contracts.ts';

  let {
    media = null, itemName, size = 'thumbnail',
  }: { media?: ItemMedia | null; itemName: string; size?: 'thumbnail' | 'detail' | 'compact' } = $props();

  const selected = $derived(size === 'compact' ? media?.variants[0] : size === 'detail' ? media?.variants.at(-1) :
    media?.variants.find((variant) => variant.width >= 320) ?? media?.variants.at(-1));
  const sourceKey = $derived(media && selected ? `${media.asset_id}:${JSON.stringify(media.variants)}` : null);
  let failed = $derived(!sourceKey);
  const srcset = $derived(size === 'compact' ? selected && `${selected.url} ${selected.width}w` :
    media?.variants.map((variant) => `${variant.url} ${variant.width}w`).join(', '));
  // A landscape image needs more source pixels when it fills a tall frame.
  const sizes = $derived(size === 'compact' ? '64px' : selected && selected.width > selected.height ? '220px' :
    size === 'detail' ? '(max-width: 380px) 96px, (max-width: 650px) 112px, 176px' : '(max-width: 380px) 88px, (max-width: 650px) 96px, 112px');
  const photoLabel = $derived(media?.kind === 'official_product_photo' ? 'Product photo' : 'Illustrative photo');

  function monitorImage(node: HTMLImageElement) {
    const fail = () => { failed = true; };
    node.addEventListener('error', fail);
    if (node.complete && node.naturalWidth === 0) fail();
    return () => node.removeEventListener('error', fail);
  }
</script>

<svelte:element this={size === 'compact' ? 'span' : 'figure'} class={['item-photo', `item-photo-${size}`]}>
  <span class="item-photo-frame">
    {#if media && selected && !failed}
      {#key sourceKey}
        <img {@attach monitorImage} src={selected.url} {srcset} {sizes}
          width={selected.width} height={selected.height} alt={media.alt}
          loading={size === 'detail' ? 'eager' : 'lazy'} decoding="async"
          fetchpriority={size === 'detail' ? 'high' : 'auto'} data-testid="item-photo" />
      {/key}
    {:else}
      <span class="item-photo-fallback" role="img" aria-label={`No photo available for ${itemName}`} data-testid="item-photo-fallback">
        <BasketMark size={size === 'compact' ? 22 : size === 'detail' ? 54 : 34} />
      </span>
    {/if}
  </span>
  <span class="sr-only">{media && selected && !failed ? photoLabel : 'Photo unavailable'}</span>
</svelte:element>
