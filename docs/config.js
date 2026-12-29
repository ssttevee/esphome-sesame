'use strict';
const models = {sesame_5:'Sesame 5', sesame_5_pro:'Sesame 5 Pro', sesame_5_us:'Sesame 5 US',
  sesame_6:'Sesame 6', sesame_6_pro:'Sesame 6 Pro'};
const quote = JSON.stringify;
function generate(locks, version = '', multiple = false, imported = null) {
  if (!locks.length) throw Error('Add a lock first.');
  if (version && version !== 'main' && !/^v?\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$/.test(version))
    throw Error('Use a release tag such as v1.2.3, or leave it blank for main.');
  const multi = multiple || locks.length > 1;
  const ids = new Set(), names = new Set(), addresses = new Set();
  const isRef = value => /^!secret [a-zA-Z0-9_][a-zA-Z0-9_.-]*$/.test(value);
  const refs = new Set(imported?.refs);
  for (const {mac,secret} of locks) {
    if (isRef(mac)) refs.add(mac);
    if (isRef(secret)) refs.add(secret);
  }
  const ref = version || 'main';
  // Early 2026 builders resolve Git refs before substitutions.
  let device = `substitutions:\n  sesame_version: ${multi ? '&sesame_version ' : ''}${quote(ref)}\n`;
  if (multi) device += `
packages:
  sesame:
    url: https://github.com/ssttevee/esphome-sesame.git
    ref: *sesame_version
    files:
      - packages/base.yaml
`;
  let secrets = '';
  function credential(key, value) {
    if (isRef(value)) return value;
    if (refs.has(`!secret ${key}`)) throw Error('New secret conflicts with an existing key. Use multiple-lock format and a distinct name.');
    secrets += `${key}: ${quote(value)}\n`;
    return `!secret ${key}`;
  }
  for (const entry of locks) {
    const {model,secret} = entry, mac = isRef(entry.mac) ? entry.mac : entry.mac.toUpperCase(), name = entry.name.trim();
    if ((!isRef(mac) && !/^(?:[0-9A-F]{2}:){5}[0-9A-F]{2}$/.test(mac)) || (!isRef(secret) && !/^[a-f0-9]{32}$/i.test(secret)))
      throw Error('Check the Bluetooth address and the 32-digit hex key.');
    if (!Object.hasOwn(models, model)) throw Error('Choose the model printed on the lock.');
    if (!/^[\p{L}\p{M}\p{N} ._()’-]{1,48}$/u.test(name) || !/[\p{L}\p{N}]/u.test(name))
      throw Error('Use a lock name with letters, numbers, spaces or dashes (up to 48 characters).');
    // Derive identifiers from the name only; never embed the Bluetooth address in device YAML.
    const slug = name.normalize().toLowerCase().replace(/[^\x00-\x7f]/gu, c => '_u'+c.codePointAt(0).toString(16)+'_')
      .replace(/[^a-z0-9]+/g,'_').replace(/^_+|_+$/g,'');
    const id = entry.id ?? (/^[a-z]/.test(slug) ? slug : 'lock_' + slug);
    if (!/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(id)) throw Error('Invalid Sesame ID. Use letters, numbers and underscores.');
    if (addresses.has(mac)) throw Error('This lock is already listed. Scan a different lock.');
    if (ids.has(id) || names.has(slug)) throw Error('Use a distinct name and ID for each lock.');
    addresses.add(mac); ids.add(id); names.add(slug);
    const key = multi ? `sesame_${id}` : 'sesame';
    if (multi) device += `      - path: packages/lock.yaml\n        vars:\n          sesame_id: ${quoteId(id)}\n`;
    const indent = multi ? '          ' : '  ';
    for (const line of [`sesame_name: ${quote(name)}`,`sesame_model: ${model}`,`sesame_mac: ${credential(key+'_mac',mac)}`,`sesame_secret: ${credential(key+'_secret',secret)}`])
      device += indent + line + '\n';
    const tag = entry.tag?.trim();
    if (tag) {
      if (new TextEncoder().encode(tag).length > 29 || /[\x00-\x1f\x7f$]/.test(tag))
        throw Error('Use a command tag of at most 29 UTF-8 bytes, without $ or control characters.');
      device += `${indent}sesame_command_tag: ${quote(tag)}\n`;
    }
    if (entry.operation_details) device += `${indent}sesame_operation_details: true\n`;
  }
  if (!multi) device += `\npackages:\n  sesame: github://ssttevee/esphome-sesame/packages/sesame.yaml@${ref}\n`;
  return {secrets,device: imported ? imported.merge(device) : device};
}
function quoteId(id) {
  return /^(yes|no|true|false|on|off|null|y|n)$/i.test(id) ? quote(id) : id;
}
if (typeof module !== 'undefined') module.exports = {generate};
