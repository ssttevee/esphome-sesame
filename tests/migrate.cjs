const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const context = vm.createContext({crypto:require('node:crypto').webcrypto, TextEncoder, atob});
context.window = context;
for (const file of ['vendor/yaml','parse','config','migrate']) {
  vm.runInContext(fs.readFileSync(`${__dirname}/../docs/${file}.js`,'utf8'),context,{filename:file});
}
const {generate, SesameEditor:{load}} = context;
const example = section => fs.readFileSync(`${__dirname}/../README.md`,'utf8').split(`### ${section}`)[1]
  .split('```yaml\n')[2].split('```')[0];
const lock = {name:'Garage',model:'sesame_5',mac:'CA:FE:BA:BE:01:02',secret:'01'.repeat(16)};

test('edit the README Wi-Fi device, add and remove a lock without mutating the original', async () => {
  const yaml = example('Complete Wi-Fi');
  const state = await load(yaml);
  assert.equal(state.multiple,false);
  assert.equal(state.locks[0].name,'Sesame Lock');
  const first = {...state.locks[0],name:'Top',tag:'Test',operation_details:true};
  const {device,secrets} = generate([first,lock],'v1.2.3',true,state);
  assert.match(device,/key: !secret sesame_api_key/);
  assert.match(device,/board: esp32dev/);
  assert.equal(secrets,generate([lock],'',true).secrets);
  const next = await load(device);
  assert.equal(next.version,'v1.2.3');
  assert.equal(next.locks[0].mac,'!secret sesame_mac');
  assert.equal(next.locks[0].secret,'!secret sesame_secret');
  assert.equal(next.locks[0].operation_details,true);
  assert.equal(next.locks[0].tag,'Test');
  assert.equal(next.locks[1].mac,'!secret sesame_garage_mac');
  const single = generate(state.locks,state.version,false,state);
  assert.equal(single.secrets,'');
  assert.doesNotMatch(single.device,/Garage|sesame_command_tag/);
  assert.equal((await load(single.device)).locks.length,1);
});

test('edit both multi ref formats with mixed credentials and stable ids', async () => {
  const yaml = example('Multiple locks').replace('!secret top_secret',lock.secret);
  for (const text of [yaml,yaml.replace('*sesame_version','${sesame_version}')]) {
    const state = await load(text);
    const edited = {...state.locks[0],name:'Upper'};
    const {device,secrets} = generate([edited],'',true,state);
    assert.equal(secrets,`sesame_top_secret: "${lock.secret}"\n`);
    assert.doesNotMatch(device,/bottom|01010101/);
    const next = await load(device);
    assert.equal(next.locks[0].id,'top');
    assert.equal(next.locks[0].mac,'!secret top_mac');
    assert.equal(next.locks[0].name,'Upper');
  }
});

const basic = `# keep me
esphome: {name: bridge}
esp32: {board: esp32dev}
packages:
  local: !include other.yaml
wifi:
  password: !secret wifi_password
logger:
`;
test('add a first lock without losing unrelated packages, comments or substitutions', async () => {
  const state = await load(basic+'substitutions: {sesame_custom: 00123}\n');
  assert.equal(state.locks.length,0);
  const {device} = generate([lock],'',true,state);
  assert.match(device,/local: !include other.yaml/);
  assert.match(device,/# keep me/);
  assert.match(device,/sesame_custom: 00123/);
  assert.equal((await load(device)).locks.length,1);
  const collision = await load(basic.replace('wifi_password','sesame_secret'));
  assert.throws(()=>generate([lock],'',false,collision));
});

const uuid = '00112233-4455-6677-8899-aabbccddeeff';
const legacy = `esphome:
  name: bridge
  platformio_options:
    build_flags: [-DCONFIG_MBEDTLS_CMAC_C, -DUSE_FRAMEWORK_MBEDTLS_CMAC, -DKEEP]
    monitor_speed: 115200
esp32:
  board: esp32dev
  framework:
    type: arduino
    sdkconfig_options:
      CONFIG_BT_NIMBLE_ENABLED: y
      CONFIG_BT_BLUEDROID_ENABLED: n
      CONFIG_OTHER: y
wifi: {password: !secret wifi_password}
external_components:
  - source:
      type: git
      url: https://github.com/homy-newfs8/esphome-sesame3.git
    components: [sesame, sesame_ble]
  - source: github://example/other
    components: [other]
sesame:
  - id: upper
    model: sesame_5_us
    uuid: ${uuid}
    secret: !secret UpperKey
    lock: {id: upper_lock, name: Upper}
    battery_pct: {name: Upper battery}
    battery_voltage: {name: Voltage}
    battery_critical: {name: Low}
    connection_sensor: {name: Status}
  - id: lower
    model: sesame_5_pro
    uuid: 10112233-4455-6677-8899-aabbccddeeff
    secret: ${lock.secret}
    lock: {id: lower_lock, name: Lower}
`;
test('legacy migration derives each MAC, scopes cleanup and reloads as current packages', async () => {
  const state = await load(legacy);
  assert.ok(state.legacy && state.multiple && state.warnings.length);
  assert.equal(state.locks[0].mac,await context.SesameQR.address(uuid));
  assert.notEqual(state.locks[1].mac,state.locks[0].mac);
  const {device,secrets} = generate(state.locks,state.version,state.multiple,state);
  assert.doesNotMatch(device,/NIMBLE|BLUEDROID|CMAC|sesame3|uuid:|battery_pct:|01010101/);
  for (const preserved of ['esp-idf','-DKEEP','115200','CONFIG_OTHER','example/other','!secret UpperKey','wifi_password'])
    assert.ok(device.includes(preserved),preserved);
  assert.ok(secrets.includes(state.locks[0].mac) && secrets.includes(state.locks[1].mac) && secrets.includes(lock.secret));
  const next = await load(device);
  assert.equal(next.legacy,false);
  assert.equal(next.locks[1].model,'sesame_5_pro');
  assert.equal(generate(next.locks,next.version,true,next).secrets,'');
});

test('drop the old PlatformIO selection only when no custom options remain', async () => {
  const source = legacy.replace('  board:', '  toolchain: platformio\n  board:')
    .replace('      CONFIG_OTHER: y', '      CONFIG_BT_ENABLED: y');
  for (const custom of [false,true]) {
    const state = await load(custom ? source : source.replace(', -DKEEP','').replace('    monitor_speed: 115200',''));
    const {device} = generate(state.locks,state.version,state.multiple,state);
    assert.equal(device.includes('toolchain: platformio'),custom);
    assert.doesNotMatch(device,/CONFIG_BT_ENABLED|sdkconfig_options/);
  }
});

test('replacing an imported lock cannot overwrite a referenced secret', async () => {
  const state = await load(generate([lock]).device);
  assert.throws(()=>generate([{...lock,name:'Other'}],'',false,state),/conflict/);
});

test('single legacy lock without a framework; delete empty build overrides only', async () => {
  const yaml = `esphome:
  name: node
  platformio_options:
    build_flags: -DCONFIG_MBEDTLS_CMAC_C -DUSE_FRAMEWORK_MBEDTLS_CMAC
esp32:
  board: esp32dev
sesame:
  - id: door
    lock: {name: Door}
    uuid: ${uuid}
    model: sesame_5
    secret: !secret old_secret
`;
  const state = await load(yaml);
  const {device} = generate(state.locks,state.version,false,state);
  assert.doesNotMatch(device,/platformio_options/);
  assert.match(device,/type: esp-idf/);
  assert.equal((await load(device)).locks[0].secret,'!secret old_secret');
});

test('reject unsafe package merges and never echo input in errors', async () => {
  const pair = example('Multiple locks');
  for (const text of ['wifi: [','api:',basic+'packages: {}',basic+'substitutions: {sesame_mac: x}',
    basic.replace('local:', 'sesame:'),pair.replace('ssttevee','other'),pair.replace('top_mac','bad ref'),
    basic.replace('!include other.yaml','github://ssttevee/esphome-sesame/packages/sesame.yaml@main'),
    pair.replace('url: https','url: !secret https'),pair.replace('path: packages','path: !include packages'),
    legacy.replace('name: Upper}', 'name: !secret UpperName}'),legacy.replace('sesame_ble]', 'sesame_ble, unrelated]'),
    legacy.replace('id: upper_lock','on_unlock: [{logger.log: test}], id: upper_lock'),
    pair.replace('packages/base.yaml','other.yaml'),pair.replace('vars:', 'extra: true\n        vars:'),
    pair.replace('sesame_id: top','extra: value\n          sesame_id: top'),pair.replace('*sesame_version','v1.2.3')]) {
    await assert.rejects(load(text+'\nprivate: DO_NOT_LEAK'), err=>!err.message.includes('DO_NOT_LEAK'));
  }
});
