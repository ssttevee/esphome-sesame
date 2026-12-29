// Edit a private YAML document, never expand aliases or evaluate ESPHome tags.
(() => {
  'use strict';
  const Y = SesameYAML;
  const fields = ['sesame_name','sesame_model','sesame_mac','sesame_secret',
    'sesame_command_tag','sesame_operation_details'];
  class Invalid extends Error {}
  function check(ok, message = 'Unsupported Sesame configuration. Use the documented package format.') {
    if (!ok) throw new Invalid(message);
  }
  function parse(text) {
    // Preserve numeric-looking keys, leading zeroes and ESPHome's custom tags.
    const doc = Y.parseDocument(text,{schema:'failsafe',logLevel:'silent'});
    check(!doc.errors.length && Y.isMap(doc.contents),'Check the device YAML for syntax errors or duplicate keys.');
    return doc;
  }
  function credential(map,key) {
    const node = map.get(key,true);
    check(Y.isScalar(node) && (node.tag === '!secret' || (!node.tag && !node.value.startsWith('!'))));
    return node.tag ? `!secret ${node.value}` : node.value;
  }
  function plainMap(map, allowed) {
    check(Y.isMap(map) && !map.tag && map.items.every(({key}) =>
      Y.isScalar(key) && !key.tag && key.value !== '<<' && (!allowed || allowed.includes(key.value))));
  }
  function literal(map,key) {
    const node = map.get(key,true);
    check(!node || (Y.isScalar(node) && !node.tag));
    return node?.value;
  }
  function readLock(vars) {
    const details = literal(vars,'sesame_operation_details') ?? 'false';
    check(/^(true|false|yes|no|on|off)$/i.test(details));
    return {id:literal(vars,'sesame_id'), name:literal(vars,'sesame_name') ?? 'Sesame Lock',
      model:literal(vars,'sesame_model') ?? 'sesame_5_us', tag:literal(vars,'sesame_command_tag') ?? '',
      operation_details:/^(true|yes|on)$/i.test(details),
      mac:credential(vars,'sesame_mac'),secret:credential(vars,'sesame_secret')};
  }
  function readPackage(doc, pkg, vars) {
    const version = vars.get('sesame_version',true);
    check(Y.isScalar(version) && !version.tag && version.value);
    if (Y.isScalar(pkg)) {
      const url = 'github://ssttevee/esphome-sesame/packages/sesame.yaml@';
      check(!pkg.tag && [url+version.value,url+'${sesame_version}'].includes(pkg.value));
      const lock = readLock(vars);
      for (const key of fields) vars.delete(key);
      return [lock];
    }
    plainMap(pkg,['url','ref','files']);
    check(/^https:\/\/github\.com\/ssttevee\/esphome-sesame(?:\.git)?$/.test(literal(pkg,'url')));
    const ref = pkg.get('ref',true);
    check(Y.isAlias(ref) ? ref.resolve(doc) === version : !ref.tag && [version.value,'${sesame_version}'].includes(ref.value));
    const files = pkg.get('files');
    check(Y.isSeq(files) && !files.tag && files.items.length > 1 && literal(files,0) === 'packages/base.yaml');
    return files.items.slice(1).map(file => {
      plainMap(file,['path','vars']);
      check(literal(file,'path') === 'packages/lock.yaml');
      const local = file.get('vars');
      plainMap(local,['sesame_id',...fields]);
      check(local.has('sesame_id') && local.has('sesame_name') && local.has('sesame_model'));
      return readLock(local);
    });
  }
  function externalComponents(doc,legacy) {
    const sources = doc.get('external_components',true);
    if (!sources) return;
    check(Y.isSeq(sources) && !sources.tag,'Review external_components before importing.');
    sources.items = sources.items.filter(item => {
      const source = Y.isMap(item) ? item.get('source') : item.value;
      const url = Y.isMap(source) ? source.get('url') : source;
      const old = /^(?:github:\/\/|https:\/\/github\.com\/)homy-newfs8\/esphome-sesame3(?:\.git)?(?:@[^\s]+|\/)?$/.test(url);
      const list = Y.isMap(item) && item.get('components');
      const sesame = node => ['sesame','sesame_ble'].includes(node.value);
      if (legacy && old) {
        check(!list || (Y.isSeq(list) && list.items.every(sesame)), 'Separate other components from the legacy Sesame source first.');
        return false;
      }
      check(!old && !/ssttevee\/esphome-sesame/.test(url) && !(Y.isSeq(list) && list.items.some(sesame)),
        'Conflicting external Sesame component. Remove it before importing.');
      return true;
    });
    if (!sources.items.length) doc.delete('external_components');
  }
  function legacyBuild(doc) {
    const board = doc.get('esp32');
    plainMap(board);
    if (!board.has('framework')) board.set('framework',doc.createNode({}));
    const framework = board.get('framework');
    plainMap(framework);
    framework.set('type','esp-idf');
    const sdk = framework.get('sdkconfig_options',true);
    if (sdk) {
      plainMap(sdk);
      sdk.items = sdk.items.filter(({key}) => !/^CONFIG_BT_(NIMBLE_|BLUEDROID_ENABLED$|ENABLED$)/.test(key.value));
      if (!sdk.items.length) framework.delete('sdkconfig_options');
    }
    const options = doc.getIn(['esphome','platformio_options'],true);
    if (!options) return;
    plainMap(options);
    const flags = options.get('build_flags',true);
    if (!flags) return;
    const cmac = /^-D(?:CONFIG_MBEDTLS_CMAC_C|USE_FRAMEWORK_MBEDTLS_CMAC)(?:=1)?$/;
    const items = Y.isSeq(flags) ? flags.items : [flags];
    for (const flag of items) {
      check(Y.isScalar(flag) && !flag.tag,'Review legacy build flags before migrating.');
      flag.value = flag.value.split(/(\s+)/).filter(word => !cmac.test(word)).join('').trim();
    }
    if (Y.isSeq(flags)) flags.items = items.filter(flag => flag.value);
    if (!items.some(flag => flag.value)) options.delete('build_flags');
    if (!options.items.length) doc.get('esphome').delete('platformio_options');
  }
  async function migrate(doc) {
    const list = doc.get('sesame');
    check(Y.isSeq(list) && !list.tag && list.items.length,'Expected a list of legacy Sesame locks.');
    const locks = [];
    Y.visit(list,{Pair(_,pair) {
      check(!/^on_/.test(pair.key.value),'Move custom lock or sensor automations out of the legacy section first.');
    }});
    for (const item of list.items) {
      plainMap(item);
      const uuid = item.get('uuid',true);
      check(Y.isScalar(uuid) && !uuid.tag,'Each legacy lock needs a literal UUID to derive its Bluetooth address.');
      let mac;
      try { mac = await window.SesameQR.address(uuid.value); }
      catch { throw new Invalid('Check each legacy UUID and use HTTPS or localhost.'); }
      const lock = item.get('lock');
      plainMap(lock);
      const id = literal(item,'id');
      locks.push({id,name:literal(lock,'name') || id,model:literal(item,'model'),
        mac,secret:credential(item,'secret'),tag:'',operation_details:false});
    }
    doc.delete('sesame');
    legacyBuild(doc);
    // Let Builder choose the toolchain unless unrelated PlatformIO settings remain.
    if (doc.getIn(['esp32','toolchain']) === 'platformio' && !doc.hasIn(['esphome','platformio_options']))
      doc.deleteIn(['esp32','toolchain']);
    return locks;
  }
  function merge(base,device) {
    try {
      const doc = base.clone();
      for (const pair of parse(device).contents.items) {
        const section = doc.get(pair.key.value);
        if (section) {
          section.flow = false;
          section.items.push(...pair.value.items);
        }
        else doc.contents.add(pair);
      }
      // An alias must follow its anchor, even if packages came first in the input.
      const items = doc.contents.items;
      const p = items.findIndex(pair => pair.key.value === 'packages');
      const s = items.findIndex(pair => pair.key.value === 'substitutions');
      if (s > p) items.splice(p,0,...items.splice(s,1));
      return doc.toString({lineWidth:0});
    } catch (error) {
      if (error instanceof Invalid) throw error;
      throw Error('Cannot merge these YAML sections. Check for conflicting keys or anchors.');
    }
  }
  async function load(text) {
    try {
      const doc = parse(text);
      plainMap(doc.contents);
      // Reserve every original key, including keys of locks removed later.
      const refs = new Set();
      Y.visit(doc,{Scalar(_,node) {
        if (node.tag === '!secret') refs.add(`!secret ${node.value}`);
      }});
      const vars = doc.get('substitutions',true), packages = doc.get('packages',true);
      if (vars) plainMap(vars);
      if (packages) plainMap(packages);
      const pkg = packages?.get('sesame',true);
      const legacy = doc.has('sesame');
      check(!(legacy && pkg) && !doc.has('sesame_ble'),'Remove mixed or custom Sesame declarations before importing.');
      check(pkg || Y.isMap(doc.get('esp32')),'Paste an ESP32 device or a Sesame package configuration.');
      externalComponents(doc,legacy);
      const version = pkg ? vars?.get('sesame_version') : 'main';
      const locks = legacy ? await migrate(doc) : pkg ? readPackage(doc,pkg,vars) : [];
      const multiple = Y.isMap(pkg) || locks.length > 1;
      if (pkg) {
        vars.delete('sesame_version');
        packages.delete('sesame');
      }
      if (packages) Y.visit(packages,{Scalar(_,node) {
        check(!/\b(?:ssttevee\/esphome-sesame|homy-newfs8\/esphome-sesame3)\b/.test(node.value),
          'Remove additional Sesame packages or use the documented packages.sesame key.');
      }});
      check(!['sesame_version','sesame_id',...fields].some(key => vars?.has(key)),
        'Conflicting Sesame substitutions. Keep only one package format.');
      Y.visit(doc,{Node(_,node) {
        check(node.anchor !== 'sesame_version' && !(Y.isAlias(node) && node.source === 'sesame_version'),
          'The Sesame version anchor is also used outside the package.');
      }});
      const warnings = legacy ? ['Migration switches to ESP-IDF and replaces legacy lock and sensor settings. Review custom options, entity IDs and automations before installing.'] : [];
      const result = {locks,version,multiple,legacy,warnings,refs,merge:device => merge(doc,device)};
      if (locks.length) generate(locks,version,multiple,result);
      return result;
    } catch (error) {
      if (error instanceof Invalid) throw error;
      throw Error('Cannot import this YAML. Paste one ESPHome device configuration.');
    }
  }
  window.SesameEditor = {load};
})();
