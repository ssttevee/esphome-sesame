"""Build a disposable test node. Never uses the owner's secrets.yaml."""
import sys, subprocess, tempfile, pathlib, shutil, secrets, base64
root = pathlib.Path(__file__).resolve().parents[1]
work = pathlib.Path(tempfile.mkdtemp(prefix='sesame-check-')).resolve()
config = (root/'sesame-bt-proxy.yaml').read_text()
if 'base' in sys.argv:
    config = config.split('external_components:')[0]
else:
    shutil.copytree(root/'components',work/'components',dirs_exist_ok=True)
(work/'node.yaml').write_text(config)
(work/'secrets.yaml').write_text(f'''sesame_mac: 'CA:FE:BA:BE:12:34'
sesame_secret: '{secrets.token_hex(16)}'
sesame_api_key: '{base64.b64encode(secrets.token_bytes(32)).decode()}'
''')
print(work, flush=True)
cmd = [sys.executable, '-m', 'esphome', 'compile']
if 'generate' in sys.argv: cmd.append('--only-generate')
subprocess.run(cmd + ['node.yaml'], cwd=work, check=True)
if 'base' not in sys.argv:
    main=(work/'.esphome/build/sesame-bt-proxy-poe/src/main.cpp').read_text()
    for fragment in ('register_ble_node(', 'set_battery_pct(', 'set_battery_voltage(', 'set_battery_critical(', 'set_connection_sensor(', 'set_secret('):
        assert fragment in main, fragment
