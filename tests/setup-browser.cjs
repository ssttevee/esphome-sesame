// Run with playwright + qrcode installed, from the repository root.
// Synthetic OS3 shares pass through jsQR, Web Crypto and the YAML generator.
const {chromium} = require('playwright');
const qr = require('qrcode');
const assert = require('node:assert/strict');
function share(n) {
 const payload = Buffer.concat([Buffer.of(7),Buffer.alloc(16,n),Buffer.alloc(6),Buffer.alloc(16,n+10)]);
 return `ssm://UI?t=sk&sk=${payload.toString('base64')}&l=${n-1}&n=Front%20${n===1?'Top':'Bottom'}`;
}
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
   if (process.argv[2] && url.pathname === '/') return route.fulfill({path:process.argv[2]});
   return route.fulfill({path:'docs'+(url.pathname==='/'?'/index.html':url.pathname)});
 });
 await page.goto(origin);
 const $=s=>page.locator(s);
 await $('#camera').waitFor({timeout:2000});
 const image=await qr.toDataURL(share(1),{width:400});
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
 assert.match(await $('#device').textContent(), /sesame_model: sesame_5_pro/);
 await load(share(1));await page.getByText(/already listed/).waitFor();
 await $('#locks summary').click();await $('.tag').fill('Home Assistant');
 assert.equal(await $('#locks input[type=checkbox]').count(),1);
 await $('[data-option="operation_details"]').check();
 assert.match(await $('#device').textContent(),/sesame_command_tag: "Home Assistant"/);
 await load(share(2));await $('#locks .name').nth(1).waitFor();
 assert.equal((await $('#device').textContent()).match(/sesame_operation_details: true/g).length,1);
 await $('#version').fill('v1.2.3');
 assert.equal((await $('#device').textContent()).match(/path: packages\/lock.yaml/g).length,2);
 assert.ok(!(await $('body').innerText()).includes('01'.repeat(16)));
 await $('#copySecrets').click();assert.ok((await page.evaluate(()=>navigator.clipboard.readText())).includes('02'.repeat(16)));
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),360);
 await $('#clear').click(); assert.equal(await $('#locks input').count(),0);
 assert.equal(await $('#device').textContent(),''); assert.deepEqual(errors,[]);
 console.log('Passed: simulated camera, release, duplicate, screenshot, multi YAML, masked secrets, clipboard, layout, reset');
 assert.ok(await $('#manual summary').isVisible(), 'manual entry available alongside QR');
 await $('#manual summary').click();
 await $('#address').fill('ca:fe:00:00:00:01');
 await $('#key').fill('bad-key');
 await $('#add').click();
 assert.match(await $('#notice').innerText(), /32/);
 assert.equal(await $('#key').getAttribute('type'),'password');
 await $('#key').fill('03'.repeat(16));
 await $('#add').click();
 assert.equal(await $('#locks code').innerText(),'CA:FE:00:00:00:01');
 assert.equal(await $('#key').inputValue(),'');
 await $('#locks select').selectOption('sesame_6');
 await $('#locks .name').fill('Porch');
 assert.match(await $('#device').textContent(), /Porch/);
 await $('#manual summary').click();
 await $('#key').fill('04'.repeat(16));
 await $('#clear').click();
 assert.equal(await $('#key').inputValue(),'');
 console.log('Passed: manual MAC entry, validation, editing and clear');
 await $('#manual summary').click();
 await $('#address').fill('0b0b0b0b-0b0b-0b0b-0b0b-0b0b0b0b0b0b');
 await $('#key').fill('01'.repeat(16));
 await $('#add').click();
 await $('#locks code').waitFor();
 await load(share(1)); await page.getByText(/already listed/).waitFor();
 await $('#clear').click();
 console.log('Passed: UUID entry matches QR');
 await page.goto(origin+'/#migrate');
 assert.ok(await $('#yaml').isVisible(), 'migration link opens paste panel');
 const base='esphome:\n  name: sample\nesp32:\n  board: esp32dev\n  framework:\n    type: esp-idf\nwifi:\n  ssid: example\n  password: synthetic-only\n';
 const single=await page.evaluate(()=>generate([{name:'Garden',model:'sesame_5',mac:'CA:FE:00:00:00:01',secret:'03'.repeat(16)}],'v1.2.3').device);
 await $('#yaml').fill(base+single);
 await $('#import').click();
 await $('#locks .name').waitFor();
 assert.equal(await $('#yaml').inputValue(),'');
 assert.equal(await $('#version').inputValue(),'v1.2.3');
 assert.equal(await $('#copySecrets').isVisible(),false);
 await $('#locks .name').fill('Patio');
 assert.equal(await $('#device').textContent(),'');
 assert.ok(!(await $('body').innerText()).includes('synthetic-only'));
 await $('#copyDevice').click();
 const copied=await page.evaluate(()=>navigator.clipboard.readText());
 assert.match(copied,/synthetic-only/); assert.match(copied,/Patio/); assert.match(copied,/!secret sesame_secret/);
 await $('#showDevice').click();
 assert.equal(await $('#device').textContent(),copied);
 await load(share(2)); await $('#locks .name').nth(1).waitFor();
 assert.equal(await $('#device').textContent(),'');
 assert.ok(await $('#copySecrets').isVisible());
 await $('.remove').last().click();
 assert.equal(await $('#copySecrets').isVisible(),false);
 await $('#clear').click();
 assert.equal(await $('#device').textContent(),'');
 assert.deepEqual(errors,[]);
 console.log('Passed: migration link, package import, edit, masked YAML, copy, add and remove');
 await page.reload();
 await $('#yaml').fill('wifi: [synthetic-only');
 await $('#import').click();
 assert.ok(await $('#importError').innerText());
 assert.doesNotMatch(await $('#importError').innerText(),/synthetic-only/);
 await $('#clear').click();
 assert.equal(await $('#yaml').inputValue(),'');
 await $('#migrate summary').click();
 await $('#yaml').fill(base);
 await $('#import').click();
 await $('#empty').waitFor();
 await load(share(1)); await $('#showDevice').click();
 assert.match(await $('#device').innerText(),/synthetic-only/);
 await $('#clear').click();
 await $('#migrate summary').click();
 await $('#yaml').fill(base+`external_components:
  - source: {type: git, url: https://github.com/homy-newfs8/esphome-sesame3.git}
    components: [sesame, sesame_ble]
sesame:
  - id: porch
    model: sesame_5_us
    uuid: 00112233-4455-6677-8899-aabbccddeeff
    secret: !secret porch_key
    lock: {id: porch_lock, name: Porch}
    battery_pct: {name: Porch battery}
`);
 await $('#import').click();
 await $('#warnings').waitFor();
 assert.match(await $('#loaded h2').innerText(),/migration/i);
 assert.ok(await $('#warnings').innerText());
 assert.equal(await $('#device').textContent(),'');
 await $('#showDevice').click();
 assert.match(await $('#device').innerText(),/!secret porch_key/);
 assert.doesNotMatch(await $('#device').innerText(),/uuid:|esphome-sesame3/);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),360);
 await $('#clear').click();
 assert.deepEqual(errors,[]);
 console.log('Passed: initial deep link, invalid YAML, plain ESP32 and legacy migration');
 await $('#migrate summary').click();
 await $('#yaml').fill(base+single);
 await page.evaluate(() => {
   document.querySelector('#import').click();
   const yaml=document.querySelector('#yaml');
   yaml.value='new draft';
   yaml.dispatchEvent(new Event('input'));
 });
 assert.equal(await $('#yaml').inputValue(),'new draft','an older import cannot replace a newer draft');
 await $('#clear').click();
 assert.deepEqual(errors,[]);
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
