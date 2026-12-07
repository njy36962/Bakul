import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect,test} from '@playwright/test';

test('real Maslee Express and TF badges preserve prices and exact source fascia',async({page,request})=>{
  const api=process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN??'http://127.0.0.1:8000';
  const out=resolve('../../.cache/browser-captures/store-brands-expansion');mkdirSync(out,{recursive:true});
  const baseline=JSON.parse(readFileSync(resolve(out,'before-publication.json'),'utf8'));
  const status=await(await request.get(`${api}/api/v1/data-status`)).json();
  expect(status).toEqual(baseline.status);
  const strip=(v:unknown):unknown=>Array.isArray(v)?v.map(strip):v&&typeof v==='object'?
    Object.fromEntries(Object.entries(v).filter(([key])=>key!=='chain').map(([key,value])=>[key,strip(value)])):v;
  const params={district:'pilot-district-1',as_of:baseline.status.max_observed_on,release_id:status.release_id};
  const current=await(await request.get(`${api}/api/v1/items/1/prices`,{params:{...params,limit:'100'}})).json();
  expect(strip(current)).toEqual(strip(baseline.prices));
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  const counts:Record<string,number>={};
  for(const district of ['pilot-district-1','pilot-district-2']) {
    const context={...params,district};
    const prices=await(await request.get(`${api}/api/v1/items/1/prices`,{params:{...context,limit:'100'}})).json();
    const expected=prices.prices.filter((row:{chain?:{chain_id:string}})=>['maslee-express','tf-value-mart'].includes(row.chain?.chain_id??''));
    counts[district]=expected.length;expect(expected.length).toBeGreaterThan(0);
    await page.goto(`/items/1?${new URLSearchParams(context)}`);
    if(prices.total>8)await page.getByRole('button',{name:`Show all ${prices.total} stores`,exact:true}).click();
    await page.getByText('Find or sort stores', {exact: true}).click();
    await page.getByLabel('Find a store').fill(district==='pilot-district-1'?'MASLEE':'TF VALUE');
    const rows=page.getByTestId('store-price-row');
    for(const logo of await rows.getByTestId('store-logo').all()) {
      await logo.scrollIntoViewIfNeeded();await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
    }
    if(district==='pilot-district-1') {
      const plain=rows.filter({has:page.getByText('MASLEE LARKIN IDAMAN',{exact:true})});
      await expect(plain.getByTestId('store-logo')).toHaveAttribute('src',/chains\/maslee\//);
      await expect(rows.getByTestId('store-logo')).toHaveCount(8);
    } else await expect(rows.getByTestId('store-logo')).toHaveCount(2);
    for(const width of [320,390]) {
      await page.setViewportSize({width,height:844});await rows.first().scrollIntoViewIfNeeded();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      await page.screenshot({path:resolve(out,`real-${width}-${district}-prices.png`)});
    }
  }
  const saved=[{item_code:1,item:'AYAM BERSIH - STANDARD',unit:'1kg',quantity:'1'},
    {item_code:1110,item:'TELUR AYAM GRED B',unit:'30 biji',quantity:'1'}];
  const body={...params,limit:100,items:saved.map(line=>({item_code:line.item_code,quantity:line.quantity}))};
  const basket=await(await request.post(`${api}/api/v1/basket/compare`,{data:body})).json();
  expect(strip(basket)).toEqual(strip(baseline.basket));
  await page.evaluate(lines=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines})),saved);
  await page.goto(`/basket?${new URLSearchParams(params)}`);
  await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();await expect(page.locator('.basket-results')).toBeVisible();
  const more=page.getByRole('button',{name:'Show more stores'});if(await more.isVisible())await more.click();
  for(const [chain,name] of [['maslee-express','MASLEE EXPRESS KEMPAS'],['tf-value-mart','TF VALUE MART U-MALL PULAI UTAMA']]) {
    const card=page.locator('.basket-store').filter({has:page.getByText(name,{exact:true})});
    const logo=card.locator('summary').getByTestId('store-logo');await expect(logo).toHaveAttribute('src',new RegExp(`chains/${chain}/`));
    for(const width of [320,390,1440]) {
      await page.setViewportSize({width,height:width===1440?1000:844});await card.scrollIntoViewIfNeeded();
      await expect.poll(()=>logo.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      await page.screenshot({path:resolve(out,`real-${width}-${chain}-basket.png`)});
    }
  }
  const partial=page.locator('.basket-partial').filter({has:page.getByText('MASLEE EXPRESS BANDAR BARU UDA',{exact:true})});
  await expect(partial.getByTestId('store-logo')).toHaveAttribute('src',/chains\/maslee-express\//);
  await page.setViewportSize({width:390,height:844});await partial.scrollIntoViewIfNeeded();
  await page.screenshot({path:resolve(out,'real-390-partial.png')});
  expect(errors).toEqual([]);
  writeFileSync(resolve(out,'live-verification.json'),JSON.stringify({verified_at_utc:new Date().toISOString(),current_as_of:status.as_of,
    comparison_as_of:params.as_of,release_id:status.release_id,row_count:status.row_count,observed_new_logo_rows:counts,
    native_prices_and_basket_unchanged:true,non_express_maslee_has_distinct_mark:true,page_errors:errors},null,2)+'\n');
});
