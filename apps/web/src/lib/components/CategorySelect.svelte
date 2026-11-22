<script lang="ts">
  import type { Catalogue } from '#lib/contracts.ts';
  import { languageTag, useLanguage } from '#lib/language.ts';

  let { categories, value, onchange }: {
    categories: Catalogue['categories']; value: string; onchange: (event: Event) => void;
  } = $props();

  const { current, t, category: categoryName } = useLanguage();

  const departments = $derived<Record<string, string>>({
    'BARANGAN SEGAR': t('Fresh food and produce', 'Barangan segar'),
    'BARANGAN BERBUNGKUS': t('Packaged goods', 'Barangan berbungkus'),
    'BARANGAN KERING': t('Dry goods', 'Barangan kering'),
    'MINUMAN': t('Drinks', 'Minuman'),
    'PRODUK KEBERSIHAN': t('Personal and household care', 'Penjagaan diri dan rumah'),
    'SUSU DAN BARANGAN BAYI': t('Baby products', 'Susu dan barangan bayi'),
  });
  const alphabet = $derived(new Intl.Collator(languageTag(current())));
  const categoryGroups = $derived.by(() => {
    const groups: Record<string, Catalogue['categories']> = Object.create(null);
    for (const group of Object.keys(departments)) groups[group] = [];
    const sorted = [...categories].sort((a, b) => alphabet.compare(categoryName(a.category), categoryName(b.category)));
    for (const category of sorted) {
      (groups[category.item_group ?? ''] ??= []).push(category);
    }
    return Object.entries(groups).filter(([, entries]) => entries.length > 0);
  });
</script>

<select id="catalogue-category" name="category" {value} {onchange}>
  <option value="">{t('All categories', 'Semua kategori')}</option>
  {#each categoryGroups as [group, entries] (group)}
    <optgroup label={Object.hasOwn(departments, group) ? departments[group] : (group || t('Other categories', 'Kategori lain'))}>
      {#each entries as category (category.category)}
        <option value={category.category}>{categoryName(category.category)} ({category.total})</option>
      {/each}
    </optgroup>
  {/each}
</select>
