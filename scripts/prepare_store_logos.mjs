import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {resolve,dirname,extname,sep} from 'node:path';
import sharp from 'sharp';

const root=resolve(import.meta.dirname,'..');
const sources=JSON.parse(await readFile(resolve(root,'configs/store_brand_sources.json'),'utf8'));
const manifestPath=resolve(root,'configs/store_brands.json');
const manifest=JSON.parse(await readFile(manifestPath,'utf8'));
const verify=process.argv.includes('--verify');
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
for(const source of sources.sources) {
  const path=resolve(root,source.source_path);
  if(!path.startsWith(resolve(root,'data/media/brand-review')+sep))throw new Error('Source path escapes reviewed logo directory');
  const bytes=await readFile(path);
  if(hash(bytes)!==source.source_sha256||bytes.length!==source.source_bytes)throw new Error(`Changed source: ${source.chain_id}`);
  if(extname(path)==='.svg') {
    const xml=bytes.toString('utf8');
    const supportedReference=value=> {
      if(value.startsWith('#'))return true;
      const jpeg=/^data:image\/jpeg;base64,([A-Za-z0-9+/]+={0,2})$/.exec(value);
      if(!jpeg)return false;
      const embedded=Buffer.from(jpeg[1],'base64');
      return embedded.length<=2_000_000&&embedded[0]===0xff&&embedded[1]===0xd8&&embedded[2]===0xff;
    };
    if(/<script|<foreignObject|<!DOCTYPE|<!ENTITY|@import|\bon\w+\s*=/i.test(xml)||
      [...xml.matchAll(/url\(\s*["']?([^"')\s]+)/gi)].some(match=>!match[1].startsWith('#'))||
      [...xml.matchAll(/(?:href|src)\s*=\s*["']([^"']*)["']/gi)].some(match=>!supportedReference(match[1])))
      throw new Error('Unsupported active or externally referenced SVG');
  }
  if(source.background&&!/^#[a-fA-F0-9]{6}$/.test(source.background))throw new Error('Invalid source logo background');
  let input=bytes;
  if(source.extract)input=await sharp(input,{limitInputPixels:16_000_000}).extract(source.extract).png().toBuffer();
  if(source.trim)input=await sharp(input,{limitInputPixels:16_000_000}).trim({threshold:5}).png().toBuffer();
  const variants=[];
  for(const width of [96,192]) {
    let prepared=sharp(input,{limitInputPixels:16_000_000})
      .resize({width,withoutEnlargement:extname(path)!=='.svg'});
    if(source.background)prepared=prepared.flatten({background:source.background});
    const {data,info}=await prepared
      .webp({lossless:true,effort:6}).toBuffer({resolveWithObject:true});
    if(data.length>50_000)throw new Error('Logo variant exceeds 50kB');
    const digest=hash(data);
    const object_key=`chains/${source.chain_id}/${source.source_sha256.slice(0,16)}/${info.width}-${digest.slice(0,12)}.webp`;
    const output=resolve(root,'apps/web/static/media',object_key);
    if(verify) {
      if(hash(await readFile(output))!==digest)throw new Error(`Variant mismatch: ${object_key}`);
    } else {await mkdir(dirname(output),{recursive:true});await writeFile(output,data);}
    if(!variants.some(variant=>variant.width===info.width))variants.push({object_key,width:info.width,height:info.height,bytes:data.length,sha256:digest});
  }
  const chain=manifest.chains.find(chain=>chain.chain_id===source.chain_id);
  if(!chain)throw new Error(`Unbound reviewed source: ${source.chain_id}`);
  const logo={kind:'retail_chain_logo',alt:`${source.chain_name} logo`,title:`${source.chain_name} logo`,
    author:source.author,source_url:source.file_page,license_name:source.license_name,license_url:source.license_url,
    changes:source.extract||source.trim?
      `${source.extract?'Extracted the complete mark from co-branded artwork. ':''}${source.trim?'Removed empty outer canvas. ':''}Resized; metadata removed; losslessly converted to WebP. No mark redrawing or recolouring.`:
      source.background?
      'Resized; rasterised; metadata removed; losslessly converted to WebP on the retailer website background. No cropping or recolouring of the mark.':
      'Resized; rasterised where needed; metadata removed; losslessly converted to WebP. No cropping or recolouring.',
    source_sha256:source.source_sha256,reviewed_on:source.reviewed_on,
    review_note:`${source.review_note} ${source.usage_basis}`,trademark_notice:source.trademark_notice,variants};
  if(verify&&JSON.stringify(chain.logo)!==JSON.stringify(logo))throw new Error(`Manifest mismatch: ${source.chain_id}`);
  chain.logo=logo;chain.fallback_reason=null;
  console.log(`${verify?'Verified':'Prepared'} ${source.chain_id}: ${variants.length} variants`);
}
if(!verify)await writeFile(manifestPath,JSON.stringify(manifest,null,2)+'\n');
