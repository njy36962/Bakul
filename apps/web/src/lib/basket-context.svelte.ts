import { getContext, setContext } from 'svelte';
import type { Item } from '#lib/contracts.ts';
import { addLine, readBasket, setQuantity, writeBasket, type SavedLine } from '#lib/basket-storage.ts';

const basketKey = Symbol('bakul-basket');

export class BasketState {
  lines = $state<SavedLine[]>([]);
  ready = $state(false);
  notice = $state<string | null>(null);
  revision = $state(0);
  private storage: Storage | null = null;

  initialize(): void {
    try {
      this.storage = window.localStorage;
      const saved = readBasket(this.storage);
      this.lines = saved.lines;
      this.notice = saved.notice;
    } catch {
      this.notice = 'Browser storage is unavailable. Your basket works here, but will not survive a reload.';
    }
    this.ready = true;
    this.revision++;
  }

  private save(): void {
    this.revision++;
    this.notice = this.storage ? writeBasket(this.storage, this.lines) :
      'Browser storage is unavailable. Your basket works here, but will not survive a reload.';
  }

  add(item: Item): boolean {
    if (!this.ready) return false;
    try { this.lines = addLine(this.lines, item); this.save(); return true; }
    catch (error) { this.notice = error instanceof Error ? error.message : 'This item could not be added.'; return false; }
  }

  update(code: number, quantity: string): boolean {
    this.revision++;
    try { this.lines = setQuantity(this.lines, code, quantity); this.save(); return true; }
    catch (error) { this.notice = error instanceof Error ? error.message : 'Check the quantity.'; return false; }
  }

  remove(code: number): void { this.lines = this.lines.filter((line) => line.item_code !== code); this.save(); }
}

export function createBasketContext(): BasketState { return setContext(basketKey, new BasketState()); }
export function getBasketContext(): BasketState { return getContext<BasketState>(basketKey); }
