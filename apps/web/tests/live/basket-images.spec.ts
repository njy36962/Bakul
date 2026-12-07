import {mkdirSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect,test} from '@playwright/test';

test('reviewed photos appear in the real saved basket and recorded comparisons',async({page,request})=>{
  const api=process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN??'http://127.0.0.1:8000';
  const statusResponse=await request.get(`${api}/api/v1/data-status`);expect(statusResponse.ok()).toBe(true);
  const status=await statusResponse.json();
  const params={district:'pilot-district-1',as_of:status.as_of,release_id:status.release_id};
  const catalogue=await(await request.get(`${api}/api/v1/items`,{params})).json();
  const items=[1,1110,47].map(code=>catalogue.items.find((item:{item_code:number})=>item.item_code===code));
  const lines=items.map(item=>({item_code:item.item_code,item:item.item,unit:item.unit,quantity:'1'}));
  const output=resolve('../../.cache/browser-captures/basket-images');mkdirSync(output,{recursive:true});
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto('/');
  await page.evaluate(lines=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines})),lines);
  await page.goto(`/basket?${new URLSearchParams(params)}`);
  await expect(page.getByTestId('basket-editor-photo').getByTestId('item-photo')).toHaveCount(3);
  for(let index=0;index<3;index++) {
    const photo=page.getByTestId('basket-editor-photo').nth(index).getByTestId('item-photo');
    await photo.scrollIntoViewIfNeeded();
    await expect.poll(()=>photo.evaluate((image:HTMLImageElement)=>image.complete&&image.naturalWidth>0)).toBe(true);
    await expect(photo).toHaveAttribute('alt',items[index].image.alt);
  }
  // Current comparisons retain the actual date. If sources have aged out, use an
  // explicit historical date only for the populated comparison-photo check.
  const comparisonDate=status.status==='stale'?status.max_observed_on:status.as_of;
  if(status.status==='stale') {
    await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
    await expect(page.getByText('No eligible observations are available for this basket. The total is unknown.')).toBeVisible();
    await expect(page.getByLabel('Comparison date',{exact:true})).toHaveValue(status.as_of);
    await page.goto(`/basket?${new URLSearchParams({...params,as_of:comparisonDate})}`);
  }
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.locator('.basket-results')).toBeVisible();
  await expect(page.getByTestId('basket-store-thumbnails').first().getByTestId('item-photo')).toHaveCount(3);
  await page.locator('.basket-store summary').first().click();
  await expect(page.locator('.basket-store').first().locator('.basket-breakdown').getByTestId('item-photo')).toHaveCount(3);
  await page.screenshot({path:resolve(output,'real-desktop.png')});
  for(const width of [320,390]) {
    await page.setViewportSize({width,height:844});
    await page.locator('.basket-lines').scrollIntoViewIfNeeded();
    await page.screenshot({path:resolve(output,`real-${width}-editor.png`)});
    await page.locator('.basket-store').first().scrollIntoViewIfNeeded();
    await page.screenshot({path:resolve(output,`real-${width}-comparison.png`)});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  }
  await page.locator('#basket-photo-credits > summary').click();
  await expect(page.locator('#basket-photo-credits li')).toHaveCount(3);
  expect(errors).toEqual([]);
  writeFileSync(resolve(output,'live-verification.json'),JSON.stringify({verified_at_utc:new Date().toISOString(),
    current_as_of:status.as_of,comparison_as_of:comparisonDate,source_status:status.status,
    release_id:status.release_id,item_codes:items.map(item=>item.item_code),
    editor_photos_decoded:3,comparison_photos:3,page_errors:errors},null,2)+'\n');
});
