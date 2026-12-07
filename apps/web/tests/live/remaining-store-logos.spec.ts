import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect,test} from '@playwright/test';

test('remaining published logos render with unchanged recorded comparisons',async({page,request})=>{
  const out=resolve('../../.cache/browser-captures/remaining-store-logos');mkdirSync(out,{recursive:true});
  const baseline=JSON.parse(readFileSync(resolve(out,'before-publication.json'),'utf8'));
  const api=process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN??'http://127.0.0.1:8000';
  const status=await(await request.get(`${api}/api/v1/data-status`)).json();expect(status).toEqual(baseline.status);
  const strip=(value:unknown):unknown=>Array.isArray(value)?value.map(strip):value&&typeof value==='object'?
    Object.fromEntries(Object.entries(value).filter(([key])=>key!=='chain').map(([key,value])=>[key,strip(value)])):value;
  const params={district:'pilot-district-1',as_of:status.max_observed_on,release_id:status.release_id};
  const prices=await(await request.get(`${api}/api/v1/items/1/prices`,{params:{...params,limit:'100'}})).json();
  expect(strip(prices)).toEqual(strip(baseline.prices));
  const saved=[{item_code:1,item:'AYAM BERSIH - STANDARD',unit:'1kg',quantity:'1'},
    {item_code:1110,item:'TELUR AYAM GRED B',unit:'30 biji',quantity:'1'}];
  const body={...params,limit:100,items:saved.map(line=>({item_code:line.item_code,quantity:line.quantity}))};
  const basket=await(await request.post(`${api}/api/v1/basket/compare`,{data:body})).json();
  expect(strip(basket)).toEqual(strip(baseline.basket));
  const seen=new Set<string>();const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  for(const district of ['pilot-district-1','pilot-district-2']) {
    await page.goto(`/items/1?${new URLSearchParams({...params,district})}`);
    await expect(page.getByRole('button',{name:'Add AYAM BERSIH - STANDARD to basket',exact:true})).toBeEnabled();
    const show=page.getByRole('button',{name:/Show all \d+ stores/});if(await show.isVisible())await show.click();
    for(const logo of await page.getByTestId('store-price-row').getByTestId('store-logo').all()) {
      await logo.scrollIntoViewIfNeeded();await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
      seen.add((await logo.getAttribute('src'))!.split('/chains/')[1].split('/')[0]);
    }
    await page.getByText('Find or sort stores', {exact: true}).click();
    await page.getByLabel('Find a store').fill(district==='pilot-district-1'?'MASLEE':'SEGI');
    for(const width of [320,390]) {
      await page.setViewportSize({width,height:844});await page.getByTestId('store-price-row').first().scrollIntoViewIfNeeded();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      await page.screenshot({path:resolve(out,`real-${width}-${district}-prices.png`)});
    }
  }
  await page.evaluate(lines=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines})),saved);
  await page.goto(`/basket?${new URLSearchParams(params)}`);await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.locator('.basket-results')).toBeVisible();
  const more=page.getByRole('button',{name:'Show more stores'});if(await more.isVisible())await more.click();
  const card=page.locator('.basket-store').filter({has:page.getByText('MASLEE LARKIN IDAMAN',{exact:true})});
  await expect(card.getByTestId('store-logo')).toHaveAttribute('src',/chains\/maslee\//);
  for(const width of [320,390,1440]) {
    await page.setViewportSize({width,height:width===1440?1000:844});await card.scrollIntoViewIfNeeded();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:resolve(out,`real-${width}-basket.png`)});
  }
  expect(errors).toEqual([]);
  writeFileSync(resolve(out,'live-verification.json'),JSON.stringify({release_id:status.release_id,row_count:status.row_count,
    observed_logo_chains:[...seen].sort(),comparison_as_of:params.as_of,native_prices_and_basket_unchanged:true,page_errors:errors},null,2)+'\n');
});
