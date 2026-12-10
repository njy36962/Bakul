<script module lang="ts">
  const paths = {
    search: 'M21 21l-5.5-5.5M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0Z',
    check: 'm5 12 4 4L19 6',
    remove: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5m4-5v5',
    'arrow-down': 'M12 5v14m-6-6 6 6 6-6',
    'chevron-right': 'm9 6 6 6-6 6',
    plus: 'M5 12h14M12 5v14',
    minus: 'M5 12h14',
    storefront: 'M4 10v10h16V10M3 10l2-6h14l2 6M3 10c0 1.5 3 2.5 4.5 0 1.5 2.5 3 2.5 4.5 0 1.5 2.5 3 2.5 4.5 0 1.5 2.5 4.5 1.5 4.5 0M10 20v-6h4v6',
    image: 'M4 6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2ZM4 16l5-5 4 4 2-2 5 5M16 8h.01',
    send: 'M12 19V5m0 0-6 6m6-6 6 6',
    refresh: 'M4 12a8 8 0 0 1 13.7-5.6L20 8.5M20 4v4.5h-4.5M20 12a8 8 0 0 1-13.7 5.6L4 15.5M4 20v-4.5h4.5',
    stop: 'M7 7h10v10H7z',
  };
</script>

<script lang="ts">
  let { name, size = 16, class: className }: {
    name: keyof typeof paths;
    size?: number;
    class?: string;
  } = $props();
</script>

<svg class={className} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d={paths[name]} />
</svg>
