import { json } from '@sveltejs/kit';
import { apiOrigin } from '#lib/api-origin.server.ts';
import { chatRequestSchema, chatResponseSchema } from '#lib/chat-contracts.ts';
import type { RequestHandler } from './$types';

export const POST: RequestHandler = async ({ request, fetch, url }) => {
  const fail = (message: string, status = 422) =>
    json({ error: { message } }, { status, headers: { 'cache-control': 'no-store' } });

  if (request.headers.get('origin') && request.headers.get('origin') !== url.origin) {
    return fail('Open Ask Bakul on this site to send a question.', 403);
  }
  if (!request.headers.get('content-type')?.startsWith('application/json')) {
    return fail('Send a JSON question.');
  }

  let body;
  try {
    const reader = request.body?.getReader();
    if (!reader) return fail('Enter a question first.');
    const chunks: Uint8Array[] = [];
    let size = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      if (size > 16_000) {
        await reader.cancel();
        return fail('That message is too long. Keep questions under 400 characters.');
      }
      chunks.push(value);
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.length;
    }
    body = chatRequestSchema.parse(JSON.parse(new TextDecoder().decode(bytes)));
  } catch {
    return fail('Enter a question up to 400 characters or select a suggested option.');
  }

  try {
    const response = await fetch(new URL('/api/v1/chat', apiOrigin), {
      method: 'POST',
      headers: { 'content-type': 'application/json', accept: 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(30_000),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => null);
      const safeStatus = [404, 422].includes(response.status) ? response.status : 503;
      const safeMessage = [404, 422].includes(response.status) && typeof error?.error?.message === 'string'
        ? error.error.message
        : 'Ask Bakul could not reach the price service right now. Please try again.';
      return fail(safeMessage, safeStatus);
    }

    const parsed = chatResponseSchema.parse(await response.json());
    return json(parsed, { headers: { 'cache-control': 'no-store' } });
  } catch {
    return fail('Ask Bakul could not reach the price service right now. Please try again.', 503);
  }
};
