import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect,test,type Page} from '@playwright/test';

const saved=[{item_code:1,item:'AYAM BERSIH - STANDARD',unit:'1kg',quantity:'0.5'},
  {item_code:1110,item:'TELUR AYAM GRED B',unit:'30 biji',quantity:'1'}];
const output=resolve('../../.cache/browser-captures/store-brands');
async function seed(page:Page) {
  await page.addInitScript(lines=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines})),saved);
}
async function compare(page:Page) {
  await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.locator('.basket-results')).toBeVisible();
}
async function fit(page:Page) {expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);}
test.beforeEach(async({request})=>{
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'brands'}});
});

test('price rows use a row-height white badge and preserve source details',async({page})=>{
  await page.goto('/items/1');
  const rows=page.getByTestId('store-price-row');
  await expect(rows.first()).toContainText('MYDIN HYPERMARKET MUTIARA RINI');
  const logo=rows.first().getByTestId('store-logo');await expect(logo).toHaveAttribute('src',/chains\/mydin\/.*\/96-/);
  await logo.scrollIntoViewIfNeeded();
  await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
  const badge=await logo.locator('..').boundingBox();expect(badge?.width).toBe(44);expect(badge!.height).toBeGreaterThanOrEqual(44);
  expect(await logo.locator('..').evaluate(node=>getComputedStyle(node).backgroundColor)).toBe('rgb(255, 255, 255)');
  await expect(rows.nth(1).getByTestId('store-logo')).toHaveAttribute('src',/chains\/econsave\//);
  await expect(rows.nth(2).getByTestId('store-logo-fallback')).toBeVisible();
  await expect(rows.nth(3).getByTestId('store-logo-fallback')).toBeVisible();
  await expect(rows.first()).toContainText('6.79');
  await page.locator('#store-logo-credits > summary').click();
  await expect(page.locator('#store-logo-credits li')).toHaveCount(2);
  await expect(page.locator('#store-logo-credits')).toContainText('Public domain');
});

test('basket cards and selected stores retain logos, partial coverage and deduplicated credits',async({page,request})=>{
  await seed(page);await page.goto('/basket');await compare(page);
  const first=page.locator('.basket-store').first();
  await expect(first.locator('summary').getByTestId('store-logo')).toHaveAttribute('src',/chains\/mydin\//);
  await expect(first).toContainText('RM 17.00');
  await page.locator('.basket-theory-details summary').click();
  await expect(page.locator('.basket-selected-store').getByTestId('store-logo')).toHaveCount(1);
  await page.locator('#basket-store-logo-credits > summary').click();
  await expect(page.locator('#basket-store-logo-credits li')).toHaveCount(2);
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'brands-partial'}});
  await compare(page);
  await expect(page.locator('.basket-partial')).toHaveCount(2);
  await expect(page.locator('.basket-partial').first().getByTestId('store-logo')).toHaveAttribute('src',/chains\/mydin\//);
  await expect(page.locator('.basket-partial').first()).toContainText('Subtotal');
  await page.locator('.basket-partial summary').first().click();
  await expect(page.locator('.basket-partial .basket-missing li').first()).toBeVisible();
});

test('broken logos fall back while item photos, prices and basket controls remain usable',async({page})=>{
  await seed(page);await page.route('**/media/chains/**/*.webp',route=>route.abort('failed'));
  await page.goto('/items/1');
  await expect(page.getByTestId('store-price-row').first().getByTestId('store-logo-fallback')).toBeVisible();
  await expect(page.locator('.hero-price')).toContainText('6.79');
  await expect(page.getByTestId('item-photo')).toBeVisible();
  await page.goto('/basket');await compare(page);
  await expect(page.locator('.basket-store').first().getByTestId('store-logo-fallback')).toBeVisible();
  await expect(page.locator('.basket-store').first()).toContainText('RM 17.00');
  await page.getByLabel('Quantity of 1kg',{exact:true}).fill('1');
  await compare(page);await expect(page.locator('.basket-store').first()).toContainText('RM 22.00');
});

test('phone chain badges reserve space beside long names and disclosure controls',async({browser})=>{
  mkdirSync(output,{recursive:true});
  const context=await browser.newContext({hasTouch:true,isMobile:true,viewport:{width:320,height:844}});
  const page=await context.newPage();const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await seed(page);
  for(const width of [320,360,390,430]) {
    await page.setViewportSize({width,height:844});await page.goto('/items/1');
    await page.getByTestId('store-price-row').first().scrollIntoViewIfNeeded();await fit(page);
    if([320,390].includes(width))await page.screenshot({path:resolve(output,`fixture-${width}-prices.png`)});
    await page.goto('/basket');await compare(page);
    const card=page.locator('.basket-store').first();await card.scrollIntoViewIfNeeded();
    const name=await card.locator('.basket-store-heading').boundingBox();
    const badge=await card.locator('.basket-store-brand').boundingBox();
    expect(name!.x+name!.width).toBeLessThanOrEqual(badge!.x-8);
    expect(Math.abs(name!.y-badge!.y)).toBeLessThan(3);
    const disclosure=await card.locator('.basket-store-disclosure').boundingBox();
    expect(disclosure!.width).toBeGreaterThanOrEqual(44);expect(disclosure!.height).toBeGreaterThanOrEqual(44);
    await fit(page);
    if([320,390].includes(width))await page.screenshot({path:resolve(output,`fixture-${width}-basket.png`)});
    await card.locator('summary').tap();await expect(card).toHaveAttribute('open','');await fit(page);
    await card.locator('summary').tap();
  }
  for(const viewport of [{width:844,height:390},{width:1440,height:1000}]) {
    await page.setViewportSize(viewport);await fit(page);
  }
  await page.screenshot({path:resolve(output,'fixture-desktop.png')});
  await page.setViewportSize({width:780,height:1000});await page.evaluate(()=>{document.documentElement.style.zoom='2';});await fit(page);
  await page.evaluate(()=>{document.documentElement.style.zoom='';});
  const summary=page.locator('.basket-store summary').first();await summary.focus();await page.keyboard.press('Enter');
  await expect(page.locator('.basket-store').first()).toHaveAttribute('open','');
  expect(errors).toEqual([]);await context.close();
});

test('official retailer artwork fits phones and retains distinct fascia, source credits and fallback',async({browser,request})=>{
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'brands-expansion'}});
  const out=resolve('../../.cache/browser-captures/store-brands-expansion');mkdirSync(out,{recursive:true});
  const context=await browser.newContext({hasTouch:true,isMobile:true,viewport:{width:320,height:844}});
  const page=await context.newPage();const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await seed(page);
  for(const width of [320,360,390,430]) {
    await page.setViewportSize({width,height:844});await page.goto('/items/1');
    const rows=page.getByTestId('store-price-row');
    for(const [index,chain] of ['tf-value-mart','maslee-express'].entries()) {
      const logo=rows.nth(index).getByTestId('store-logo');
      await expect(logo).toHaveAttribute('src',new RegExp(`chains/${chain}/`));await logo.scrollIntoViewIfNeeded();
      await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
      const box=await logo.locator('..').boundingBox();expect(box!.width).toBe(44);expect(box!.height).toBeGreaterThanOrEqual(44);
    }
    await expect(rows.nth(2).getByTestId('store-logo-fallback')).toBeVisible();await fit(page);
    if([320,390].includes(width))await page.screenshot({path:resolve(out,`fixture-${width}-prices.png`)});
    await page.locator('#store-logo-credits > summary').tap();
    for(const entry of await page.locator('#store-logo-credits li').all()) {
      await expect(entry).toContainText('Retailer artwork');await expect(entry.getByRole('link')).toHaveCount(1);
    }
    await page.goto('/basket');await compare(page);
    for(const card of await page.locator('.basket-store').all()) {
      await card.scrollIntoViewIfNeeded();
      const name=await card.locator('.basket-store-heading').boundingBox();
      const logo=await card.locator('.basket-store-brand').boundingBox();
      expect(name!.x+name!.width).toBeLessThanOrEqual(logo!.x-8);
      const toggle=await card.locator('.basket-store-disclosure').boundingBox();
      expect(toggle!.width).toBeGreaterThanOrEqual(44);expect(toggle!.height).toBeGreaterThanOrEqual(44);
    }
    await page.locator('.basket-store').first().scrollIntoViewIfNeeded();await fit(page);
    if([320,390].includes(width))await page.screenshot({path:resolve(out,`fixture-${width}-basket.png`)});
    await page.locator('.basket-store summary').first().tap();await fit(page);
  }
  for(const viewport of [{width:844,height:390},{width:1440,height:1000}]) {
    await page.setViewportSize(viewport);await fit(page);
  }
  await page.screenshot({path:resolve(out,'fixture-desktop.png')});
  await page.setViewportSize({width:780,height:1000});await page.evaluate(()=>{document.documentElement.style.zoom='2';});await fit(page);
  await page.evaluate(()=>{document.documentElement.style.zoom='';});
  await page.setViewportSize({width:390,height:844});
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'brands-expansion-partial'}});await compare(page);
  await expect(page.locator('.basket-partial')).toHaveCount(2);
  await page.locator('.basket-theory-details summary').focus();await page.keyboard.press('Enter');
  await expect(page.locator('.basket-selected-store').getByTestId('store-logo')).toHaveCount(2);await fit(page);
  await page.locator('.basket-partial').first().scrollIntoViewIfNeeded();await page.screenshot({path:resolve(out,'fixture-390-partial.png')});
  await page.route('**/media/chains/**/*.webp',route=>route.abort('failed'));await page.reload();await compare(page);
  await expect(page.locator('.basket-partial').first().getByTestId('store-logo-fallback')).toBeVisible();
  await expect(page.locator('.basket-partial').first()).toContainText('Subtotal');await fit(page);
  expect(errors).toEqual([]);await context.close();
});

test('all remaining chain logos render in compact phone price rows and basket cards',async({browser,request})=>{
  test.setTimeout(60000);
  const out=resolve('../../.cache/browser-captures/remaining-store-logos');mkdirSync(out,{recursive:true});
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'brands-remaining-0'}});
  const context=await browser.newContext({hasTouch:true,isMobile:true,viewport:{width:320,height:844}});
  const page=await context.newPage();const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));await seed(page);
  const ids=['aeon-big','billion','cold-storage','hero-market','hwa-thai','maslee','nsk-trade-city','segi-fresh','target-supermarket','v-segar-mart'];
  for(const width of [320,360,390,430]) {
    await page.setViewportSize({width,height:844});await page.goto('/items/1');
    await expect(page.getByRole('button',{name:'Add AYAM BERSIH - STANDARD to basket',exact:true})).toBeEnabled();
    await page.getByRole('button',{name:/Show all \d+ stores/}).click();
    await expect(page.getByTestId('store-price-row')).toHaveCount(10);
    for(const [index,id] of ids.entries()) {
      const row=page.getByTestId('store-price-row').nth(index);const logo=row.getByTestId('store-logo');
      await expect(logo).toHaveAttribute('src',new RegExp(`chains/${id}/`));await logo.scrollIntoViewIfNeeded();
      await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
      const box=await logo.locator('..').boundingBox();expect(box!.width).toBe(44);expect(box!.height).toBeGreaterThanOrEqual(44);await fit(page);
      if([320,390].includes(width)&&[0,3,6,9].includes(index))await page.screenshot({path:resolve(out,`fixture-${width}-prices-${index}.png`)});
    }
  }
  for(const offset of [0,3,6,9]) {
    await request.post('http://127.0.0.1:18181/test-state',{data:{mode:`brands-remaining-${offset}`}});
    await page.goto('/basket');await compare(page);
    for(const width of [320,360,390,430]) {
      await page.setViewportSize({width,height:844});
      for(const card of await page.locator('.basket-store,.basket-partial').all()) {
        await card.scrollIntoViewIfNeeded();const logo=card.locator('summary').getByTestId('store-logo');
        await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
        const name=await card.locator('.basket-store-heading').boundingBox();const badge=await card.locator('.basket-store-brand').boundingBox();
        expect(name!.x+name!.width).toBeLessThanOrEqual(badge!.x-8);await fit(page);
      }
      await page.locator('.basket-store').first().scrollIntoViewIfNeeded();
      if([320,390].includes(width))await page.screenshot({path:resolve(out,`fixture-${width}-basket-${offset}.png`)});
    }
  }
  for(const viewport of [{width:844,height:390},{width:1440,height:1000}]) {await page.setViewportSize(viewport);await fit(page);}
  await page.screenshot({path:resolve(out,'fixture-desktop.png')});
  await page.setViewportSize({width:780,height:1000});await page.evaluate(()=>{document.documentElement.style.zoom='2';});await fit(page);
  await page.evaluate(()=>{document.documentElement.style.zoom='';});
  await page.locator('.basket-store summary').first().focus();await page.keyboard.press('Enter');
  await expect(page.locator('.basket-store').first()).toHaveAttribute('open','');
  await page.route('**/media/chains/**/*.webp',route=>route.abort('failed'));await page.reload();await compare(page);
  await expect(page.locator('.basket-store').first().getByTestId('store-logo-fallback')).toBeVisible();await fit(page);
  expect(errors).toEqual([]);await context.close();
});
