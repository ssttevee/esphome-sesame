const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');

const models = [[5, 'sesame_5'], [7, 'sesame_5_pro'], [16, 'sesame_5_us'],
  [20, 'sesame_6'], [21, 'sesame_6_pro']];
for (const [id, model] of models) {
  test(`Manager share with raw Base64: ${model}`, async () => {
    const device = uuid.replace('00', id.toString(16).padStart(2, '0'));
    const qr = `ssm://UI?t=sk&sk=${payload(id, device)}&l=1`;
    assert.deepEqual({ ...await window.SesameQR.parse(qr) }, {
      uuid: device, model, secret, mac: oracle(device), name: '',
    });
  });
}
const { execFileSync } = require('node:child_process');
const path = require('node:path');

const window = { crypto: webcrypto };
const script = path.resolve(__dirname, '../docs/parse.js');
vm.runInNewContext(fs.readFileSync(script, 'utf8'), { window, atob });

test('reject ambiguous levels, malformed, guest, legacy and non-lock shares without echoing input', async () => {
  const share = `ssm://UI?t=sk&sk=${payload(7)}`;
  for (const input of [null, '', share, `${share}&l=2`, `${share}&l=0&l=2`, `${share}&l=0&sk=bad`,
    `${share}&l=-1`, `${share}&l=1&n=%ZZ`, `${share}&l=1#fragment`, `${share}&l=0&invite=x`,
    `${share.slice(0, -1)}&l=0`, `${share}=&l=0`, `${share}&l=1=2`,
    `${share.replace('t=sk', 't=friend')}&l=0`, `${share.replace('ssm:', 'https:')}&l=1`,
    ...[0, 4, 6, 9, 13, 17, 255].map(id => `ssm://UI?t=sk&l=0&sk=${payload(id)}`),
    `ssm://UI?t=sk&l=0&sk=${payload(7)}${'A'.repeat(80)}`]) {
    await assert.rejects(window.SesameQR.parse(input), {
      message: 'Expected a supported Sesame lock Owner or Manager QR code.',
    });
  }
});

test('keep literal equals in a nickname', async () => {
  const result = await window.SesameQR.parse(`ssm://UI?t=sk&sk=${payload(5)}&l=1&n=A=B`);
  assert.equal(result.name, 'A=B');
});
const secret = 'fbff'.repeat(8);
const uuid = '00112233-4455-6677-8899-aabbccddeeff';
test('manual UUIDs use the same address as address.py without a lock key', async () => {
  assert.equal(typeof window.SesameQR.address, 'function');
  assert.equal(await window.SesameQR.address(uuid.toUpperCase()), oracle(uuid));
  for (const invalid of [null, uuid + '0', uuid.replace('0','Z'), 'not-a-uuid'])
    await assert.rejects(window.SesameQR.address(invalid), {message:'Enter a UUID in 8-4-4-4-12 format.'});
});
function payload(id, device = uuid) {
  return Buffer.concat([Buffer.of(id), Buffer.from(secret, 'hex'), Buffer.alloc(6),
    Buffer.from(device.replaceAll('-', ''), 'hex')]).toString('base64');
}
function oracle(device) {
  return execFileSync(process.env.PYTHON || 'python3', [path.resolve(__dirname, '../address.py'), device],
    { encoding: 'utf8' }).trim();
}

test('Owner share yields the lock credentials and advertised address', async () => {
  assert.equal(typeof window.SesameQR?.parse, 'function');
  const qr = `ssm://UI?t=sk&sk=${encodeURIComponent(payload(7))}&l=0&n=%E7%8E%84%E9%96%A2`;
  assert.deepEqual({ ...await window.SesameQR.parse(qr) }, {
    uuid, secret, mac: oracle(uuid), name: '玄関', model: 'sesame_5_pro',
  });
});
