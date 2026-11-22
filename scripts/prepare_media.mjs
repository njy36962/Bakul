// Build reviewed local image variants. Network acquisition is a separate manual review step.
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { resolve, dirname, relative, isAbsolute } from 'node:path';
import { createHash } from 'node:crypto';
import sharp from 'sharp';

const workspace = resolve(import.meta.dirname, '..');
const sourceRoot = resolve(workspace, 'data/media/sources');
const outputRoot = resolve(workspace, 'apps/web/static/media');
const prefix = process.argv.includes('--nationwide') ? 'nationwide_' : '';
const sources = JSON.parse(await readFile(resolve(workspace, `configs/${prefix}media_sources.json`), 'utf8'));
const verify = process.argv.includes('--verify');
const sha = (bytes) => createHash('sha256').update(bytes).digest('hex');
const inside = (root, path) => { const part = relative(root, path); return !part.startsWith('..') && !isAbsolute(part); };
const items = [];
for (const source of sources.items) {
  const sourcePath = resolve(workspace, source.source_file);
  if (!inside(sourceRoot, sourcePath)) throw new Error('Source path escapes local image storage');
  const input = await readFile(sourcePath);
  if (sha(input) !== source.source_sha256) throw new Error(`Source hash mismatch for ${source.item_code}`);
  const metadata = await sharp(input, { limitInputPixels: 40_000_000 }).metadata();
  // The official PriceCatcher reference images are published as 200px thumbnails.
  const officialPng = source.license_name === 'KPDN permission for Bakul' && metadata.format === 'png' &&
    source.source_download_url === `https://myharga.kpdn.gov.my/myharga/mobile/apps/${source.item_code}.png`;
  if (!['jpeg', 'png', 'webp'].includes(metadata.format) || metadata.pages > 1 || !metadata.width || metadata.width < (officialPng ? 160 : 400))
    throw new Error(`Unsupported or undersized source for ${source.item_code}`);
  const crop = source.crop;
  if (crop && (![crop.left, crop.top, crop.width, crop.height].every(Number.isInteger) ||
    crop.left < 0 || crop.top < 0 || crop.width < 400 || crop.height <= 0 ||
    crop.left + crop.width > metadata.width || crop.top + crop.height > metadata.height)) {
    throw new Error(`Invalid reviewed crop for ${source.item_code}`);
  }
  const maxWidth = Math.min(800, crop?.width ?? metadata.width);
  const widths = [...new Set([160, 320, maxWidth].filter((width) => width <= maxWidth))];
  const variants = [];
  for (const width of widths) {
    let encoded;
    for (const quality of [78, 68, 58, 48]) {
      const photo = sharp(input, { limitInputPixels: 40_000_000 });
      if (crop) photo.extract(crop);
      const resize = crop
        ? { width, height: width, fit: 'contain', background: '#f4f7fb', withoutEnlargement: true }
        : { width, withoutEnlargement: true };
      encoded = await photo.autoOrient().resize(resize).webp({ quality, effort: 6 })
        .toBuffer({ resolveWithObject: true });
      if (encoded.info.size <= 150_000) break;
    }
    const { data, info } = encoded;
    const digest = sha(data);
    const object_key = `items/${source.item_code}/${source.source_sha256.slice(0, 16)}/${width}-${digest.slice(0, 12)}.webp`;
    const target = resolve(outputRoot, object_key);
    if (!inside(outputRoot, target)) throw new Error('Output path escapes static media root');
    if (verify) {
      if (sha(await readFile(target)) !== digest) throw new Error(`Variant differs: ${object_key}`);
    } else {
      await mkdir(dirname(target), { recursive: true });
      await writeFile(target, data);
    }
    if (info.size > 500_000) throw new Error(`Variant exceeds media byte limit: ${object_key}`);
    variants.push({ object_key, width: info.width, height: info.height, bytes: info.size, sha256: digest });
  }
  items.push({ item_code: source.item_code, expected_item: source.expected_item,
    expected_unit: source.expected_unit, asset: {
      kind: 'illustrative_photo', alt: source.alt, title: source.title, author: source.author,
      source_url: source.source_url, license_name: source.license_name, license_url: source.license_url,
      changes: crop
        ? 'Cropped to the reviewed specimen, framed on a neutral background, resized and converted to WebP; no subject retouching.'
        : 'Resized, orientation normalised, metadata removed and converted to WebP; no subject retouching or crop.',
      source_sha256: source.source_sha256, reviewed_on: source.reviewed_on,
      review_note: source.review_note, variants,
    } });
}
const result = JSON.stringify({ version: 1, items }, null, 2) + '\n';
const manifest = resolve(workspace, `configs/${prefix}media_manifest.json`);
if (verify) {
  if (await readFile(manifest, 'utf8') !== result) throw new Error('Manifest differs from source records and locked processing');
} else await writeFile(manifest, result);
const variants = items.flatMap((item) => item.asset.variants);
console.log(JSON.stringify({ mode: verify ? 'verified' : 'built', items: items.length,
  variants: variants.length, total_bytes: variants.reduce((sum, variant) => sum + variant.bytes, 0),
  largest_variant_bytes: Math.max(...variants.map((variant) => variant.bytes)),
  sharp: sharp.versions.sharp }, null, 2));
