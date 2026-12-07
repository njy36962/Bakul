import type { Handle } from '@sveltejs/kit/hooks';
import '#lib/api-origin.server.ts';
import { languageCookie, languageTag, preferredLanguage } from '#lib/language.ts';

export const handle: Handle = ({ event, resolve }) => {
  const language = preferredLanguage(event.cookies.get(languageCookie));
  return resolve(event, {
    transformPageChunk: ({ html }) => html.replace('%bakul-bijak.language%', languageTag(language)),
  });
};
