// node --test tests/setup.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {generate} = require('../docs/config.js');
const a = {name:'Front Door', model:'sesame_5_us', mac:'CA:FE:BA:BE:01:02', secret:'01'.repeat(16)};
const b = {...a, name:'Front Bottom', mac:'CA:FE:BA:BE:01:03', secret:'02'.repeat(16), model:'sesame_5_pro'};
test('one lock, separate secrets and one version pin', () => {
  const {device,secrets} = generate([a], 'v1.2.3');
  assert.match(device,/sesame.yaml@v1\.2\.3/);
  assert.ok(secrets.includes(a.secret) && secrets.includes(a.mac));
  assert.ok(!device.includes(a.secret) && !device.includes(a.mac));
  assert.ok(device.includes('sesame_version: "v1.2.3"'));
});
test('multi format with one or more locks and stable identifiers', () => {
  const first = generate([a], '', true);
  const both = generate([a,b]);
  assert.match(both.device,/sesame_version: &sesame_version "main"/);
  assert.match(both.device,/ref: \*sesame_version/);
  assert.ok(both.secrets.startsWith(first.secrets));
  assert.equal(both.device.match(/base.yaml/g).length,1);
  assert.equal(both.device.match(/path: packages\/lock.yaml/g).length,2);
  assert.ok(both.device.includes('sesame_id: front_bottom'));
  assert.ok(both.device.includes('!secret sesame_front_bottom_secret'));
  assert.ok(both.secrets.includes(`sesame_front_bottom_secret: "${b.secret}"`));
  assert.ok(!both.device.includes(a.secret) && !both.device.includes(b.secret));
});
test('optional features and command labels follow each lock', () => {
  const item = {...a,diagnostics:true,mechanical_details:true,operation_details:true,tag:'Home Assistant'};
  const single = generate([item]).device;
  assert.match(single,/sesame_command_tag: "Home Assistant"/);
  assert.doesNotMatch(generate([a]).device,/sesame_(diagnostics|mechanical_details|operation_details|command_tag):/);
  assert.throws(()=>generate([{...a,tag:'界'.repeat(10)}]));
  assert.throws(()=>generate([{...a,tag:'${unsafe}'}]));
  const multi = generate([item,b]).device;
  for (const yaml of [single,multi]) {
    assert.doesNotMatch(yaml,/history.yaml/);
    assert.doesNotMatch(yaml,/sesame_(diagnostics|mechanical_details):/);
    assert.equal(yaml.split('sesame_operation_details: true').length,2);
  }
  assert.equal(multi.match(/sesame_id: front_door/g).length,1);
});
test('retain imported ids and references, emit only new secret values', () => {
  const old = {...a,id:'Top',mac:'!secret Old_mac',secret:'!secret Old_key'};
  const {device,secrets} = generate([old,b]);
  assert.match(device,/sesame_id: Top\n/);
  assert.match(device,/sesame_mac: !secret Old_mac/);
  assert.match(device,/sesame_secret: !secret Old_key/);
  assert.equal(secrets,generate([b],'',true).secrets);
  assert.equal(generate([old]).secrets,'');
  assert.throws(()=>generate([{...old,id:'bad\nkey:'},b]));
  assert.throws(()=>generate([{...old,secret:'!secret key\nfoo: 1'}]));
  assert.throws(()=>generate([{...old,secret:'!secret sesame_front_bottom_secret'},b]));
});
test('reject ambiguous assignments and unsafe substitutions', () => {
  for (const bad of [a,{...b,name:'Front-Door'},{...b,model:'unknown'},{...b,name:'${unsafe}'},{...b,secret:'bad'}])
    assert.throws(()=>generate([a,bad]));
  for (const ref of ['', 'main']) assert.match(generate([a],ref).device,/sesame_version: "main"/);
  assert.throws(()=>generate([a],'other-branch'));
  assert.throws(()=>generate([a],'v1\nlogger:'));
  const pair = generate([{...a,name:'玄関上'},{...b,name:'玄関下'}]);
  assert.ok(!pair.device.toLowerCase().includes(a.mac.replaceAll(':','').toLowerCase()));
  assert.throws(()=>generate([{...a,name:'玄関'},{...b,name:'玄関'}]));
});
