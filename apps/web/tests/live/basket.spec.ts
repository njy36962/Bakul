import {mkdirSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect,test} from '@playwright/test';

test('real pilot basket matches API totals and stays usable at phone and desktop widths',async({page,request})=>{
  const api=process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN??'http://127.0.0.1:8000';
  const status=await(await request.get(`${api}/api/v1/data-status`)).json();
  const output=resolve('../../.cache/browser-captures/basket');mkdirSync(output,{recursive:true});
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  const checks=[];
  for(const district of status.districts) {
    const params={district:district.district_id,as_of:status.as_of,release_id:status.release_id};
    const catalogue=await(await request.get(`${api}/api/v1/items`,{params})).json();
    const lines=[1,1110].map(code=>{
      const item=catalogue.items.find((candidate:{item_code:number})=>candidate.item_code===code);
      return {item_code:code,item:item.item,unit:item.unit,quantity:code===1?'0.5':'1'};
    });
    await page.goto('/');
    await page.evaluate(lines=>localStorage.setItem('bakul.basket.v1',JSON.stringify({version:1,lines})),lines);
    await page.goto(`/basket?${new URLSearchParams(params)}`);
    const expectedResponse=await request.post(`${api}/api/v1/basket/compare`,{data:{...params,items:lines.map(line=>({item_code:line.item_code,quantity:line.quantity,expected_item:line.item,expected_unit:line.unit}))}});
    expect(expectedResponse.ok()).toBe(true);const expected=await expectedResponse.json();
    writeFileSync(resolve(output,`${district.district_id}.json`),JSON.stringify(expected,null,2)+'\n');
    await expect(page.getByRole('button',{name:'Compare recorded prices',exact:true})).toBeEnabled();
    const resultResponse=page.waitForResponse(response=>response.url().endsWith('/basket/compare')&&response.request().method()==='POST');
    await page.getByRole('button',{name:'Compare recorded prices',exact:true}).click();
    expect(await(await resultResponse).json()).toEqual(expected);
    await expect(page.getByRole('heading',{name:'Recorded basket estimates',exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await expect(page.locator('#complete-heading')).toContainText(`(${expected.complete_count})`);
    if(expected.has_more_complete||expected.has_more_partial) {
      await page.getByRole('button',{name:'Show more stores'}).click();
      await expect(page.locator('.basket-store:not(.basket-partial)')).toHaveCount(Math.min(50,expected.complete_count));
    }
    checks.push({district:district.district_id,complete:expected.complete_count,partial:expected.partial_count,
      unavailable:expected.unavailable_count,best_complete:expected.complete_stores[0]?.total??null,
      theoretical:expected.multi_store.total,theoretical_stores:expected.multi_store.store_count});
    if(district.district_id==='pilot-district-1') {
      await page.screenshot({path:resolve(output,'real-desktop.png')});
      for(const width of [320,360,390,430]) {
        await page.setViewportSize({width,height:844});
        await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}));
        expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
        if([320,390].includes(width))await page.screenshot({path:resolve(output,`real-${width}-editor.png`)});
        await page.locator('.basket-store summary').first().click();
        await page.locator('.basket-store').first().scrollIntoViewIfNeeded();
        expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
        if([320,390].includes(width))await page.screenshot({path:resolve(output,`real-${width}-results.png`)});
        await page.locator('.basket-store summary').first().click();
      }
      await page.setViewportSize({width:1440,height:1000});
    }
  }
  // The added catalogue/detail controls also pass the narrow-layout check.
  for(const width of [320,360,390,430]) {
    await page.setViewportSize({width,height:844});
    for(const [name,url] of [['catalogue','/?q=47'],['item','/items/47']] as const) {
      await page.goto(url);await expect(page.getByRole('button',{name:/^Add IKAN CENCARU/})).toBeEnabled();
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      if([320,390].includes(width))await page.screenshot({path:resolve(output,`real-${width}-${name}.png`),fullPage:true});
    }
  }
  expect(errors).toEqual([]);
  writeFileSync(resolve(output,'live-verification.json'),JSON.stringify({verified_at_utc:new Date().toISOString(),
    as_of:status.as_of,release_id:status.release_id,source_observed_through:status.max_observed_on,
    row_count:status.row_count,checks,phone_widths:[320,360,390,430],page_errors:errors},null,2)+'\n');
});
