import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect,test,type Page} from '@playwright/test';

const lines=[
  {item_code:1,item:'AYAM BERSIH - STANDARD',unit:'1kg',quantity:'0.5'},
  {item_code:1110,item:'TELUR AYAM GRED B',unit:'30 biji',quantity:'1'},
  {item_code:47,item:'IKAN CENCARU (ANTARA 4 HINGGA 6 EKOR SEKILOGRAM)',unit:'1kg',quantity:'1'},
];
const output=resolve('../../.cache/browser-captures/basket-images');
async function seed(page:Page,saved=lines) {
  await page.addInitScript(lines=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines})),saved);
  await page.goto('/basket');
  await expect(page.locator('.basket-context-controls')).toHaveAttribute('data-enhanced','true');
}
async function compare(page:Page) {
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.locator('.basket-results')).toBeVisible();
}
test.beforeEach(async({request})=>{
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'normal'}});
});

test('cart and complete, partial and multi-store comparisons use matching small photos with credits',async({page,request})=>{
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await seed(page);
  const catalogue=await(await request.get('http://127.0.0.1:18181/api/v1/items?district=pilot-district-1')).json();
  const editor=page.getByTestId('basket-editor-photo');
  await expect(editor).toHaveCount(3);
  for(let index=0;index<lines.length;index++) {
    const expected=catalogue.items.find((item:{item_code:number})=>item.item_code===lines[index].item_code).image;
    const img=editor.nth(index).getByTestId('item-photo');
    await expect(img).toHaveAttribute('alt',expected.alt);
    await expect(img).toHaveAttribute('loading','lazy');
    await expect(img).toHaveAttribute('srcset',/160w/);
    await img.scrollIntoViewIfNeeded();
    await expect.poll(()=>img.evaluate((image:HTMLImageElement)=>image.complete&&image.naturalWidth>0)).toBe(true);
    const box=await img.boundingBox();expect(box!.width).toBeLessThanOrEqual(56);
  }
  await compare(page);
  await expect(page.getByTestId('basket-store-thumbnails').first().getByTestId('item-photo')).toHaveCount(3);
  await page.locator('.basket-store summary').first().click();
  await expect(page.locator('.basket-store').first().locator('.basket-breakdown').getByTestId('item-photo')).toHaveCount(3);
  await page.locator('.basket-partial summary').click();
  await expect(page.locator('.basket-partial .basket-breakdown').getByTestId('item-photo')).toHaveCount(3);
  await expect(page.locator('.basket-partial')).toContainText('Unknown');
  await page.locator('.basket-theory-details summary').click();
  await expect(page.locator('.basket-theory-details').getByTestId('item-photo')).toHaveCount(3);
  await page.locator('#basket-photo-credits > summary').click();
  await expect(page.locator('#basket-photo-credits li')).toHaveCount(3);
  await expect(page.locator('#basket-photo-credits')).toContainText('CC BY-SA');
  await expect(page.locator('#basket-photo-credits a').first()).toHaveAttribute('href',/^https:\/\//);
  expect(errors).toEqual([]);
});

test('missing, broken and mismatched photos never prevent basket editing or pricing',async({page,request})=>{
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'no-media'}});
  await seed(page,lines.slice(0,2));
  await expect(page.getByTestId('basket-editor-photo').getByTestId('item-photo-fallback')).toHaveCount(2);
  await compare(page);await expect(page.locator('.basket-store').first()).toContainText('RM 17.00');
  await page.locator('.basket-store summary').first().click();
  await expect(page.locator('.basket-store').first().locator('.basket-breakdown').getByTestId('item-photo-fallback')).toHaveCount(2);
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'normal'}});
  await page.route('**/media/**/*.webp',route=>route.abort('failed'));
  await page.reload();
  await expect(page.getByTestId('basket-editor-photo').getByTestId('item-photo-fallback')).toHaveCount(2);
  await compare(page);await expect(page.locator('.basket-store').first()).toContainText('RM 17.00');
  await page.unroute('**/media/**/*.webp');
  await page.evaluate(line=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines:[line]})),{...lines[0],unit:'5kg'});
  // SPA state is initialized on reload; use a fresh page to avoid the seed init script.
  const fresh=await page.context().newPage();await fresh.goto('/basket');
  await expect(fresh.getByTestId('basket-editor-photo').getByTestId('item-photo-fallback')).toHaveCount(1);
  await expect(fresh.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeDisabled();
  await fresh.close();
});

test('collapsed comparisons cap reference photos and count remaining items',async({page})=>{
  await seed(page,[...lines,{item_code:113,item:'TIMUN',unit:'1kg',quantity:'1'}]);
  await compare(page);
  const strip=page.getByTestId('basket-store-thumbnails').first();
  await expect(strip.getByTestId('item-photo')).toHaveCount(3);
  await expect(strip).toContainText('+1');
});

test('phone photos stay compact and keyboard/touch comparisons retain readable source facts',async({browser})=>{
  mkdirSync(output,{recursive:true});
  const context=await browser.newContext({hasTouch:true,isMobile:true,viewport:{width:320,height:844}});
  const page=await context.newPage();await seed(page);
  for(const width of [320,360,390,430]) {
    await page.setViewportSize({width,height:844});
    await page.getByRole('button',{name:'Compare recorded prices',exact:true}).tap();
    await expect(page.locator('.basket-results')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    if([320,390].includes(width)) {
      await page.locator('.basket-lines').scrollIntoViewIfNeeded();
      await page.screenshot({path:resolve(output,`photos-${width}-editor.png`)});
      await page.locator('.basket-store summary').first().tap();
      await page.locator('.basket-store').first().scrollIntoViewIfNeeded();
      await page.screenshot({path:resolve(output,`photos-${width}-comparison.png`)});
      await expect(page.locator('.basket-store').first()).toContainText('1kg');
      await page.locator('.basket-store summary').first().tap();
    }
    for(const img of await page.getByTestId('basket-editor-photo').getByTestId('item-photo').all()) {
      const box=await img.boundingBox();expect(box!.width).toBeLessThanOrEqual(56);
    }
  }
  for(const viewport of [{width:844,height:390},{width:1440,height:1000}]) {
    await page.setViewportSize(viewport);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  }
  await page.screenshot({path:resolve(output,'photos-desktop.png')});
  await page.setViewportSize({width:780,height:1000});
  await page.evaluate(()=>{document.documentElement.style.zoom='2';});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.evaluate(()=>{document.documentElement.style.zoom='';});
  await page.locator('.basket-store summary').first().focus();await page.keyboard.press('Enter');
  await expect(page.locator('.basket-store').first()).toHaveAttribute('open','');
  await context.close();
});
