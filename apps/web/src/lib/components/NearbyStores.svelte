<script lang="ts">
  import { onDestroy } from 'svelte';
  import { storeLocationsSchema, type NearbyRequest, type StoreLocations } from '#lib/contracts.ts';
  import { formatDate } from '#lib/format.ts';

  let { district, releaseId, onchange }: {
    district: string; releaseId: string | null;
    onchange: (state: { enabled: boolean; origin: NearbyRequest | null; pending: boolean }) => void;
  } = $props();
  let enabled = $state(false);
  let radius = $state<3 | 5 | 10>(5);
  let point = $state<{ latitude: number; longitude: number } | null>(null);
  let manualCode = $state('');
  let locationLabel = $state('');
  let geoPending = $state(false);
  let geoMessage = $state('');
  let locations = $state<StoreLocations | null>(null);
  let listPending = $state(false);
  let listProblem = $state('');
  let geoGeneration = 0;
  let listGeneration = 0;
  let disposed = false;
  let controller: AbortController | null = null;
  const selected = $derived(locations?.locations.find((location) => String(location.premise_code) === manualCode));

  function publish(): void { onchange({ enabled, origin: enabled && point ? {...point, radius_km: radius} : null, pending: geoPending }); }
  function stopDeviceRequest(): void { ++geoGeneration; geoPending = false; }

  async function loadLocations(): Promise<void> {
    if (!releaseId) { listProblem = 'A current data release is needed to load reviewed starting stores.'; return; }
    const generation = ++listGeneration;
    controller?.abort();
    const request = new AbortController(); controller = request;
    listPending = true; listProblem = '';
    try {
      const query = new URLSearchParams({district, release_id: releaseId});
      const response = await fetch(`/basket/store-locations?${query}`, {signal: request.signal, cache: 'no-store'});
      if (!response.ok) throw new Error('Reviewed starting stores could not be loaded. Try again or use your device location.');
      const parsed = storeLocationsSchema.parse(await response.json());
      if (parsed.release_id !== releaseId || parsed.district.district_id !== district) throw new Error('The location list did not match this comparison. Try again.');
      if (!disposed && enabled && generation === listGeneration) locations = parsed;
    } catch (error) {
      if (!disposed && enabled && generation === listGeneration && !request.signal.aborted)
        listProblem = error instanceof Error ? error.message : 'Reviewed starting stores could not be loaded.';
    } finally { if (!disposed && generation === listGeneration) { listPending = false; controller = null; } }
  }

  function toggle(event: Event): void {
    if (!(event.currentTarget instanceof HTMLInputElement)) return;
    enabled = event.currentTarget.checked;
    stopDeviceRequest(); point = null; manualCode = ''; locationLabel = ''; geoMessage = '';
    if (enabled) { if (!locations) void loadLocations(); }
    else { ++listGeneration; controller?.abort(); controller = null; listPending = false; }
    publish();
  }

  function useDevice(): void {
    stopDeviceRequest();
    const generation = geoGeneration;
    point = null; manualCode = ''; locationLabel = ''; geoMessage = '';
    if (!navigator.geolocation) { geoMessage = 'This browser cannot share a location. Choose a reviewed starting store instead.'; publish(); return; }
    geoPending = true; geoMessage = 'Finding your location…'; publish();
    navigator.geolocation.getCurrentPosition((position) => {
      if (disposed || !enabled || generation !== geoGeneration) return;
      const {latitude, longitude} = position.coords;
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
        geoPending = false; geoMessage = 'Your location could not be verified. Choose a reviewed starting store instead.'; publish(); return;
      }
      point = {latitude, longitude}; locationLabel = 'Using your device location'; geoMessage = ''; geoPending = false; publish();
    }, (error) => {
      if (disposed || !enabled || generation !== geoGeneration) return;
      geoPending = false;
      geoMessage = error.code === 1 ? 'Location access was denied. Choose a reviewed starting store instead.' :
        error.code === 3 ? 'The location request timed out. Try again or choose a reviewed starting store.' :
        'Your location is unavailable. Choose a reviewed starting store instead.';
      publish();
    }, {enableHighAccuracy: false, timeout: 12_000, maximumAge: 0});
  }

  function chooseStore(event: Event): void {
    if (!(event.currentTarget instanceof HTMLSelectElement)) return;
    stopDeviceRequest(); manualCode = event.currentTarget.value; geoMessage = '';
    const store = locations?.locations.find((location) => String(location.premise_code) === manualCode);
    point = store ? {latitude: store.latitude, longitude: store.longitude} : null;
    locationLabel = store ? `Starting from ${store.premise}` : '';
    publish();
  }

  function changeRadius(event: Event): void {
    if (!(event.currentTarget instanceof HTMLInputElement)) return;
    if (geoPending) geoMessage = 'Radius changed. Choose Use my location again or select a starting store.';
    stopDeviceRequest(); radius = Number(event.currentTarget.value) as 3 | 5 | 10; publish();
  }

  onDestroy(() => { disposed = true; ++geoGeneration; ++listGeneration; controller?.abort(); });
</script>

<section class="nearby-panel" aria-labelledby="nearby-heading">
  <label class="nearby-toggle"><input type="checkbox" checked={enabled} onchange={toggle} /><span id="nearby-heading">Nearby stores <span class="nearby-optional">Optional</span></span></label>
  {#if enabled}
    <div class="nearby-options">
      <p class="nearby-explanation">Choose a starting point in your selected district. Your location stays in this tab and is sent only when you compare; it is not saved in your basket.</p>
      <button class="button secondary nearby-device-button" type="button" onclick={useDevice}>{geoPending ? 'Find my location again' : 'Use my location'}</button>
      {#if geoMessage}<p class="nearby-feedback" role="status">{geoMessage}</p>{/if}
      <div><label for="nearby-starting-store">Or choose a reviewed starting store</label><select id="nearby-starting-store" value={manualCode} onchange={chooseStore} disabled={listPending || !locations?.locations.length}>
        <option value="">{listPending ? 'Loading reviewed stores…' : 'Choose a starting store'}</option>
        {#each locations?.locations ?? [] as store (store.premise_code)}<option value={String(store.premise_code)}>{store.premise}</option>{/each}
      </select></div>
      {#if listPending}<p class="nearby-feedback" role="status">Loading reviewed starting stores…</p>
      {:else if listProblem}<div class="nearby-list-error" role="alert"><p>{listProblem}</p><button class="button secondary" type="button" onclick={() => loadLocations()}>Retry reviewed stores</button></div>
      {:else if locations}<p class="nearby-coverage">{locations.verified_count} of {locations.total_stores} district stores have reviewed locations; {locations.excluded_count} are excluded from nearby comparisons.{locations.verified_count === 0 ? ' Use your device location, or turn Nearby stores off to compare the whole district.' : ''}</p>{/if}
      {#if locationLabel}<p class="nearby-selected" role="status">{locationLabel}</p>{/if}
      {#if selected}<details class="nearby-location-source"><summary>Starting-store location source</summary><p>{selected.address ?? 'Address not supplied'}</p><p>Reviewed {formatDate(selected.reviewed_on, true)} · {selected.precision === 'entrance' ? 'Entrance location' : 'Building location'}.</p><a href={selected.source_url} target="_blank" rel="noreferrer">{selected.source_name}<span class="sr-only"> (opens in a new tab)</span></a></details>{/if}
      <fieldset class="nearby-radius"><legend>Search radius</legend>{#each [3, 5, 10] as distance (distance)}<label><input type="radio" name="nearby-radius" value={distance} checked={radius === distance} onchange={changeRadius} /><span>{distance} km</span></label>{/each}</fieldset>
      <p class="nearby-explanation">Only reviewed stores inside this district and radius are compared. Straight-line distance excludes driving time, tolls, delivery costs and stock availability.</p>
    </div>
  {/if}
</section>
