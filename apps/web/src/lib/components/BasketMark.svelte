<script lang="ts">
  let { size = 34 }: { size?: number } = $props();
</script>

<svg width={size} height={size} viewBox="0 0 40 40" fill="none" aria-hidden="true">
  <path d="M7 16H33L29.8 32H10.2L7 16Z" fill="currentColor" />
  <path d="M12 16L17 7M28 16L23 7" stroke="currentColor" stroke-width="3.6" stroke-linecap="round" />
  <path d="M16 22V27M24 22V27" stroke="var(--sun)" stroke-width="2.4" stroke-linecap="round" />
</svg>
