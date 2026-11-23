// Landless one-off research leads. This does NOT publish unverified findings.
const PORTALS = [
  "landsearch.com","landwatch.com","landandfarm.com","land.com",
  "realtor.com","redfin.com","zillow.com","loopnet.com","crexi.com",
  "bizbuysell.com","unitedcountry.com","idealista.com","fotocasa.es",
  "kyero.com","thinkspain.com","clasificadosonline.com","finditpr.com",
  "compraymudate.com","inmuebles24.com","easybroker.com",
  "vivanuncios.com.mx","point2homes.com","landflip.com"
];
const regions={all:"",west:"Oregon Washington California Arizona New Mexico Nevada Colorado",PR:"Puerto Rico",MX:"Mexico",ES:"Spain",OR:"Oregon",WA:"Washington",CA:"California",AZ:"Arizona",NM:"New Mexico",NV:"Nevada",CO:"Colorado"};
const allowedURL = value => {
  try {const u=new URL(value);return u.protocol==="https:" && !u.username && !u.password && !['localhost','127.0.0.1'].includes(u.hostname) && !u.hostname.endsWith('.local') ? u : null;} catch {return null;}
};
const trusted = u => PORTALS.some(d => u.hostname===d || u.hostname.endsWith("."+d));
function decode(s="") {
  return s.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g,"$1")
   .replace(/<[^>]*>/g,"")
   .replace(/&(#x[0-9a-f]+|#[0-9]+|amp|lt|gt|quot|apos|nbsp);/gi,(m,c)=>{
      const named={amp:"&",lt:"<",gt:">",quot:'"',apos:"'",nbsp:" "};
      if(c[0]==="#"){const n=c[1].toLowerCase()==="x"?parseInt(c.slice(2),16):parseInt(c.slice(1),10);return n>0&&n<=0x10ffff?String.fromCodePoint(n):"";}
      return named[c.toLowerCase()]??m;
   }).trim();
}
function tag(body,name) { const m=body.match(new RegExp("<"+name+"(?:\\s[^>]*)?>([\\s\\S]*?)<\\/"+name+">","i"));return m?decode(m[1]):""; }
function parseRSS(xml) {
  return [...xml.matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi)].map(([,body]) => {
    const url=allowedURL(tag(body,"link"));
    if(!url || !trusted(url))return null;
    return {title:tag(body,"title").slice(0,180),summary:tag(body,"description").slice(0,320),url:url.href,site:url.hostname.replace(/^www\./,"")};
  }).filter(Boolean);
}
async function rss(query){
  const url="https://www.bing.com/search?format=rss&q="+encodeURIComponent(query);
  const res=await fetch(url,{headers:{"Accept":"application/rss+xml, application/xml, text/xml","User-Agent":"Mozilla/5.0 (compatible; LandlessSearch/1.0)"},signal:AbortSignal.timeout(9500)});
  if(!res.ok)throw new Error("Search provider returned "+res.status);
  const body=await res.text();
  if(!/<rss\b|<item\b/i.test(body))throw new Error("Search provider returned no RSS");
  return parseRSS(body);
}
function ogImage(htmlText,page){
 const metas=htmlText.match(/<meta\s[^>]*>/gi)||[];
 for(const meta of metas){
   if(!/(?:property|name)\s*=\s*["'](?:og:image|twitter:image)(?::url)?["']/i.test(meta))continue;
   const match=meta.match(/content\s*=\s*(?:"([^"]+)"|'([^']+)')/i);
   if(!match)continue;
   let val=decode(match[1]||match[2]);
   try{val=new URL(val,page).href;}catch{continue;}
   const u=allowedURL(val);if(u)return u.href;
 }
 return "";
}
async function preview(record){
  try{
    const u=allowedURL(record.url);if(!u||!trusted(u))return record;
    const resp=await fetch(u.href,{headers:{"Accept":"text/html","User-Agent":"Mozilla/5.0"},signal:AbortSignal.timeout(4500)});
    if(!resp.ok||!String(resp.headers.get("content-type")||"").includes("text/html"))return record;
    const final=allowedURL(resp.url);
    if(!final||!trusted(final))return record;
    const page=(await resp.text()).slice(0,180000);
    record.image=ogImage(page,final.href);
  }catch{}
  return record;
}
export default async (request) => {
 const json=(data,status=200)=>Response.json(data,{status,headers:{"Cache-Control":"no-store"}});
 if(request.method!=="GET")return json({error:"Use GET"},405);
 const params=new URL(request.url).searchParams;
 const q=(params.get("q")||"").trim().replace(/\s+/g," ").slice(0,90);
 const region=(params.get("region")||"all").toUpperCase();
 const selected=Object.keys(regions).find(x=>x.toUpperCase()===region)||"all";
 if(q.length<3)return json({error:"Enter at least 3 characters"},400);
 if(!/^[\p{L}\p{N}\s.,'&+\-/()!?áéíóúñü]+$/u.test(q))return json({error:"Use plain search words"},400);
 const where=regions[selected] ? " "+regions[selected] : "";
 const base=q+where+" property for sale -rental -airbnb";
 let queries=[base+" site:landsearch.com",base+" site:landwatch.com",base+" site:realtor.com",base+" site:idealista.com OR site:clasificadosonline.com",base];
 if(selected==="west")queries=[
   q+" property for sale (Oregon OR Washington) site:landsearch.com",
   q+" property for sale (California OR Arizona OR New Mexico) site:landsearch.com",
   q+" property for sale (Nevada OR Colorado) site:landwatch.com",
   q+" property for sale (Oregon OR Washington OR California) site:realtor.com",
   q+" hot spring land property for sale western United States"
 ];
 if(selected==="PR")queries[3]=q+" Puerto Rico casa terreno venta site:clasificadosonline.com";
 if(selected==="MX")queries[3]=q+" mexico propiedad venta site:inmuebles24.com";
 if(selected==="ES")queries[3]=q+" españa finca casa venta site:idealista.com";
 const runs=await Promise.allSettled(queries.map(rss));
 const leads=new Map();
 let succeeded=0;
 for(const run of runs){
   if(run.status!=="fulfilled")continue;
   succeeded++;
   for(const item of run.value){
     const key=item.url.replace(/\/$/,"").replace(/[?].*$/,"");
     if(!leads.has(key))leads.set(key,item);
   }
 }
 const items=[...leads.values()].slice(0,14).map(v=>({...v,image:""}));
 await Promise.all(items.slice(0,9).map(preview));
 return json({query:q,region:selected,searched:succeeded,totalSources:queries.length,items,status:succeeded?"ok":"unavailable",disclaimer:"Research leads only. Price, availability, photos and legal status are not independently verified."});
};
export const config={rateLimit:{action:"rate_limit",aggregateBy:"ip",windowSize:60,windowLimit:8}};
