import {mkdirSync,writeFileSync,readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect,test} from '@playwright/test';

test('real reviewed branch logos render without changing recorded prices or baskets',async({page,request})=>{
  const api=process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN??'http://127.0.0.1:8000';
  const status=await(await request.get(`${api}/api/v1/data-status`)).json();
  const output=resolve('../../.cache/browser-captures/store-brands');mkdirSync(output,{recursive:true});
  const baseline=JSON.parse(readFileSync(resolve(output,'before-publication.json'),'utf8'));
  expect(status.release_id).toBe(baseline.status.release_id);expect(status.row_count).toBe(baseline.status.row_count);
  const strip=(value:unknown):unknown=>Array.isArray(value)?value.map(strip):value&&typeof value==='object'?
    Object.fromEntries(Object.entries(value).filter(([key])=>key!=='chain').map(([key,value])=>[key,strip(value)])):value;
  const asOf=status.max_observed_on;
  const observedBrands=new Set<string>();const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  for(const district of ['pilot-district-1','pilot-district-2']) {
    const params={district,as_of:asOf,release_id:status.release_id};
    const pricesResponse=await request.get(`${api}/api/v1/items/1/prices`,{params});expect(pricesResponse.ok()).toBe(true);
    const prices=await pricesResponse.json();
    if(district==='pilot-district-1')expect(strip(prices)).toEqual(strip(baseline.prices));
    const displayedPrices=await(await request.get(`${api}/api/v1/items/1/prices`,{params:{...params,limit:'100'}})).json();
    await page.goto(`/items/1?${new URLSearchParams(params)}`);
    if(prices.total>8)await page.getByRole('button',{name:`Show all ${prices.total} stores`,exact:true}).click();
    const branded=displayedPrices.prices.filter((row:{chain?:{logo:unknown}})=>row.chain?.logo);
    await expect(page.getByTestId('store-price-row').getByTestId('store-logo')).toHaveCount(branded.length);
    for(const logo of await page.getByTestId('store-price-row').getByTestId('store-logo').all()) {
      await logo.scrollIntoViewIfNeeded();
      await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
    }
    branded.forEach((row:{chain:{chain_id:string}})=>observedBrands.add(row.chain.chain_id));
    if(district==='pilot-district-1') {
      await page.getByText('Find or sort stores', {exact: true}).click();
      await page.getByLabel('Find a store').fill('ECONSAVE');
      await expect(page.getByTestId('store-price-row').first().getByTestId('store-logo')).toHaveAttribute('src',/chains\/econsave\//);
      for(const width of [320,390]) {
        await page.setViewportSize({width,height:844});await page.getByTestId('store-price-row').first().scrollIntoViewIfNeeded();
        await page.screenshot({path:resolve(output,`real-${width}-prices.png`)});
        expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      }
    }
  }
  const params={district:'pilot-district-1',as_of:asOf,release_id:status.release_id};
  const saved=[{item_code:1,item:'AYAM BERSIH - STANDARD',unit:'1kg',quantity:'1'},
    {item_code:1110,item:'TELUR AYAM GRED B',unit:'30 biji',quantity:'1'}];
  const basketResponse=await request.post(`${api}/api/v1/basket/compare`,{data:{...params,items:saved.map(line=>({item_code:line.item_code,quantity:line.quantity}))}});
  expect(basketResponse.ok()).toBe(true);const basket=await basketResponse.json();
  expect(strip(basket)).toEqual(strip(baseline.basket));
  await page.evaluate(lines=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines})),saved);
  await page.goto(`/basket?${new URLSearchParams(params)}`);
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
  await expect(page.locator('.basket-results')).toBeVisible();
  if(basket.has_more_complete||basket.has_more_partial)await page.getByRole('button',{name:'Show more stores'}).click();
  const allResponse=await request.post(`${api}/api/v1/basket/compare`,{data:{...params,limit:100,items:saved.map(line=>({item_code:line.item_code,quantity:line.quantity}))}});
  const all=await allResponse.json();
  const mydin=all.complete_stores.find((store:{chain?:{chain_id:string}})=>store.chain?.chain_id==='mydin');expect(mydin).toBeTruthy();
  const card=page.locator('.basket-store').filter({has:page.getByText(mydin.premise,{exact:true})});
  await expect(card.locator('summary').getByTestId('store-logo')).toHaveAttribute('src',/chains\/mydin\//);
  for(const width of [320,390,1440]) {
    await page.setViewportSize({width,height:width===1440?1000:844});await card.scrollIntoViewIfNeeded();
    await page.screenshot({path:resolve(output,`real-${width}-basket.png`)});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  }
  expect(errors).toEqual([]);
  writeFileSync(resolve(output,'live-verification.json'),JSON.stringify({verified_at_utc:new Date().toISOString(),
    current_as_of:status.as_of,comparison_as_of:asOf,release_id:status.release_id,row_count:status.row_count,
    observed_logo_chains:[...observedBrands].sort(),native_price_and_basket_unchanged:true,
    mydin_basket_premise:mydin.premise,page_errors:errors},null,2)+'\n');
});
