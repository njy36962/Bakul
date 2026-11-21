<script lang="ts">
  import type { Catalogue } from '#lib/contracts.ts';

  let { categories, value, onchange }: {
    categories: Catalogue['categories']; value: string; onchange: (event: Event) => void;
  } = $props();

  const departments: Record<string, string> = {
    'BARANGAN SEGAR': 'Fresh food and produce',
    'BARANGAN BERBUNGKUS': 'Packaged goods',
    'BARANGAN KERING': 'Dry goods',
    'MINUMAN': 'Drinks',
    'PRODUK KEBERSIHAN': 'Personal and household care',
    'SUSU DAN BARANGAN BAYI': 'Baby products',
  };
  const alphabet = new Intl.Collator('en-MY');
  const categoryGroups = $derived.by(() => {
    const groups: Record<string, Catalogue['categories']> = Object.create(null);
    for (const group of Object.keys(departments)) groups[group] = [];
    const sorted = [...categories].sort((a, b) => alphabet.compare(a.category, b.category));
    for (const category of sorted) {
      (groups[category.item_group ?? ''] ??= []).push(category);
    }
    return Object.entries(groups).filter(([, entries]) => entries.length > 0);
  });
</script>

<select id="catalogue-category" name="category" {value} {onchange}>
  <option value="">All categories</option>
  {#each categoryGroups as [group, entries] (group)}
    <optgroup label={Object.hasOwn(departments, group) ? departments[group] : (group || 'Other categories')}>
      {#each entries as category (category.category)}
        <option value={category.category}>{category.category} ({category.total})</option>
      {/each}
    </optgroup>
  {/each}
</select>
