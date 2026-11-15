import {readFileSync} from 'node:fs';
import {expect,it} from 'vitest';
import {chainLogoSchema,retailChainSchema,storePriceSchema} from '../../src/lib/contracts.ts';

const manifest=JSON.parse(readFileSync(new URL('../../../../configs/store_brands.json',import.meta.url),'utf8'));
const chain=manifest.chains.find((chain:{chain_id:string})=>chain.chain_id==='mydin');
const logo={...chain.logo,asset_id:'00000000-0000-4000-8000-000000000001',
  variants:chain.logo.variants.map((variant:{object_key:string;width:number;height:number})=>
    ({url:`/media/${variant.object_key}`,width:variant.width,height:variant.height}))};
const price={premise_code:1,premise:'Store',address:null,premise_type:null,price:'10.00',observed_on:'2026-11-11',age_days:1};
it('retains reviewed logo provenance and accepts unbranded or no-logo stores',()=>{
  const value=storePriceSchema.parse({...price,chain:{chain_id:'mydin',chain_name:'MYDIN',logo}});
  expect(value.chain?.logo?.license_name).toBe('Public domain');
  expect(value.price).toBe('10.00');
  expect(storePriceSchema.parse(price).chain).toBeUndefined();
  expect(retailChainSchema.parse({chain_id:'aeon-big',chain_name:'AEON BiG',logo:null}).logo).toBeNull();
});
it('invalid optional brand media never discards a valid recorded price',()=>{
  for(const patch of [{kind:'illustrative_photo'},{variants:[{url:'javascript:bad',width:96,height:20}]},
    {variants:[...logo.variants].reverse()},{source_url:'http://unsafe.test/logo'}]) {
    expect(chainLogoSchema.safeParse({...logo,...patch}).success).toBe(false);
    const value=storePriceSchema.parse({...price,chain:{chain_id:'mydin',chain_name:'MYDIN',logo:{...logo,...patch}}});
    expect(value.chain?.logo).toBeNull();expect(value.price).toBe('10.00');
  }
  expect(storePriceSchema.parse({...price,chain:{invalid:true}}).chain).toBeNull();
});
