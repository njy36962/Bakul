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
async function openSettings(page: Page) {
  const settings=page.locator('.basket-settings');
  if(await settings.getAttribute('open')===null) await settings.locator('summary').click();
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
  await expect(page.getByRole('heading', {name:'Your basket is empty'})).toBeVisible();
  await page.getByRole('link', {name:'Browse items', exact:true}).click();
  const chicken = page.getByRole('button', {name:'Add Standard chicken to basket', exact:true});
  await expect(chicken).toBeEnabled(); await chicken.click(); await chicken.click();
  await page.goto('/items/1110');
  await page.getByRole('button', {name:'Add Grade B chicken eggs to basket', exact:true}).click();
  await page.getByRole('link', {name:/^Basket /}).click();
  await ready(page);
  await expect(page.getByLabel('Quantity of 1kg', {exact:true})).toHaveValue('2.00');
  await page.getByLabel('Quantity of 1kg', {exact:true}).fill('0.5');
  await page.reload(); await ready(page);
  await expect(page.getByLabel('Quantity of 1kg', {exact:true})).toHaveValue('0.5');
  await page.getByLabel('Quantity of 30 biji', {exact:true}).fill('0.5');
  await expect(page.getByRole('button', {name:'Compare recorded prices', exact:true})).toBeDisabled();
  await expect(page.locator('#quantity-note-1110')).toContainText('Use 1 to 100, in steps of 1 quoted units.');
  await page.getByLabel('Quantity of 30 biji', {exact:true}).fill('1');
  await compare(page);
  await expect(page.locator('.basket-store').first()).toContainText('RM 17.00');
  await expect(page.locator('.basket-partial')).toContainText('Subtotal');
  await expect(page.locator('.basket-partial summary')).toContainText('Missing 1');
  await page.locator('.basket-partial summary').click();
  await expect(page.locator('.basket-partial .basket-missing li')).toHaveText('Grade B chicken eggs');
  await expect(page.locator('.basket-partial .basket-breakdown li')).toHaveCount(1);
  await page.getByRole('button', {name:'Remove Grade B chicken eggs',exact:true}).click();
  await expect(page.locator('.basket-results')).toHaveCount(0);
  await expect(page.locator('.basket-lines > li')).toHaveCount(1);
  expect(errors).toEqual([]);
});

test('compact basket rows keep exact units and show only actionable quantity validation',async({page})=>{
  await seed(page); await page.goto('/basket'); await ready(page);
  expect((await page.locator('.basket-saved-copy').allTextContents()).join(' ')).not.toMatch(/Code \d|Quoted unit:/);
  await expect(page.locator('.basket-quantity p')).toHaveCount(0);
  const eggs=page.getByLabel('Quantity of 30 biji',{exact:true});
  await eggs.fill('0.5');
  await expect(eggs).toHaveAttribute('aria-invalid','true');
  await expect(eggs).toHaveAttribute('aria-describedby','quantity-note-1110');
  await expect(page.locator('#quantity-note-1110')).toContainText('Use 1 to 100');
  await eggs.fill('1'); await expect(page.locator('.basket-quantity p')).toHaveCount(0);
  await compare(page); await page.locator('.basket-store:not(.basket-partial) summary').first().click();
  const breakdown=page.locator('.basket-store:not(.basket-partial)').first().locator('.basket-breakdown');
  await expect(breakdown).toContainText('0.5 × 1kg'); await expect(breakdown).toContainText('1 × 30 biji');
  await expect(breakdown).not.toContainText(/Code \d|per quoted unit/);
  await expect(breakdown).toContainText('per 1kg'); await expect(breakdown).toContainText('per 30 biji');
});

test('editing quantities or auto-applying settings cancels old comparisons', async ({page,request}) => {
  await seed(page); await page.goto('/basket'); await ready(page);
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'slow'}});
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.getByText('Checking complete and partial store coverage…')).toBeVisible();
  await page.getByLabel('Quantity of 1kg',{exact:true}).fill('2');
  await page.waitForTimeout(900);
  await expect(page.locator('.basket-results')).toHaveCount(0);
  await expect(page.getByLabel('Quantity of 1kg',{exact:true})).toBeFocused();
  await request.post('http://127.0.0.1:18181/test-state',{data:{mode:'normal'}});
  await compare(page);
  await openSettings(page);
  await page.getByLabel('Compare in',{exact:true}).focus();
  await page.getByLabel('Compare in',{exact:true}).selectOption('pilot-district-2');
  await expect(page.locator('.basket-results')).toHaveCount(0);
  await expect(page).toHaveURL(/district=pilot-district-2/);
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
  await expect(page.getByRole('heading',{name:'Your basket is empty'})).toBeVisible();
  await expect(page.getByText('This saved basket could not be read. Add your items again.')).toBeVisible();
  expect(calls).toBe(0);
  await page.goto('/');
  await page.getByRole('button',{name:'Add Standard chicken to basket',exact:true}).click();
  await page.getByRole('link',{name:/^Basket /}).click();
  await ready(page);
});

test('blocked browser storage still allows an in-memory basket',async({page})=>{
  await page.addInitScript(()=>{
    Object.defineProperty(window,'localStorage',{get(){throw new DOMException('Blocked','SecurityError');}});
  });
  await page.goto('/?q=1');
  await page.getByRole('button',{name:'Add Standard chicken to basket',exact:true}).click();
  await expect(page.locator('.basket-feedback').first()).toContainText('will not survive a reload');
  await page.getByRole('link',{name:/^Basket /}).click();await ready(page);await compare(page);
});

test('saved unit drift blocks comparison until the item is removed', async ({page}) => {
  await seed(page,[{...saved[0],unit:'5kg'}]); await page.goto('/basket');
  await expect(page.getByText('Resolve the saved item identities before comparing.')).toBeVisible();
  await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Remove AYAM BERSIH - STANDARD',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Your basket is empty'})).toBeVisible();
});

test('checks only saved codes outside the first page and compares after retry', async ({page, request}) => {
  const setMode = (mode: string) => request.post('http://127.0.0.1:18181/test-state', {data:{mode}});
  await setMode('paged');
  const firstPage = await (await request.get('http://127.0.0.1:18181/api/v1/items?district=pilot-district-1')).json();
  expect(firstPage.items.map((item: {item_code: number}) => item.item_code)).not.toContain(1110);
  await seed(page);
  await setMode('basket-items-error');
  const lookups: URL[] = [];
  page.on('request', req => {
    const url = new URL(req.url());
    if (url.pathname === '/basket/items') lookups.push(url);
  });
  await page.goto('/basket');
  await expect(page.getByText('Saved items could not be checked.')).toBeVisible();
  await expect(page.getByText('Resolve the saved item identities before comparing.')).toHaveCount(0);
  await expect(page.getByRole('button', {name:'Compare recorded prices', exact:true})).toBeDisabled();

  await setMode('paged');
  await page.getByRole('button', {name:'Try item check again'}).click();
  await ready(page);
  expect(lookups).toHaveLength(2);
  expect(lookups[1].searchParams.getAll('item_code')).toEqual(['1', '1110']);
  expect(lookups[1].searchParams.get('release_id')).toBe(firstPage.release_id);
  await expect(page.getByTestId('basket-editor-photo').nth(1).getByTestId('item-photo')).toBeVisible();
  await page.locator('#quantity-1').fill('2');
  await openSettings(page);
  await page.getByLabel('Compare in', {exact:true}).selectOption('pilot-district-2');
  await expect(page).toHaveURL(/district=pilot-district-2/);
  await compare(page);
  expect(lookups).toHaveLength(2);
  await expect(page.locator('.basket-store:not(.basket-partial)').first()).toContainText('RM 32.00');
  await page.locator('.basket-partial summary').click();
  await expect(page.locator('.basket-partial .basket-missing li')).toHaveText('Grade B chicken eggs');
});

test('removing a line cancels a pending item check and leaves the current basket usable', async ({page, request}) => {
  await request.post('http://127.0.0.1:18181/test-state', {data:{mode:'basket-items-slow'}});
  await seed(page);
  const matchesOriginal = (url: string) => {
    const requestUrl = new URL(url);
    return requestUrl.pathname === '/basket/items' && requestUrl.searchParams.getAll('item_code').length === 2;
  };
  const started = page.waitForRequest(req => matchesOriginal(req.url()));
  const cancelled = page.waitForEvent('requestfailed', {predicate: req => matchesOriginal(req.url())});
  await page.goto('/basket');
  await started;
  await expect(page.getByText('Checking saved items…')).toBeVisible();
  await expect(page.getByRole('button', {name:'Compare recorded prices', exact:true})).toBeDisabled();
  await page.getByRole('button', {name:'Remove Grade B chicken eggs', exact:true}).click();
  await cancelled;
  await ready(page);
  await compare(page);
  await expect(page.locator('.basket-store:not(.basket-partial)').first()).toContainText('RM 5.00');
  await expect(page.locator('.basket-results')).not.toContainText('Grade B chicken eggs');
});

test('browse and basket navigation retain district, date and release context',async({page})=>{
  const pinned='5ac74eb6-4762-5d2c-bab0-9239ef57f7a5';
  await seed(page);await page.goto(`/items/1110?district=pilot-district-2&as_of=2026-11-10&release_id=${pinned}`);
  await page.getByRole('link',{name:/^Basket /}).click();await ready(page);
  await expect(page.getByLabel('Compare in',{exact:true})).toHaveValue('pilot-district-2');
  await expect(page.getByLabel('Comparison date',{exact:true})).toHaveValue('2026-11-10');
  const release=new URL(page.url()).searchParams.get('release_id');expect(release).toBeTruthy();
  await page.getByRole('link',{name:'Add more items',exact:true}).click();
  await expect(page.getByLabel('Compare in',{exact:true})).toHaveValue('pilot-district-2');
  await expect(page.getByLabel('Comparison date',{exact:true})).toHaveValue('2026-11-10');
  expect(new URL(page.url()).searchParams.get('release_id')).toBe(release);
});

test('one Compare action applies valid settings and focuses the current result without dropping request focus',async({page})=>{
  await page.setViewportSize({width:1024,height:900});
  await seed(page); await page.goto('/basket'); await ready(page);
  const editor=page.getByRole('region',{name:'Shopping list'});
  const controls=page.getByRole('region',{name:'Compare stores'});
  const editorBefore=(await editor.boundingBox())!;
  const controlsBefore=(await controls.boundingBox())!;
  expect(controlsBefore.x - editorBefore.x - editorBefore.width).toBeGreaterThanOrEqual(24);
  await expect(page.locator('.basket-settings')).not.toHaveAttribute('open','');
  await expect(page.getByRole('button',{name:'Update comparison',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toHaveCount(1);
  await openSettings(page); const district=page.getByLabel('Compare in',{exact:true});
  await district.focus(); await district.selectOption('pilot-district-2'); await expect(page).toHaveURL(/district=pilot-district-2/);
  await ready(page); await expect(district).toBeFocused();
  expect(new URL(page.url()).searchParams.get('release_id')).toBeTruthy();
  const date=page.getByLabel('Comparison date',{exact:true});
  await date.fill('2099-01-01'); await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeDisabled();
  expect(new URL(page.url()).searchParams.get('as_of')).toBe('2026-11-12');
  await date.fill('2026-11-11'); await expect(page).toHaveURL(/as_of=2026-11-11/); await ready(page);
  let release!:()=>void; let entered!:()=>void; let calls=0;
  const gate=new Promise<void>(resolve=>{release=resolve;}); const requested=new Promise<void>(resolve=>{entered=resolve;});
  await page.route('**/basket/compare',async route=>{calls++; const response=await route.fetch(); entered(); await gate; await route.fulfill({response});});
  const compareButton=page.getByRole('button',{name:'Compare recorded prices',exact:true});
  await compareButton.focus(); await compareButton.click(); await requested;
  await expect(compareButton).toBeFocused(); await expect(compareButton).toBeEnabled();
  await expect(compareButton).toHaveAttribute('aria-busy','true');
  await expect(page.locator('.basket-comparison-feedback')).toContainText('Checking complete and partial store coverage');
  await compareButton.click(); expect(calls).toBe(1); release();
  const heading=page.getByRole('heading',{name:'Recorded basket estimates',exact:true});
  await expect(heading).toBeFocused();
  expect(await heading.evaluate(node=>{const bounds=node.getBoundingClientRect();return bounds.top>=0&&bounds.bottom<=innerHeight;})).toBe(true);
  await expect(page.locator('.basket-results-context').first()).toContainText('Kinta');
  const editorAfter=(await editor.boundingBox())!;
  const controlsAfter=(await controls.boundingBox())!;
  const estimates=(await page.getByRole('region',{name:'Recorded basket estimates'}).boundingBox())!;
  expect(editorAfter.x).toBeCloseTo(editorBefore.x);
  expect(editorAfter.width).toBeCloseTo(editorBefore.width);
  expect(controlsAfter.x).toBeCloseTo(controlsBefore.x);
  expect(estimates.x).toBeCloseTo(controlsAfter.x);
  expect(estimates.y).toBeGreaterThanOrEqual(controlsAfter.y+controlsAfter.height);
});

test('malformed date URLs keep settings recovery available',async({page})=>{
  await seed(page); await page.goto('/basket?as_of=not-a-date');
  await expect(page.getByRole('heading',{name:'Check the comparison filters'})).toBeVisible();
  await expect(page.locator('.basket-settings')).toHaveAttribute('open','');
  await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeDisabled();
  await page.getByRole('link',{name:'Reset filters',exact:true}).click(); await ready(page);
  await compare(page); await expect(page.getByRole('heading',{name:'Recorded basket estimates',exact:true})).toBeFocused();
});

test('showing more stores keeps verified results and does not move focus to the heading',async({page})=>{
  await seed(page); await page.goto('/basket'); await ready(page);
  let release!:()=>void; let entered!:()=>void;
  const gate=new Promise<void>(resolve=>{release=resolve;}); const requested=new Promise<void>(resolve=>{entered=resolve;});
  await page.route('**/basket/compare',async route=>{
    const response=await route.fetch(); const body=await response.json();
    const limit=route.request().postDataJSON().limit;
    const stores=Array.from({length:26},(_,index)=>({...body.complete_stores[0],premise_code:10000+index,premise:`Fixture comparison store ${index+1}`,rank:index+1}));
    body.complete_stores=stores.slice(0,limit); body.complete_count=26; body.has_more_complete=limit<26;
    if(limit>25) {entered(); await gate;}
    await route.fulfill({response,json:body});
  });
  await compare(page); await expect(page.locator('.basket-store:not(.basket-partial)')).toHaveCount(25);
  const more=page.getByRole('button',{name:'Show more stores',exact:true}); await more.click(); await requested;
  await expect(more).toBeFocused(); await expect(more).toBeEnabled();
  await expect(page.locator('.basket-store:not(.basket-partial)')).toHaveCount(25); release();
  await expect(page.locator('.basket-store:not(.basket-partial)')).toHaveCount(26);
  await expect(page.getByRole('heading',{name:'Recorded basket estimates',exact:true})).not.toBeFocused();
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
    const quantity=page.locator('.basket-quantity').last();
    const inputBox=await quantity.getByRole('textbox').boundingBox();
    const removeBox=await quantity.getByRole('button').boundingBox();
    const columnGap=await quantity.evaluate(node=>Number.parseFloat(getComputedStyle(node).columnGap));
    expect(removeBox!.y).toBe(inputBox!.y);
    expect(columnGap).toBeGreaterThanOrEqual(8);
    expect(removeBox!.x - inputBox!.x - inputBox!.width).toBeCloseTo(columnGap);
    const store=page.locator('.basket-store').first();
    const total=(await store.locator('.basket-store-total').boundingBox())!;
    const coverage=(await store.locator('.basket-store-meta').boundingBox())!;
    expect(total.y+total.height).toBeLessThanOrEqual(coverage.y);
    await store.locator('summary').tap();
    await expect(store).toHaveAttribute('open','');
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
  const addFish=page.getByRole('button',{name:'Add Hardtail scad (4-6 fish per kg) to basket',exact:true});
  await expect(addFish).toBeEnabled();await addFish.tap();await noOverflow(page);
  await page.goto('/items/1110');
  await page.getByRole('button',{name:'Add Grade B chicken eggs to basket',exact:true}).tap();
  await page.getByRole('link',{name:/^Basket /}).tap();await ready(page);
  await expect(page.locator('.basket-lines > li')).toHaveCount(2);
  await page.getByLabel('Quantity of 1kg',{exact:true}).fill('0.5');
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).tap();
  await expect(page.locator('.basket-results')).toBeVisible();await noOverflow(page);
  await context.close();
});
