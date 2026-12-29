// Classic browser script. No requests, storage or logging.
(() => {
  'use strict';
  const models = new Map([
    [5, 'sesame_5'], [7, 'sesame_5_pro'], [16, 'sesame_5_us'],
    [20, 'sesame_6'], [21, 'sesame_6_pro'],
  ]);
  const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');

  // RFC 4493 doubling for the two CMAC subkeys, big-endian.
  function double(block) {
    const result = new Uint8Array(16);
    for (let i = 0; i < 16; i++) {
      result[i] = (block[i] << 1) | ((block[i + 1] || 0) >>> 7);
    }
    if (block[0] & 0x80) result[15] ^= 0x87;
    return result;
  }

  // address.py: AES-CMAC keyed by UUID, message always the five bytes 'candy'.
  async function address(uuid) {
    const subtle = window.crypto?.subtle;
    if (!subtle) throw new Error('Web Crypto requires HTTPS or localhost.');
    const key = await subtle.importKey('raw', uuid, 'AES-CBC', false, ['encrypt']);
    const zero = new Uint8Array(16);
    async function encryptBlock(block) {
      // Zero IV: first CBC block is AES(block); ignore the extra padding block.
      const data = await subtle.encrypt({ name: 'AES-CBC', iv: zero }, key, block);
      return new Uint8Array(data, 0, 16);
    }
    const last = double(double(await encryptBlock(zero)));
    [0x63, 0x61, 0x6e, 0x64, 0x79, 0x80].forEach((byte, i) => { last[i] ^= byte; });
    const mac = (await encryptBlock(last)).slice(0, 6).reverse();
    mac[0] |= 0xc0;
    return hex(mac).toUpperCase().match(/../g).join(':');
  }

  async function parse(text) {
    const invalid = new Error('Expected a supported Sesame lock Owner or Manager QR code.');
    if (typeof text !== 'string' || text.length > 4096) throw invalid;
    const match = /^ssm:\/\/ui\/?\?([^#\s]+)$/i.exec(text.trim());
    if (!match) throw invalid;
    const fields = new Map();
    for (const part of match[1].split('&')) {
      const separator = part.indexOf('=');
      if (separator < 1) throw invalid;
      const key = part.slice(0, separator);
      const value = part.slice(separator + 1);
      if (!['t', 'l', 'sk', 'n'].includes(key) || fields.has(key)) throw invalid;
      // iOS leaves literal '+' in standard Base64. Do not apply form decoding.
      try { fields.set(key, decodeURIComponent(value)); } catch { throw invalid; }
    }
    if (fields.get('t') !== 'sk' || !['0', '1'].includes(fields.get('l'))) throw invalid;
    const encoded = fields.get('sk') || '';
    if (!/^[A-Za-z0-9+/]{52}$/.test(encoded)) throw invalid;
    const data = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
    const model = models.get(data[0]);
    if (!model) throw invalid;
    const id = data.slice(23);
    const uuid = hex(id).replace(/^(\w{8})(\w{4})(\w{4})(\w{4})(\w{12})$/, '$1-$2-$3-$4-$5');
    return { mac: await address(id), secret: hex(data.slice(1, 17)), uuid, model, name: fields.get('n') || '' };
  }

  async function fromUUID(text) {
    if (typeof text !== 'string' || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(text.trim()))
      throw new Error('Enter a UUID in 8-4-4-4-12 format.');
    return address(Uint8Array.from(text.trim().replaceAll('-', '').match(/../g), pair => parseInt(pair, 16)));
  }
  window.SesameQR = { parse, address: fromUUID };
})();
