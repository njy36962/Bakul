<script lang="ts">
  import { onDestroy } from 'svelte';
  import { ZodError } from 'zod';
  import { storeLocationsSchema, type NearbyRequest, type StoreLocations } from '#lib/contracts.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, date } = useLanguage();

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
    if (!releaseId) { listProblem = t("A current data release is needed to load reviewed starting stores.", "Keluaran data terkini diperlukan untuk memuatkan kedai yang disemak."); return; }
    const generation = ++listGeneration;
    controller?.abort();
    const request = new AbortController(); controller = request;
    listPending = true; listProblem = '';
    try {
      const query = new URLSearchParams({district, release_id: releaseId});
      const response = await fetch(`/basket/store-locations?${query}`, {signal: request.signal, cache: 'no-store'});
      if (!response.ok) throw new Error(t("Reviewed starting stores could not be loaded. Try again or use your device location.", "Kedai yang disemak tidak dapat dimuatkan. Cuba lagi atau gunakan lokasi peranti."));
      const parsed = storeLocationsSchema.parse(await response.json());
      if (parsed.release_id !== releaseId || parsed.district.district_id !== district) throw new Error(t("The location list did not match this comparison. Try again.", "Senarai lokasi tidak sepadan dengan perbandingan ini. Sila cuba lagi."));
      if (!disposed && enabled && generation === listGeneration) locations = parsed;
    } catch (error) {
      if (!disposed && enabled && generation === listGeneration && !request.signal.aborted)
        listProblem = error instanceof Error && !(error instanceof ZodError) ? error.message : t("Reviewed starting stores could not be loaded.", "Kedai permulaan yang disemak tidak dapat dimuatkan.");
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
    if (!navigator.geolocation) { geoMessage = t("This browser cannot share a location. Choose a reviewed starting store instead.", "Pelayar ini tidak boleh berkongsi lokasi. Pilih kedai permulaan yang disemak."); publish(); return; }
    geoPending = true; geoMessage = t("Finding your location…", "Mencari lokasi anda…"); publish();
    navigator.geolocation.getCurrentPosition((position) => {
      if (disposed || !enabled || generation !== geoGeneration) return;
      const {latitude, longitude} = position.coords;
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
        geoPending = false; geoMessage = t("Your location could not be verified. Choose a reviewed starting store instead.", "Lokasi anda tidak dapat disahkan. Pilih kedai permulaan yang disemak."); publish(); return;
      }
      point = {latitude, longitude}; locationLabel = t("Using your device location", "Menggunakan lokasi peranti anda"); geoMessage = ''; geoPending = false; publish();
    }, (error) => {
      if (disposed || !enabled || generation !== geoGeneration) return;
      geoPending = false;
      geoMessage = error.code === 1 ? t("Location access was denied. Choose a reviewed starting store instead.", "Akses lokasi ditolak. Pilih kedai permulaan yang disemak.") :
        error.code === 3 ? t("The location request timed out. Try again or choose a reviewed starting store.", "Masa permintaan lokasi tamat. Cuba lagi atau pilih kedai permulaan yang disemak.") :
        t("Your location is unavailable. Choose a reviewed starting store instead.", "Lokasi anda tidak tersedia. Pilih kedai permulaan yang disemak.");
      publish();
    }, {enableHighAccuracy: false, timeout: 12_000, maximumAge: 0});
  }

  function chooseStore(event: Event): void {
    if (!(event.currentTarget instanceof HTMLSelectElement)) return;
    stopDeviceRequest(); manualCode = event.currentTarget.value; geoMessage = '';
    const store = locations?.locations.find((location) => String(location.premise_code) === manualCode);
    point = store ? {latitude: store.latitude, longitude: store.longitude} : null;
    locationLabel = store ? `${t('Starting from', 'Bermula dari')} ${store.premise}${store.precision === 'approximate' ? t(' (estimated location)', ' (lokasi anggaran)') : ''}` : '';
    publish();
  }

  function changeRadius(event: Event): void {
    if (!(event.currentTarget instanceof HTMLInputElement)) return;
    if (geoPending) geoMessage = t("Radius changed. Choose Use my location again or select a starting store.", "Radius telah berubah. Pilih Guna lokasi saya sekali lagi atau pilih kedai permulaan.");
    stopDeviceRequest(); radius = Number(event.currentTarget.value) as 3 | 5 | 10; publish();
  }

  onDestroy(() => { disposed = true; ++geoGeneration; ++listGeneration; controller?.abort(); });
</script>

<section class="nearby-panel" aria-labelledby="nearby-heading">
  <label class="nearby-toggle"><input type="checkbox" checked={enabled} onchange={toggle} /><span id="nearby-heading">{t("Nearby stores", "Kedai berdekatan")} <span class="nearby-optional">{t("Optional", "Pilihan")}</span></span></label>
  {#if enabled}
    <div class="nearby-options">
      <p class="nearby-explanation">{t("Choose a starting point in your selected district. Your location stays in this tab and is sent only when you compare; it is not saved in your basket.", "Pilih lokasi permulaan dalam daerah pilihan anda. Lokasi kekal dalam tab ini dan hanya dihantar ketika anda membandingkan harga. Lokasi tidak disimpan dalam bakul.")}</p>
      <button class="button secondary nearby-device-button" type="button" onclick={useDevice}>{geoPending ? t("Find my location again", "Cari semula lokasi saya") : t("Use my location", "Guna lokasi saya")}</button>
      {#if geoMessage}<p class="nearby-feedback" role="status">{geoMessage}</p>{/if}
      <div><label for="nearby-starting-store">{t("Or choose a starting store", "Atau pilih kedai permulaan")}</label><select id="nearby-starting-store" value={manualCode} onchange={chooseStore} disabled={listPending || !locations?.locations.length}>
        <option value="">{listPending ? t("Loading reviewed stores…", "Memuatkan kedai yang disemak…") : t("Choose a starting store", "Pilih kedai permulaan")}</option>
        {#each locations?.locations ?? [] as store (store.premise_code)}<option value={String(store.premise_code)}>{store.premise}{store.precision === 'approximate' ? t(' (estimated)', ' (anggaran)') : ''}</option>{/each}
      </select></div>
      {#if listPending}<p class="nearby-feedback" role="status">{t("Loading reviewed starting stores…", "Memuatkan kedai permulaan yang disemak…")}</p>
      {:else if listProblem}<div class="nearby-list-error" role="alert"><p>{listProblem}</p><button class="button secondary" type="button" onclick={() => loadLocations()}>{t("Retry reviewed stores", "Cuba muatkan semula kedai")}</button></div>
      {:else if locations}
        <p class="nearby-coverage">
          {t(`${locations.locations.length} of ${locations.total_stores} district stores have locations.`, `${locations.locations.length} daripada ${locations.total_stores} kedai dalam daerah ini mempunyai lokasi.`)}
          {#if locations.estimated_count}
            {t(locations.estimated_count === 1 ? 'One store has an estimated location.' : `${locations.estimated_count} stores have estimated locations.`, `${locations.estimated_count} kedai mempunyai lokasi anggaran.`)}
          {:else if !locations.locations.length}
            {t('Use your device location, or turn Nearby stores off to compare the whole district.', 'Gunakan lokasi peranti atau matikan Kedai berdekatan untuk membandingkan seluruh daerah.')}
          {/if}
        </p>
      {/if}
      {#if locationLabel}<p class="nearby-selected" role="status">{locationLabel}</p>{/if}
      {#if selected}<details class="nearby-location-source"><summary>{t('Starting-store location source', 'Sumber lokasi kedai permulaan')}</summary><p>{selected.address ?? t('Address not supplied', 'Alamat tidak tersedia')}</p><p>{date(selected.reviewed_on, true)} · {selected.precision === 'approximate' ? t('Estimated location', 'Lokasi anggaran') : selected.precision === 'entrance' ? t('Entrance location', 'Lokasi pintu masuk') : t('Building location', 'Lokasi bangunan')}.</p><a href={selected.source_url} target="_blank" rel="noreferrer">{selected.source_name}<span class="sr-only">{t(' (opens in a new tab)', ' (dibuka dalam tab baharu)')}</span></a></details>{/if}
      <fieldset class="nearby-radius"><legend>{t("Search radius", "Radius carian")}</legend>{#each [3, 5, 10] as distance (distance)}<label><input type="radio" name="nearby-radius" value={distance} checked={radius === distance} onchange={changeRadius} /><span>{distance} km</span></label>{/each}</fieldset>
      <p class="nearby-explanation">{t("Compare stores in this district using straight-line distance. Estimated locations can affect which stores appear.", "Bandingkan kedai dalam daerah ini berdasarkan jarak garis lurus. Lokasi anggaran boleh mempengaruhi kedai yang dipaparkan.")}</p>
    </div>
  {/if}
</section>
