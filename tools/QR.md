# Local lock share reader

Load `docs/parse.js` as a classic script, then `await window.SesameQR.parse(text)` in a secure context (HTTPS or localhost). Keep the text and result private. Treat the optional `name` as untrusted text, never HTML. A successful parse checks structure, not ownership, key validity or authenticity. The QR level is just metadata; do not change it or use it for authorization.

The Candy House app's `ssm://UI` share has `t=sk`, `sk` (standard Base64, literal or percent-encoded), `l` (0 Owner or 1 Manager), and optional `n` (nickname). Only accept the 39-byte OS3 layout: product byte, 16-byte secret, four-byte public field, two-byte index, 16-byte device UUID. Accept only 5, 5 Pro, 5 US, 6 and 6 Pro. Do not infer the level from bare Base64 or guess offsets for other products. Guest, legacy, friend, cloud invite and Matter codes are unsupported.

Format references (no sample credentials):

- [iOS share encoder](https://github.com/CANDY-HOUSE/SesameSDK_iOS_with_DemoApp/blob/9ea5293051e15deecc542e8bcfbe8074ae6feaae/SesameUI/Shared/Extensions/URL%2BSesame2.swift) and [levels](https://github.com/CANDY-HOUSE/SesameSDK_iOS_with_DemoApp/blob/9ea5293051e15deecc542e8bcfbe8074ae6feaae/SesameUI/Shared/Util/KeyLevel.swift).
- [Android model dispatch and field offsets](https://github.com/CANDY-HOUSE/SesameSDK_Android_with_DemoApp/blob/ae114249580cab5217e2ec6b77b33d8ff5567bd7/app/src/main/java/co/candyhouse/app/tabs/menu/ScanQRcodeFG.kt). The [older reference reader](https://github.com/mochipon/sesame-qr-reader/blob/HEAD/pages/index.vue) uses a different 99-byte layout with a 64-byte public field; that is not the OS3 lock format.

Run `PYTHON=/path/to/python node --test tests/qr-parse.test.cjs` with Node 20+ and Python cryptography. Synthetic shares exercise the classic script in Node's VM with real Web Crypto. The tests invoke `address.py` for independent BLE address comparison. No lock secret enters the MAC calculation.
