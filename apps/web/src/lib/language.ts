import { createContext } from 'svelte';
import translations from '../../../../configs/item_translations.json';
import type { Item } from './contracts';
import { formatDate } from './format';

export type Language = 'en' | 'ms';
export const languageCookie = 'bakul-language';
export const preferredLanguage = (value: string | undefined): Language => value === 'ms' ? 'ms' : 'en';
export const languageTag = (language: Language) => language === 'ms' ? 'ms-MY' : 'en-MY';

const englishNames = new Map(translations.map(entry => [entry.item_code, entry]));
type ItemIdentity = Pick<Item, 'item_code' | 'item' | 'unit'>;

const englishCategories: Readonly<Record<string, string>> = {
  'AYAM': 'Chicken', 'BAHAN LAUT': 'Seafood', 'BAHAN-BAHAN MINUMAN': 'Drink ingredients',
  'BAWANG': 'Onions and garlic', 'BERAS': 'Rice', 'BIHUN': 'Rice vermicelli',
  'BUAH-BUAHAN': 'Fruit', 'CILI KERING': 'Dried chillies', 'DAGING': 'Meat',
  'ESEN DAN RAGI': 'Flavouring and raising agents', 'GULA': 'Sugar', 'HASIL LAUT KERING': 'Dried seafood',
  'IKAN DALAM TIN': 'Canned fish', 'IKAN DARAT': 'Freshwater fish', 'KACANG': 'Nuts and pulses',
  'KELAPA': 'Coconut', 'KICAP DAN SOS': 'Soy sauce and condiments', 'KRIMER DAN SUSU TEPUNG': 'Creamer and milk powder',
  'LAMPIN PAKAI BUANG': 'Disposable nappies', 'MAKANAN BAYI': 'Baby food', 'MEE/KUETIAU': 'Fresh noodles',
  'MENTEGA': 'Butter', 'MI SEGERA': 'Instant noodles', 'MINYAK DAN LEMAK': 'Oils and fats',
  'PENJAGAAN DIRI': 'Personal care', 'PENJAGAAN RUMAH': 'Household care',
  'REMPAH RATUS (BERBUNGKUS)': 'Packaged spices', 'REMPAH RATUS (TIDAK BERBUNGKUS)': 'Loose spices',
  'SANTAN (KOTAK)': 'Carton coconut milk', 'SAPUAN (SPREADS)': 'Spreads', 'SAYUR-SAYURAN': 'Vegetables',
  'SUSU BAYI': 'Infant formula', 'TELUR': 'Eggs', 'TEPUNG': 'Flour', 'TERSEDIA MINUM': 'Ready-to-drink beverages',
  'UBI KENTANG': 'Potatoes',
};

const malayMessages: Readonly<Record<string, string>> = {
  'Check the search, comparison date and release, then start a new search.': 'Semak carian, tarikh perbandingan dan keluaran. Kemudian mulakan carian baharu.',
  'Choose today or an earlier comparison date.': 'Pilih hari ini atau tarikh perbandingan yang lebih awal.',
  'Choose a district from the pilot catalogue.': 'Pilih daerah dalam katalog.',
  'This search or release is no longer available. Start a new search.': 'Carian atau keluaran ini tidak lagi tersedia. Mulakan carian baharu.',
  'The item catalogue could not be loaded. Please try again.': 'Katalog tidak dapat dimuatkan. Sila cuba lagi.',
  'Choose a valid published release.': 'Pilih keluaran yang sah.',
  'Choose a valid catalogue item.': 'Pilih barang yang sah dalam katalog.',
  'Choose a 7-day or 30-day history window.': 'Pilih sejarah harga untuk 7 atau 30 hari.',
  'Choose a valid comparison date.': 'Pilih tarikh perbandingan yang sah.',
  'The recorded prices cannot be loaded right now. Please try again.': 'Rekod harga tidak dapat dimuatkan sekarang. Sila cuba lagi.',
  'Choose Johor Bahru or Kinta to compare prices in this pilot.': 'Pilih daerah yang tersedia untuk membandingkan harga.',
  'This item is not available in the pilot catalogue.': 'Barang ini tiada dalam katalog.',
  'Store prices could not be loaded. Please try again.': 'Harga kedai tidak dapat dimuatkan. Sila cuba lagi.',
  'Price history could not be loaded. Please try again.': 'Sejarah harga tidak dapat dimuatkan. Sila cuba lagi.',
  'The item details are inconsistent. Please try again.': 'Maklumat barang tidak sepadan. Sila cuba lagi.',
  'The forecast status could not be loaded or verified. Recorded prices and history remain separate.': 'Status ramalan tidak dapat dimuatkan atau disahkan. Rekod dan sejarah harga dipaparkan secara berasingan.',
  'Choose a valid pilot district, comparison date and release.': 'Pilih daerah, tarikh perbandingan dan keluaran yang sah.',
  'Evaluation results could not be loaded or verified. Recorded-price services are separate.': 'Keputusan penilaian tidak dapat dimuatkan atau disahkan. Perkhidmatan rekod harga adalah berasingan.',
  'Source freshness and coverage are temporarily unavailable. The evaluation report remains independent.': 'Maklumat tarikh dan liputan sumber tidak tersedia buat sementara. Laporan penilaian disediakan secara berasingan.',
  'Choose a pilot district and today or an earlier comparison date.': 'Pilih daerah dan tarikh perbandingan hari ini atau lebih awal.',
  'Item coverage could not be verified for this release and date.': 'Liputan barang tidak dapat disahkan untuk keluaran dan tarikh ini.',
  'Reviewed-location coverage could not be verified for this release.': 'Liputan lokasi yang disemak tidak dapat disahkan untuk keluaran ini.',
  'This saved basket could not be read. Add your items again.': 'Bakul yang disimpan tidak dapat dibaca. Tambah semula barang anda.',
  'Browser storage could not be read. Your basket is available for this visit.': 'Storan pelayar tidak dapat dibaca. Bakul tersedia untuk lawatan ini sahaja.',
  'Your basket could not be saved on this device. Keep this tab open to continue.': 'Bakul anda tidak dapat disimpan pada peranti ini. Biarkan tab ini terbuka untuk meneruskan.',
  'This saved item changed. Remove it from your basket and add it again.': 'Maklumat barang yang disimpan telah berubah. Keluarkan barang daripada bakul dan tambah semula.',
  'Your basket can hold up to 50 different items.': 'Bakul anda boleh memuatkan sehingga 50 jenis barang.',
  'Each item can have a quantity up to 100.': 'Kuantiti maksimum ialah 100 bagi setiap barang.',
  'Use a plain quantity from 0.01 to 100, with at most two decimal places.': 'Masukkan kuantiti antara 0.01 hingga 100 dengan maksimum dua tempat perpuluhan.',
  'Browser storage is unavailable. Your basket works here, but will not survive a reload.': 'Storan pelayar tidak tersedia. Bakul anda boleh digunakan di sini sehingga halaman dimuat semula.',
  'This item could not be added.': 'Barang ini tidak dapat ditambah.',
  'Check the quantity.': 'Semak kuantiti.',
};

export function displayItemName(item: ItemIdentity, language: Language): string {
  if (language === 'ms') return item.item;
  const entry = englishNames.get(item.item_code);
  return entry && entry.item === item.item && entry.unit === item.unit ? entry.en : item.item;
}

type LanguageContext = ReturnType<typeof makeLanguage>;
const [readLanguage, setLanguage] = createContext<LanguageContext>();

function makeLanguage(current: () => Language) {
  return {
    current,
    t: (english: string, malay: string) => current() === 'ms' ? malay : english,
    name: (item: ItemIdentity) => displayItemName(item, current()),
    category: (source: string) => current() === 'en' && Object.hasOwn(englishCategories, source) ? englishCategories[source] : source,
    message: (source: string | null | undefined) => source && current() === 'ms' && Object.hasOwn(malayMessages, source) ? malayMessages[source] : source,
    date: (value: string, includeYear = false) => formatDate(value, includeYear, languageTag(current())),
  };
}

export function provideLanguage(current: () => Language) { setLanguage(makeLanguage(current)); }
export function useLanguage() { return readLanguage(); }
