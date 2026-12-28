const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const path = require('node:path');

const window = { crypto: webcrypto };
const script = path.resolve(__dirname, '../docs/parse.js');
if (fs.existsSync(script)) {
  vm.runInNewContext(fs.readFileSync(script, 'utf8'), { window, atob, btoa, URLSearchParams });
}
const secret = 'fbff'.repeat(8);
const uuid = '00112233-4455-6677-8899-aabbccddeeff';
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
