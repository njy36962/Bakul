import { languageCookie, preferredLanguage } from '#lib/language.ts';
import type { LayoutServerLoad } from './$types';

export const load: LayoutServerLoad = ({ cookies }) => ({
  language: preferredLanguage(cookies.get(languageCookie)),
});
