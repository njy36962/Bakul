import { z } from 'zod';
import type { Item } from './contracts.ts';

// Keep saved baskets accessible to both old and new versions.
export const BASKET_KEY = 'bakul.basket.v1';
export const quantitySchema = z.string().regex(/^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,2})?$/)
  .refine(value => Number(value) > 0 && Number(value) <= 100, 'Use a quantity from 0.01 to 100');
export const savedLineSchema = z.object({
  item_code: z.number().int().positive().max(Number.MAX_SAFE_INTEGER),
  item: z.string().min(1).max(500), unit: z.string().min(1).max(100), quantity: quantitySchema,
}).strict();
const savedBasketSchema = z.object({version: z.literal(1), lines: z.array(savedLineSchema).max(50)}).strict()
  .refine(value => new Set(value.lines.map(line => line.item_code)).size === value.lines.length);
export type SavedLine = z.infer<typeof savedLineSchema>;
type StorageAccess = Pick<Storage, 'getItem' | 'setItem'>;

export function readBasket(storage: StorageAccess): {lines: SavedLine[]; notice: string | null} {
  try {
    const raw = storage.getItem(BASKET_KEY);
    if (!raw) return {lines: [], notice: null};
    if (raw.length > 100_000) throw new Error('Oversize basket');
    const parsed = savedBasketSchema.safeParse(JSON.parse(raw));
    if (!parsed.success) return {lines: [], notice: 'This saved basket could not be read. Add your items again.'};
    return {lines: parsed.data.lines, notice: null};
  } catch {
    return {lines: [], notice: 'Browser storage could not be read. Your basket is available for this visit.'};
  }
}

export function writeBasket(storage: StorageAccess, lines: SavedLine[]): string | null {
  try {
    storage.setItem(BASKET_KEY, JSON.stringify(savedBasketSchema.parse({version: 1, lines})));
    return null;
  } catch {
    return 'Your basket could not be saved on this device. Keep this tab open to continue.';
  }
}

export function addLine(lines: SavedLine[], item: Item): SavedLine[] {
  const previous = lines.find(line => line.item_code === item.item_code);
  if (previous && (previous.item !== item.item || previous.unit !== item.unit))
    throw new Error('This saved item changed. Remove it from your basket and add it again.');
  if (!previous && lines.length >= 50) throw new Error('Your basket can hold up to 50 different items.');
  const quantity = previous ? ((Math.round(Number(previous.quantity) * 100) + 100) / 100).toFixed(2) : '1';
  if (!quantitySchema.safeParse(quantity).success) throw new Error('Each item can have a quantity up to 100.');
  const next = {item_code: item.item_code, item: item.item, unit: item.unit, quantity};
  return previous ? lines.map(line => line.item_code === item.item_code ? next : line) : [...lines, next];
}

export function setQuantity(lines: SavedLine[], code: number, quantity: string): SavedLine[] {
  if (!quantitySchema.safeParse(quantity).success) throw new Error('Use a plain quantity from 0.01 to 100, with at most two decimal places.');
  return lines.map(line => line.item_code === code ? {...line, quantity} : line);
}
