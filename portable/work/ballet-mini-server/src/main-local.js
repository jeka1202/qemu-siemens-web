import http from 'node:http';
import zlib from 'node:zlib';
import { BalletServer } from './BalletServer.js';
const server=new BalletServer();
let requests=0, errors=0, active=0;
const LIMIT=1024*1024;
const httpServer=http.createServer({requestTimeout:35000,headersTimeout:10000},async(req,res)=>{
 const respond=(status,body,headers={})=>{if(!res.destroyed&&!res.writableEnded)res.writeHead(status,{...headers,'Content-Length':Buffer.byteLength(body),'Connection':'close'}).end(body);};
 if(req.method==='GET'&&req.url==='/__health__')return respond(200,JSON.stringify({service:'ballet-mini-local',pid:process.pid,requests,errors,active}),{'Content-Type':'application/json'});
 if(req.method!=='POST'||req.url!=='/')return respond(404,'Not found');
 if(active>=2)return respond(503,'Busy');
 active++;requests++;
 try{
  let chunks=[],len=0;
  for await(const chunk of req){len+=chunk.length;if(len>LIMIT)throw Error();chunks.push(chunk);}
  let body=Buffer.concat(chunks);const enc=req.headers['content-encoding'];
  if(enc==='gzip')body=zlib.gunzipSync(body,{maxOutputLength:LIMIT});
  else if(enc==='deflate')body=zlib.inflateSync(body,{maxOutputLength:LIMIT});
  else if(enc&&enc!=='identity')throw Error();
  const reply=await server.handle(body);
  respond(reply.status,reply.body,reply.headers);
 }catch{errors++;respond(400,'Invalid request');}
 finally{active--;}
});
httpServer.listen(9123,'127.0.0.1',()=>console.log('BalletMiniServer listening on 127.0.0.1:9123'));
