import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const helper=fileURLToPath(new URL('../../../webui/ballet_renderer.py',import.meta.url));
function render(url) {
 return new Promise((resolve,reject)=>{
  const child=spawn(process.env.BALLET_PYTHON || 'python',['-B',helper],{windowsHide:true,stdio:['pipe','pipe','ignore']});
  let chunks=[],len=0,done=false;
  const finish=(err,value)=>{if(done)return;done=true;clearTimeout(timer);err?reject(err):resolve(value);};
  const timer=setTimeout(()=>{child.kill();finish(new Error('Page request timed out'));},25000);
  child.on('error',()=>finish(new Error('Renderer unavailable')));
  child.stdin.on('error',()=>{});
  child.stdout.on('data',b=>{len+=b.length;if(len>262144){child.kill();finish(new Error('Page too large'));}else chunks.push(b);});
  child.on('close',code=>{try{if(code!==0)throw Error();const p=JSON.parse(Buffer.concat(chunks).toString());if(p.error)throw Error();finish(null,p);}catch{finish(new Error('Unable to load the public web page'));}});
  child.stdin.end(JSON.stringify({url}));
 });
}
export class Browser {
 async start(){}
 async loadPage(obml,url){
  const page=await render(url);
  obml.setUrl(page.url);obml.setTitle(page.title);
  obml.style({bold:true,pad:2}).plus().text(page.title).plus().style();
  let linked=false;
  for(const [kind,value] of page.tokens){
   if(kind==='link' && /^https?:\/\//i.test(value)){if(linked)obml.linkEnd();obml.link(value).style({color:0x0000ff,underline:true});linked=true;}
   else if(kind==='endlink'&&linked){obml.linkEnd().style();linked=false;}
   else if(kind==='br')obml.br();
   else if(kind==='text')obml.text(value);
  }
  if(linked)obml.linkEnd();
  obml.end();
 }
}
