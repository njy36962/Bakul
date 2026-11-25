<script lang="ts">
  import { isStateArea, type District } from '#lib/contracts.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t } = useLanguage();

  let { id, districts, value, onchange }: {
    id: string; districts: District[]; value: string; onchange?: (event: Event) => void;
  } = $props();

  const alphabet = new Intl.Collator('en-MY');
  const states = $derived.by(() => {
    const sorted = [...districts].sort((a, b) =>
      alphabet.compare(a.state, b.state) ||
      Number(isStateArea(b.district_id)) - Number(isStateArea(a.district_id)) ||
      alphabet.compare(a.district, b.district));
    const groups: Record<string, District[]> = Object.create(null);
    for (const district of sorted) {
      (groups[district.state] ??= []).push(district);
    }
    return Object.entries(groups);
  });
</script>

<select {id} name="district" {value} {onchange} disabled={districts.length === 0}>
  {#if districts.length === 0}<option value="">{t('Areas temporarily unavailable', 'Senarai kawasan tidak tersedia buat sementara')}</option>{/if}
  {#each states as [state, places] (state)}
    <optgroup label={state}>
      {#each places as place (place.district_id)}
        <option value={place.district_id}>{isStateArea(place.district_id)
          ? t(`All of ${state}`, `Seluruh ${state}`)
          : `${place.district}, ${state}`}</option>
      {/each}
    </optgroup>
  {/each}
</select>
