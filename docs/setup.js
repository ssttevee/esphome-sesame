'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const video = document.querySelector('video');
  let locks = [], output, stream, generation = 0, visible = false, toast;
  let imported = null, showDevice = false;
  function resetScan() {
    generation++;
    stream?.getTracks().forEach(t => t.stop());
    stream = null;
    video.srcObject = null;
    $('scanner').hidden = true;
    $('actions').hidden = false;
    $('image').disabled = false;
    $('camera').disabled = false;
  }
  function update() {
    $('problem').textContent = $('secrets').textContent = $('device').textContent = '';
    $('versionHint').hidden = !!$('version').value.trim();
    output = null;
    if (!locks.length) return;
    try {
      output = generate(locks, $('version').value.trim(), $('multi').checked, imported);
    } catch (err) { $('problem').textContent = err.name === 'Error' ? err.message : 'Check the lock settings and try again.'; }
    $('blocks').hidden = !output;
    if (!output) return;
    $('secretBlock').hidden = !output.secrets;
    $('snippet').hidden = !!imported;
    $('full').hidden = $('showDevice').hidden = !imported;
    $('showDevice').textContent = showDevice ? 'Hide YAML' : 'Show YAML';
    $('device').hidden = !!imported && !showDevice;
    if (!$('device').hidden) $('device').textContent = output.device;
    $('secrets').textContent = visible ? output.secrets : output.secrets.replace(/: ".*"/g, ': "••••••••"');
    $('show').textContent = visible ? 'Hide keys' : 'Show keys';
  }
  function render() {
    visible = showDevice = false;
    $('intro').hidden = $('migrate').hidden = !!locks.length || !!imported;
    $('loaded').hidden = !imported;
    $('empty').hidden = !!locks.length;
    $('loaded').querySelector('h2').textContent = imported?.legacy ? 'Review migration' : 'Device imported';
    $('warnings').textContent = imported ? imported.warnings.join('\n') : '';
    $('output').hidden = !locks.length;
    updateClear();
    $('camera').querySelector('span').textContent = locks.length ? 'Scan another' : 'Scan QR code';
    $('multi').disabled = locks.length > 1;
    if (locks.length > 1) $('multi').checked = true;
    $('locks').replaceChildren();
    locks.forEach((lock,index) => {
      const row = $('row').content.cloneNode(true);
      row.querySelector('code').textContent = lock.mac;
      const name = row.querySelector('input'), model = row.querySelector('select');
      name.value = lock.name;
      for (const [id,label] of Object.entries(models)) model.add(new Option(label,id));
      model.value = lock.model || '';
      name.oninput = () => {lock.name = name.value; update()};
      model.onchange = () => {lock.model = model.value; update()};
      const tag = row.querySelector('.tag');
      tag.value = lock.tag || '';
      tag.oninput = () => {lock.tag = tag.value;update()};
      for (const input of row.querySelectorAll('[data-option]')) {
        const key = input.dataset.option;
        input.checked = !!lock[key];
        input.onchange = () => {lock[key] = input.checked; update()};
      }
      row.querySelector('button').onclick = () => {resetScan();locks.splice(index,1);$('notice').textContent='';render()};
      $('locks').append(row);
    });
    update();
  }
  function updateClear() {
    $('clear').hidden = !imported && !locks.length && !$('yaml').value && !$('address').value && !$('key').value;
  }
  function clearManual() {
    $('address').value = $('key').value = '';
    $('manual').open = false;
  }
  function clear() {
    clearManual();
    imported = null;
    $('yaml').value = $('importError').textContent = '';
    $('migrate').open = false;
    resetScan();locks = [];
    $('file').value = $('version').value = $('notice').textContent = $('clipboard').textContent = '';
    $('multi').checked = false;
    render();
  }
  function fail(message) {
    resetScan(); $('notice').textContent = message;
  }
  function openMigration() {
    if (location.hash === '#migrate' && !$('migrate').hidden) $('migrate').open = true;
  }
  $('yaml').oninput = $('address').oninput = $('key').oninput = () => {
    // A delayed UUID lookup, scan or import must not discard a newer draft.
    resetScan();
    $('importError').textContent = '';
    $('notice').textContent = '';
    updateClear();
  };
  $('import').onclick = async () => {
    resetScan(); const token = generation;
    let state;
    try { state = await window.SesameEditor.load($('yaml').value); }
    catch (err) {
      if (token === generation) $('importError').textContent = err.name === 'Error' ? err.message : 'Could not import this device YAML.';
      return;
    }
    if (token !== generation) return;
    clear();
    imported = state;
    locks = state.locks.map(lock => ({...lock}));
    $('version').value = state.version || '';
    $('multi').checked = state.multiple;
    render();
    $('loaded').scrollIntoView({block:'start'});
  };
  async function accept(text,token) {
    if (token !== generation) return;
    let value;
    try { value = await window.SesameQR.parse(text); }
    catch {
      if (token === generation) fail('Not a supported Sesame key. Use an Owner or Manager QR code from the Sesame app.');
      return;
    }
    if (token !== generation) return;
    addLock(value);
  }
  function addLock(value) {
    if ($('yaml').value.trim()) return fail('Import the pasted YAML first, or clear it to start a new configuration.');
    if (locks.some(lock => lock.mac === value.mac)) return fail('This lock is already listed. Choose a different lock.');
    $('notice').textContent = '';
    clearManual();
    resetScan();
    const name = value.name || (locks.length ? `Lock ${locks.length+1}` : 'Sesame Lock');
    locks.push({name,model:value.model,mac:value.mac,secret:value.secret});
    render();
    $('locks').lastElementChild.scrollIntoView({block:'nearest'});
  }
  $('add').onclick = async () => {
    resetScan(); const token = generation;
    const secret = $('key').value.trim();
    if (!/^[a-f0-9]{32}$/i.test(secret)) return fail('Enter a secret key with 32 hex digits.');
    let mac = $('address').value.trim().toUpperCase();
    if (!/^(?:[0-9A-F]{2}:){5}[0-9A-F]{2}$/.test(mac)) {
      try { mac = await window.SesameQR.address(mac); }
      catch {
        if (token === generation) fail('Use a MAC address like AA:BB:CC:DD:EE:FF or a dashed UUID. UUIDs require HTTPS or localhost.');
        return;
      }
    }
    if (token === generation) addLock({mac,secret});
  };
  function decode(source,w,h,limit) {
    if (!w || !h) return null;
    const canvas = document.createElement('canvas');
    const scale = Math.min(1,limit/Math.max(w,h));
    canvas.width = Math.round(w*scale);canvas.height = Math.round(h*scale);
    const ctx = canvas.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(source,0,0,canvas.width,canvas.height);
    const pixels = ctx.getImageData(0,0,canvas.width,canvas.height);
    canvas.width = canvas.height = 0;
    return jsQR(pixels.data,pixels.width,pixels.height)?.data;
  }
  $('camera').onclick = async () => {
    resetScan(); const token = generation;
    $('notice').textContent = '';
    $('scanner').hidden = false; $('actions').hidden = true;
    $('scanner').scrollIntoView({block:'nearest'});
    try {
      const input = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1280}},audio:false});
      if (token !== generation) return input.getTracks().forEach(t=>t.stop());
      video.srcObject = stream = input;
      await video.play();
      const read = () => {
        if (token !== generation) return;
        if (!input.active) return fail('Camera stopped. Try again or choose a screenshot.');
        let text;
        try { text = decode(video,video.videoWidth,video.videoHeight,960); }
        catch { return fail('Could not read camera frames. Try a screenshot instead.'); }
        if (text) accept(text,token); else setTimeout(read,185);
      };
      read();
    } catch { if (token === generation) fail('Camera unavailable. Allow camera access over HTTPS or choose a screenshot.'); }
  };
  $('stop').onclick = resetScan;
  $('image').onclick = () => $('file').click();
  $('file').onchange = async () => {
    const file = $('file').files[0]; $('file').value = '';
    if (!file) return;
    resetScan(); const token = generation;
    $('notice').textContent = ''; $('camera').disabled = $('image').disabled = true;
    let bitmap;
    try {
      bitmap = await createImageBitmap(file);
      if (token !== generation) return;
      const text = decode(bitmap,bitmap.width,bitmap.height,1800);
      if (text) await accept(text,token);
      else fail('No QR code found. Crop the image around one complete code and try again.');
    } catch { if (token === generation) fail('Could not read this image. Try a PNG or JPEG screenshot.'); }
    finally {bitmap?.close()}
  };
  async function copy(field) {
    if (!output) return;
    clearTimeout(toast);
    try {
      await navigator.clipboard.writeText(output[field]);
      $('clipboard').textContent = field === 'device' ? 'Device YAML copied' : 'Secrets copied';
    } catch { $('clipboard').textContent = 'Copy unavailable. Select the text and copy manually.'; }
    toast = setTimeout(()=>$('clipboard').textContent='',2700);
  }
  $('show').onclick = () => {visible = !visible; update()};
  $('showDevice').onclick = () => {showDevice = !showDevice; update()};
  $('copyDevice').onclick = () => copy('device');
  $('copySecrets').onclick = () => copy('secrets');
  $('clear').onclick = clear;
  $('multi').onchange = $('version').oninput = update;
  document.addEventListener('visibilitychange',()=>{
    if (document.hidden) {if (!$('scanner').hidden) resetScan(); visible = showDevice = false; update()}
  });
  window.addEventListener('pagehide',clear);
  window.addEventListener('hashchange',openMigration);
  clear();
  openMigration();
})();
