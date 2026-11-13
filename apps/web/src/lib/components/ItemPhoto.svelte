<script lang="ts">
  import BasketMark from '#lib/components/BasketMark.svelte';
  import type { ItemMedia } from '#lib/contracts.ts';

  let {
    media = null, itemName, size = 'thumbnail',
  }: { media?: ItemMedia | null; itemName: string; size?: 'thumbnail' | 'detail' } = $props();

  const selected = $derived(size === 'detail' ? media?.variants.at(-1) :
    media?.variants.find((variant) => variant.width >= 320) ?? media?.variants.at(-1));
  const sourceKey = $derived(media && selected ? `${media.asset_id}:${JSON.stringify(media.variants)}` : null);
  let failed = $derived(!sourceKey);
  const srcset = $derived(media?.variants.map((variant) => `${variant.url} ${variant.width}w`).join(', '));
  const photoLabel = $derived(media?.kind === 'official_product_photo' ? 'Product photo' : 'Illustrative photo');

  function monitorImage(node: HTMLImageElement) {
    const fail = () => { failed = true; };
    node.addEventListener('error', fail);
    if (node.complete && node.naturalWidth === 0) fail();
    return () => node.removeEventListener('error', fail);
  }
</script>

<figure class={['item-photo', size === 'detail' ? 'item-photo-detail' : 'item-photo-thumbnail']}>
  <div class="item-photo-frame">
    {#if media && selected && !failed}
      {#key sourceKey}
        <img {@attach monitorImage} src={selected.url} {srcset}
          sizes={size === 'detail' ? '(max-width: 650px) 280px, (max-width: 1000px) 180px, 200px' : '(max-width: 650px) 88px, 128px'}
          width={selected.width} height={selected.height} alt={media.alt}
          loading={size === 'detail' ? 'eager' : 'lazy'} decoding="async"
          fetchpriority={size === 'detail' ? 'high' : 'auto'} data-testid="item-photo" />
      {/key}
    {:else}
      <div class="item-photo-fallback" role="img" aria-label={`No photo available for ${itemName}`} data-testid="item-photo-fallback">
        <BasketMark size={size === 'detail' ? 54 : 34} />
      </div>
    {/if}
  </div>
  <figcaption>
    <span class="item-photo-label">{media && selected && !failed ? photoLabel : 'Photo unavailable'}</span>
    {#if size === 'detail'}
      {#if media}
        {#if media.kind === 'illustrative_photo'}
          <p class="item-photo-note">Representative photo. Origin, variety, grade, size and pack count are not verified by the image.</p>
        {:else}<p class="item-photo-note">Use the source description and quoted unit to identify the product. The photo does not confirm current stock or price.</p>{/if}
        <p class="item-photo-credit">“{media.title}” by {media.author}.
          <a href={media.source_url} target="_blank" rel="noreferrer">Photo source<span class="sr-only"> (opens in a new tab)</span></a>.
          <a href={media.license_url} target="_blank" rel="noreferrer">{media.license_name}<span class="sr-only"> (opens in a new tab)</span></a>.
          {media.changes}
        </p>
      {:else}<p class="item-photo-note">The exact source description and unit still identify this item.</p>{/if}
    {/if}
  </figcaption>
</figure>
