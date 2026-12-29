"""Build a disposable ESPHome node. Never uses the owner's secrets.yaml."""
import argparse
import base64
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BOARDS = {'s3': 'esp32-s3-devkitc-1', 'esp32': 'esp32dev',
          'c3': 'esp32-c3-devkitm-1', 'c6': 'esp32-c6-devkitc-1'}


def configuration(board, profile):
    config = (ROOT / 'sesame-bt-proxy.yaml').read_text()
    if board != 's3':
        # Only the S3 example has 16 MB flash and a wired W5500.
        config = (config[:config.index('  board:')] + f'  board: {BOARDS[board]}\n'
                  + config[config.index('  framework:'):])
        config = (config[:config.index('ethernet:')] + 'wifi:\n  ssid: sesame-ci\n\n'
                  + config[config.index('api:'):])
    if profile == 'lock-only':
        config = config[:config.index('    battery_pct:')]
        config = config.replace('esp32_ble_tracker:\n', '')
        config = config.replace('- id: front_door_ble\n    ', '- ')
        config = config.replace('- ble_client_id: front_door_ble\n    ', '- ')
    if profile == 'proxy':
        # Leave one of the default three BLE slots for the lock.
        config += '\nbluetooth_proxy:\n  active: true\n  connection_slots: 2\n'
    return config


def build(args, work):
    config = configuration(args.board, args.profile)
    if args.mode == 'base':
        config = config.split('external_components:')[0]
    elif args.git_ref:
        config = config.replace('  - source: components',
                                f'  - source:\n      type: git\n      url: {ROOT.as_uri()}\n      ref: {args.git_ref}')
    else:
        (work / 'components').symlink_to(args.components.resolve(), target_is_directory=True)
    (work / 'node.yaml').write_text(config)
    (work / 'secrets.yaml').write_text(f'''sesame_mac: 'CA:FE:BA:BE:12:34'
sesame_secret: '{secrets.token_hex(16)}'
sesame_api_key: '{base64.b64encode(secrets.token_bytes(32)).decode()}'
''')
    cmd = [sys.executable, '-m', 'esphome', 'compile']
    if args.mode == 'generate':
        cmd.append('--only-generate')
    subprocess.run(cmd + ['node.yaml'], cwd=work, check=True)
    output = work / '.esphome/build/sesame-bt-proxy-poe'
    if args.mode != 'base':
        main = (output / 'src/main.cpp').read_text()
        for fragment in ('register_ble_node(', 'set_secret('):
            assert fragment in main, fragment
        for fragment in ('set_battery_pct(', 'set_battery_voltage(',
                         'set_battery_critical(', 'set_connection_sensor('):
            assert (fragment in main) == (args.profile != 'lock-only'), fragment
        if args.profile == 'proxy':
            assert '->set_active(true)' in main
    if args.mode != 'generate':
        size = (output / 'build/firmware.ota.bin').stat().st_size
        report = f'{args.board} / {args.mode or args.profile}: {size:,} bytes (OTA)'
        print(report)
        if summary := os.getenv('GITHUB_STEP_SUMMARY'):
            with open(summary, 'a') as stream:
                print(f'- {report}', file=stream)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', nargs='?', choices=['generate', 'base'])
    parser.add_argument('--board', choices=BOARDS, default='s3')
    parser.add_argument('--profile', choices=['lock-only', 'full', 'proxy'], default='full')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--components', type=Path, default=ROOT / 'components')
    source.add_argument('--git-ref', help='fetch a local branch or tag through ESPHome')
    with tempfile.TemporaryDirectory(prefix='sesame-check-') as directory:
        build(parser.parse_args(), Path(directory))
