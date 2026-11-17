import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test, type Page} from '@playwright/test';

const saved = [
  {item_code:1,item:'AYAM BERSIH - STANDARD',unit:'1kg',quantity:'0.5'},
  {item_code:1110,item:'TELUR AYAM GRED B',unit:'30 biji',quantity:'1'},
];
async function seed(page: Page, lines = saved) {
  await page.addInitScript(lines => localStorage.setItem('bakul.basket.v1', JSON.stringify({version:1,lines})), lines);
}
async function ready(page: Page) {
  await expect(page.locator('.basket-context-controls')).toHaveAttribute('data-enhanced', 'true');
  await expect(page.getByRole('button', {name:'Compare recorded prices', exact:true})).toBeEnabled();
}
async function compare(page: Page) {
  await page.getByRole('button', {name:'Compare recorded prices', exact:true}).click();
  await expect(page.getByRole('heading', {name:'Recorded basket estimates', exact:true})).toBeVisible();
}
async function noOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}
test.beforeEach(async ({request}) => {
  await request.post('http://127.0.0.1:18181/test-state', {data:{mode:'normal'}});
});

test('fills from catalogue and item details, preserves quantities on reload and compares', async ({page}) => {
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  await page.goto('/basket');
  await expect(page.getByRole('heading', {name:'Your basket is ready to fill'})).toBeVisible();
  await page.getByRole('link', {name:'Browse items', exact:true}).click();
  const chicken = page.getByRole('button', {name:'Add AYAM BERSIH - STANDARD to basket', exact:true});
  await expect(chicken).toBeEnabled(); await chicken.click(); await chicken.click();
  await page.goto('/items/1110');
  await page.getByRole('button', {name:'Add TELUR AYAM GRED B to basket', exact:true}).click();
  await page.getByRole('link', {name:/^Basket /}).click();
  await ready(page);
  await expect(page.getByLabel('Quantity of 1kg', {exact:true})).toHaveValue('2.00');
  await page.getByLabel('Quantity of 1kg', {exact:true}).fill('0.5');
  await page.reload(); await ready(page);
  await expect(page.getByLabel('Quantity of 1kg', {exact:true})).toHaveValue('0.5');
  await page.getByLabel('Quantity of 30 biji', {exact:true}).fill('0.5');
  await expect(page.getByRole('button', {name:'Compare recorded prices', exact:true})).toBeDisabled();
  await expect(page.getByText('Check the highlighted quantities before comparing.')).toBeVisible();
  await page.getByLabel('Quantity of 30 biji', {exact:true}).fill('1');
  await compare(page);
  await expect(page.locator('.basket-store').first()).toContainText('RM 17.00');
  await expect(page.locator('.basket-partial')).toContainText('Subtotal only');
  await page.locator('.basket-partial summary').click();
  await expect(page.locator('.basket-partial')).toContainText('Missing: TELUR AYAM GRED B');
  await expect(page.locator('.basket-partial')).toContainText('Unknown');
  await page.getByRole('button', {name:'Remove TELUR AYAM GRED B',exact:true}).click();
  await expect(page.locator('.basket-results')).toHaveCount(0);
  await expect(page.locator('.basket-lines > li')).toHaveCount(1);
  expect(errors).toEqual([]);
});

test('editing quantities or unapplied filters cancels old comparisons', async ({page,request}) => {
  await seed(page); await page.goto('/basket'); await ready(page);
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'slow'}});
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.getByText('Checking complete and partial store coverage…')).toBeVisible();
  await page.getByLabel('Quantity of 1kg',{exact:true}).fill('2');
  await page.waitForTimeout(900);
  await expect(page.locator('.basket-results')).toHaveCount(0);
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'normal'}});
  await compare(page);
  await page.getByLabel('Compare in',{exact:true}).selectOption('pilot-district-2');
  await expect(page.locator('.basket-results')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Update comparison',exact:true}).click();
  await ready(page); await compare(page);
  await expect(page.locator('.basket-results-context').first()).toContainText('Kinta');
});

test('partial, unavailable, API failure and retry remain actionable', async ({page,request}) => {
  await seed(page); await page.goto('/basket'); await ready(page);
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'partial'}});
  await compare(page); await expect(page.getByText('No store has a fresh observation for every item.',{exact:false})).toBeVisible();
  await expect(page.locator('.basket-partial')).toHaveCount(2);
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'empty'}});
  await compare(page); await expect(page.getByText('No eligible observations are available for this basket. The total is unknown.')).toBeVisible();
  await expect(page.locator('.basket-results')).not.toContainText('RM 0.00');
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'basket-error'}});
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Comparison could not be completed'})).toBeVisible();
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'normal'}});
  await page.getByRole('button',{name:'Try comparison again'}).click();
  await expect(page.locator('.basket-results')).toBeVisible();
});

test('empty basket makes no compare request and unsupported storage can be replaced explicitly', async ({page}) => {
  let calls=0; page.on('request', req => {if(req.url().endsWith('/basket/compare')) calls++;});
  await page.addInitScript(() => localStorage.setItem('bakul.basket.v1','{"version":2,"lines":[]}'));
  await page.goto('/basket');
  await expect(page.getByRole('heading',{name:'Your basket is ready to fill'})).toBeVisible();
  await expect(page.getByText('This saved basket could not be read. Add your items again.')).toBeVisible();
  expect(calls).toBe(0);
  await page.goto('/');
  await page.getByRole('button',{name:'Add AYAM BERSIH - STANDARD to basket',exact:true}).click();
  await page.getByRole('link',{name:/^Basket /}).click();
  await ready(page);
});

test('blocked browser storage still allows an in-memory basket',async({page})=>{
  await page.addInitScript(()=>{
    Object.defineProperty(window,'localStorage',{get(){throw new DOMException('Blocked','SecurityError');}});
  });
  await page.goto('/?q=1');
  await page.getByRole('button',{name:'Add AYAM BERSIH - STANDARD to basket',exact:true}).click();
  await expect(page.locator('.basket-feedback').first()).toContainText('will not survive a reload');
  await page.getByRole('link',{name:/^Basket /}).click();await ready(page);await compare(page);
});

test('saved unit drift blocks comparison until the item is removed', async ({page}) => {
  await seed(page,[{...saved[0],unit:'5kg'}]); await page.goto('/basket');
  await expect(page.getByText('Resolve the saved item identities above before comparing.')).toBeVisible();
  await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Remove AYAM BERSIH - STANDARD',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Your basket is ready to fill'})).toBeVisible();
});

test('browse and basket navigation retain district, date and release context',async({page})=>{
  await seed(page);await page.goto('/items/1110?district=pilot-district-2&as_of=2026-11-10');
  await page.getByRole('link',{name:/^Basket /}).click();await ready(page);
  await expect(page.getByLabel('Compare in',{exact:true})).toHaveValue('pilot-district-2');
  await expect(page.getByLabel('Comparison date',{exact:true})).toHaveValue('2026-11-10');
  await page.getByRole('button',{name:'Update comparison'}).click();await ready(page);
  const release=new URL(page.url()).searchParams.get('release_id');expect(release).toBeTruthy();
  await page.getByRole('link',{name:'Add more items',exact:true}).click();
  await expect(page.getByLabel('Compare in',{exact:true})).toHaveValue('pilot-district-2');
  await expect(page.getByLabel('Comparison date',{exact:true})).toHaveValue('2026-11-10');
  expect(new URL(page.url()).searchParams.get('release_id')).toBe(release);
});

test('mobile touch journey wraps long identities and store details at all supported widths', async ({browser,request}) => {
  const output=resolve('../../.cache/browser-captures/store-brands'); mkdirSync(output,{recursive:true});
  const context=await browser.newContext({hasTouch:true,isMobile:true,viewport:{width:320,height:760}});
  const page=await context.newPage();
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await seed(page,[...saved,{item_code:47,item:'IKAN CENCARU (ANTARA 4 HINGGA 6 EKOR SEKILOGRAM)',unit:'1kg',quantity:'1'}]);
  await page.goto('/basket');await ready(page);
  for(const width of [320,360,390,430]) {
    await page.setViewportSize({width,height:844});
    await compare(page);await noOverflow(page);
    await page.locator('.basket-store summary').first().tap();
    await expect(page.locator('.basket-store').first()).toHaveAttribute('open','');
    await noOverflow(page);
    for(const control of await page.locator('.basket-shell button,.basket-shell input,.basket-shell select,.basket-navigation a').all()) {
      if(!(await control.isVisible()))continue;
      // Checkbox/radio labels are their full interactive touch targets, beyond the native glyph.
      const labelledToggle=await control.evaluate(node=>node.matches('input[type="checkbox"],input[type="radio"]'));
      const target=labelledToggle?control.locator('..'):control;
      const box=await target.boundingBox();expect(box!.height).toBeGreaterThanOrEqual(44);expect(box!.width).toBeGreaterThanOrEqual(44);
    }
    if([320,390].includes(width)) {
      await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}));
      await page.screenshot({path:resolve(output,`fixture-${width}-editor.png`)});
      await page.locator('.basket-results').scrollIntoViewIfNeeded();
      await page.screenshot({path:resolve(output,`fixture-${width}-results.png`)});
    }
  }
  for(const viewport of [{width:844,height:390},{width:1440,height:1000}]) {
    await page.setViewportSize(viewport); await noOverflow(page);
  }
  await page.setViewportSize({width:780,height:1000});
  await page.evaluate(()=>{document.documentElement.style.zoom='2';});
  await noOverflow(page);
  await page.evaluate(()=>{document.documentElement.style.zoom='';});
  await page.setViewportSize({width:390,height:844});
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'stale'}});
  await page.goto('/basket');await ready(page);await compare(page);await noOverflow(page);
  await expect(page.locator('.basket-results')).not.toContainText('RM 0.00');
  expect(errors).toEqual([]);await context.close();
});

test('keyboard can edit, compare and expand a store estimate',async({page})=>{
  await seed(page);await page.goto('/basket');await ready(page);
  const quantity=page.getByLabel('Quantity of 1kg',{exact:true});
  await quantity.focus();await quantity.fill('2');
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).focus();
  await page.keyboard.press('Enter');await expect(page.locator('.basket-results')).toBeVisible();
  await page.locator('.basket-store summary').first().focus();await page.keyboard.press('Enter');
  await expect(page.locator('.basket-store').first()).toHaveAttribute('open','');
});

test('phone touch users can add long-name items from browse and details before comparing',async({browser})=>{
  const context=await browser.newContext({hasTouch:true,isMobile:true,viewport:{width:320,height:844}});
  const page=await context.newPage();
  await page.goto('/?q=47');
  const addFish=page.getByRole('button',{name:'Add IKAN CENCARU (ANTARA 4 HINGGA 6 EKOR SEKILOGRAM) to basket',exact:true});
  await expect(addFish).toBeEnabled();await addFish.tap();await noOverflow(page);
  await page.goto('/items/1110');
  await page.getByRole('button',{name:'Add TELUR AYAM GRED B to basket',exact:true}).tap();
  await page.getByRole('link',{name:/^Basket /}).tap();await ready(page);
  await expect(page.locator('.basket-lines > li')).toHaveCount(2);
  await page.getByLabel('Quantity of 1kg',{exact:true}).fill('0.5');
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).tap();
  await expect(page.locator('.basket-results')).toBeVisible();await noOverflow(page);
  await context.close();
});
