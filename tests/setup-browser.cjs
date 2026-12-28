// Run with playwright + qrcode installed, from the repository root.
// Synthetic payloads isolate the camera/image pipeline from the Sesame parser.
const {chromium} = require('playwright');
const qr = require('qrcode');
const assert = require('node:assert/strict');
const fs = require('node:fs');
(async()=>{
 const browser = await chromium.launch();
 try {
 const page = await browser.newPage({viewport:{width:360,height:760},permissions:['clipboard-read','clipboard-write']});
 page.setDefaultTimeout(4500);
 const origin = 'https://example.test';
 const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*', route=>{
   const url = new URL(route.request().url());
   if (url.origin!==origin || !/^\/[a-zA-Z0-9/.\-]*$/.test(url.pathname)) {errors.push('unexpected request');return route.abort();}
   if(url.pathname==='/parse.js')return route.fulfill({contentType:'application/javascript',body:`window.SesameQR={parse(text){if(!['first','second'].includes(text))throw Error('bad');return {name:text,model:'sesame_5_pro',mac:'CA:FE:BA:BE:12:3'+(text==='first'?1:2),secret:(text==='first'?'01':'02').repeat(16)}}}`});
   return route.fulfill({path:'docs'+(url.pathname==='/'?'/index.html':url.pathname)});
 });
 await page.goto(origin);
 const $=s=>page.locator(s);
 await $('#camera').waitFor({timeout:2000});
 const image=await qr.toDataURL('first',{width:400});
 await page.evaluate(async src=>{
   const img=new Image();img.src=src;await img.decode();const c=document.createElement('canvas'); c.width=c.height=400;c.getContext('2d').drawImage(img,0,0);
   navigator.mediaDevices.getUserMedia=async()=>{
     window.feed=c.captureStream(10);
     const timer=setInterval(()=>window.feed.active?c.getContext('2d').drawImage(img,0,0):clearInterval(timer),100);
     return window.feed;
   };
 },image);
 await $('#camera').click();await $('#locks input').first().waitFor();
 assert.equal(await page.evaluate(()=>window.feed.getTracks()[0].readyState),'ended');
 const load=async name=>$('#file').setInputFiles({name:'synthetic.png',mimeType:'image/png',buffer:await qr.toBuffer(name)});
 await load('first');await page.getByText(/already listed/).waitFor();
 await load('second');await $('#locks input').nth(1).waitFor();
 await $('#version').fill('v1.2.3');
 assert.equal((await $('#device').textContent()).match(/path: packages\/lock.yaml/g).length,2);
 assert.ok(!(await $('body').innerText()).includes('01'.repeat(16)));
 await $('#copySecrets').click();assert.ok((await page.evaluate(()=>navigator.clipboard.readText())).includes('02'.repeat(16)));
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),360);
 await $('#clear').click(); assert.equal(await $('#locks input').count(),0);
 assert.equal(await $('#device').textContent(),''); assert.deepEqual(errors,[]);
 console.log('Passed: simulated camera, release, duplicate, screenshot, multi YAML, masked secrets, clipboard, layout, reset');
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
