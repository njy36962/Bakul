import { redirect } from '@sveltejs/kit';
import { languageCookie } from '#lib/language.ts';
import type { RequestHandler } from './$types';

export const POST: RequestHandler = async ({ cookies, request, url }) => {
  const fields = await request.formData();
  const language = fields.get('language');
  if (language === 'en' || language === 'ms') {
    cookies.set(languageCookie, language, {
      path: '/', sameSite: 'lax', httpOnly: true, maxAge: 60 * 60 * 24 * 365,
    });
  }
  const current = fields.get('current');
  let target = url.origin + '/';
  if (typeof current === 'string' && current.startsWith('/')) {
    const candidate = URL.parse(current, url.origin);
    if (candidate?.origin === url.origin) target = candidate.href;
  }
  redirect(303, target);
};
