'use strict';
const models = {sesame_5:'Sesame 5', sesame_5_pro:'Sesame 5 Pro', sesame_5_us:'Sesame 5 US',
  sesame_6:'Sesame 6', sesame_6_pro:'Sesame 6 Pro'};
const quote = JSON.stringify;
function generate(locks, version = '', multiple = false) {
  if (!locks.length) throw Error('Add a lock first.');
  if (version && !/^v?\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$/.test(version))
    throw Error('Use a release tag such as v1.2.3, or leave it blank for a placeholder.');
  const multi = multiple || locks.length > 1;
  const ids = new Set(), addresses = new Set();
  let device = `substitutions:\n  sesame_version: ${version ? quote(version) : 'RELEASE_TAG'}\n`;
  if (multi) device += `
packages:
  sesame:
    url: https://github.com/ssttevee/esphome-sesame.git
    ref: \${sesame_version}
    files:
      - packages/base.yaml
`;
  let secrets = '';
  for (const entry of locks) {
    const {model,secret} = entry, mac = entry.mac.toUpperCase(), name = entry.name.trim();
    if (!/^(?:[0-9A-F]{2}:){5}[0-9A-F]{2}$/.test(mac) || !/^[a-f0-9]{32}$/i.test(secret))
      throw Error('Check the Bluetooth address and the 32-digit hex key.');
    if (!Object.hasOwn(models, model)) throw Error('Choose the model printed on the lock.');
    if (!/^[\p{L}\p{M}\p{N} ._()’-]{1,48}$/u.test(name) || !/[\p{L}\p{N}]/u.test(name))
      throw Error('Use a lock name with letters, numbers, spaces or dashes (up to 48 characters).');
    // Derive identifiers from the name only; never embed the Bluetooth address in device YAML.
    const slug = name.normalize().toLowerCase().replace(/[^\x00-\x7f]/gu, c => '_u'+c.codePointAt(0).toString(16)+'_')
      .replace(/[^a-z0-9]+/g,'_').replace(/^_+|_+$/g,'');
    const id = /^[a-z]/.test(slug) ? slug : 'lock_' + slug;
    if (addresses.has(mac)) throw Error('This lock is already listed. Scan a different lock.');
    if (ids.has(id)) throw Error('Use a distinct name for each lock.');
    addresses.add(mac); ids.add(id);
    const key = multi ? `sesame_${id}` : 'sesame';
    secrets += `${key}_mac: ${quote(mac)}\n${key}_secret: ${quote(secret)}\n`;
    if (multi) device += `      - path: packages/lock.yaml\n        vars:\n          sesame_id: ${quoteId(id)}\n`;
    const indent = multi ? '          ' : '  ';
    for (const line of [`sesame_name: ${quote(name)}`,`sesame_model: ${model}`,`sesame_mac: !secret ${key}_mac`,`sesame_secret: !secret ${key}_secret`])
      device += indent + line + '\n';
    const tag = entry.tag?.trim();
    if (tag) {
      if (new TextEncoder().encode(tag).length > 29 || /[\x00-\x1f\x7f$]/.test(tag))
        throw Error('Use a command tag of at most 29 UTF-8 bytes, without $ or control characters.');
      device += `${indent}sesame_history_tag: ${quote(tag)}\n`;
    }
    if (multi && entry.history) device += `      - path: packages/history.yaml\n        vars:\n          sesame_id: ${quoteId(id)}\n          sesame_name: ${quote(name)}\n`;
  }
  if (!multi) device += '\npackages:\n  sesame: github://ssttevee/esphome-sesame/packages/sesame.yaml@${sesame_version}\n';
  if (!multi && locks[0].history) device += '  history: github://ssttevee/esphome-sesame/packages/history.yaml@${sesame_version}\n';
  return {secrets,device};
}
function quoteId(id) {
  return /^(yes|no|true|false|on|off|null|y|n)$/.test(id) ? quote(id) : id;
}
if (typeof module !== 'undefined') module.exports = {generate};
