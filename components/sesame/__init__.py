"""Sesame 5 and 6 series locks via ESPHome's native BLE client."""
import re

import esphome.codegen as cg
import esphome.config_validation as cv
import esphome.final_validate as fv
from esphome.core import CORE, EsphomeError
from esphome.core.config import DEVICE_SCHEMA
from esphome.components import binary_sensor, ble_client, esp32, lock, sensor, text_sensor
from esphome.const import (
    CONF_MAC_ADDRESS, CONF_MODEL, DEVICE_CLASS_BATTERY, DEVICE_CLASS_CONNECTIVITY, DEVICE_CLASS_VOLTAGE,
    DEVICE_CLASS_DURATION, DEVICE_CLASS_PROBLEM, DEVICE_CLASS_TIMESTAMP,
    ENTITY_CATEGORY_DIAGNOSTIC, STATE_CLASS_MEASUREMENT,
    STATE_CLASS_TOTAL_INCREASING, UNIT_PERCENT, UNIT_SECOND, UNIT_VOLT,
)

AUTO_LOAD = ['lock', 'sensor', 'binary_sensor', 'text_sensor']
DEPENDENCIES = ['esp32', 'ble_client']
MULTI_CONF = True

SesameModel = cg.global_ns.namespace('libsesame3bt').namespace('Sesame').enum('model_t', is_class=True)
MODELS = ('sesame_5', 'sesame_5_pro', 'sesame_5_us', 'sesame_6', 'sesame_6_pro')

SesameLock = cg.esphome_ns.namespace('sesame').class_(
    'SesameLock', lock.Lock, cg.Component, ble_client.BLEClientNode
)


def validate_version(value):
    value = cv.string_strict(value)
    if value == 'bundled':  # compatibility with older package defaults
        return 'pinned'
    if not re.fullmatch(r'pinned|v[0-9]+\.[0-9]+\.[0-9]+|[0-9a-f]{40}', value):
        raise cv.Invalid('Use pinned, an upstream tag like v0.50.0, or a full lowercase commit SHA')
    return value


def validate_key(value):
    value = cv.string_strict(value)
    if not re.fullmatch(r'[a-fA-F0-9]{32}', value):
        raise cv.Invalid('Expected a 16-byte Sesame key as 32 hexadecimal characters')
    return value


def validate_history_tag(value):
    # OS3 limits text tags by encoded size, not characters.
    value = cv.string_strict(value)
    if len(value.encode('utf-8')) > 29:
        raise cv.Invalid('History tag must be at most 29 UTF-8 bytes')
    return value


def _lock_id(config):
    # !extend matches the outer list item's id. Keep the original lock.id form too.
    if isinstance(config, dict) and 'id' in config and isinstance(config.get('lock'), dict):
        if 'id' in config['lock']:
            raise cv.Invalid('Specify only one of id and lock.id')
        config = config.copy()
        config['lock'] = {**config['lock'], 'id': config.pop('id')}
    return config


TEXT_ENTITIES = ('last_error', 'last_operation', 'operation_source', 'operation_tag')


def _device_schema(value):
    # Older ESPHome rejects relation; newer ESPHome requires it.
    if isinstance(value, dict) and 'relation' in DEVICE_SCHEMA.schema:
        value = {'relation': 'via', **value}
    return DEVICE_SCHEMA(value)


CONFIG_SCHEMA = cv.Schema({
    cv.Optional('device'): _device_schema,
    cv.Required(CONF_MODEL): cv.string_strict,
    cv.Optional('core_version', default='pinned'): validate_version,
    cv.Required('secret'): cv.sensitive(validate_key) if hasattr(cv, 'sensitive') else validate_key,
    cv.Optional('history_tag', default='ESPHome'): validate_history_tag,
    cv.Required('lock'): lock.lock_schema(SesameLock),
    cv.Optional('battery_pct'): sensor.sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC,
        unit_of_measurement=UNIT_PERCENT, device_class=DEVICE_CLASS_BATTERY,
        state_class=STATE_CLASS_MEASUREMENT, accuracy_decimals=1),
    cv.Optional('battery_voltage'): sensor.sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC,
        unit_of_measurement=UNIT_VOLT, device_class=DEVICE_CLASS_VOLTAGE,
        state_class=STATE_CLASS_MEASUREMENT, accuracy_decimals=2),
    cv.Optional('battery_critical'): binary_sensor.binary_sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, device_class=DEVICE_CLASS_BATTERY),
    cv.Optional('connection_sensor'): binary_sensor.binary_sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, device_class=DEVICE_CLASS_CONNECTIVITY),
    cv.Optional('connection_uptime'): sensor.sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, device_class=DEVICE_CLASS_DURATION,
        unit_of_measurement=UNIT_SECOND, state_class=STATE_CLASS_MEASUREMENT, accuracy_decimals=0),
    cv.Optional('reconnect_count'): sensor.sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, state_class=STATE_CLASS_TOTAL_INCREASING,
        accuracy_decimals=0),
    cv.Optional('position'): sensor.sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, accuracy_decimals=0),
    cv.Optional('target'): sensor.sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, accuracy_decimals=0),
    cv.Optional('motor_stopped'): binary_sensor.binary_sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC),
    cv.Optional('clutch_failed'): binary_sensor.binary_sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, device_class=DEVICE_CLASS_PROBLEM),
    cv.Optional('operation_time'): sensor.sensor_schema(
        entity_category=ENTITY_CATEGORY_DIAGNOSTIC, device_class=DEVICE_CLASS_TIMESTAMP,
        accuracy_decimals=0),
    **{cv.Optional(key): text_sensor.text_sensor_schema(entity_category=ENTITY_CATEGORY_DIAGNOSTIC)
       for key in TEXT_ENTITIES},
}).extend(cv.COMPONENT_SCHEMA).extend(ble_client.BLE_CLIENT_SCHEMA)


def _validate_model(config):
    name = config[CONF_MODEL]
    if config['core_version'] == 'pinned' or not re.fullmatch(r'sesame_(?:[5-9]|[1-9][0-9]+)(?:_[a-z0-9]+)*', name):
        with cv.prepend_path(CONF_MODEL):
            cv.one_of(*MODELS)(name)
    return config


def _expand_operation_details(config):
    """Expand the opt-in record before ESPHome registers entity IDs."""
    if not isinstance(config, dict) or 'operation_details' not in config:
        return config
    config = config.copy()
    with cv.prepend_path('operation_details'):
        if not cv.boolean(config.pop('operation_details')):
            return config
        parent = config.get('lock')
        if not isinstance(parent, dict) or not parent.get('name'):
            raise cv.Invalid('Specify a lock name to generate operation details')
        for key in ('last_operation', 'operation_source', 'operation_tag', 'operation_time'):
            entity = {'name': f"{parent['name']} {key.replace('_', ' ').title()}"}
            if 'device_id' in parent:
                entity['device_id'] = parent['device_id']
            if 'id' in parent:
                entity['id'] = f"{str(parent['id']).removesuffix('_lock')}_{key}"
            config.setdefault(key, entity)
    return config


CONFIG_SCHEMA = cv.All(_lock_id, _expand_operation_details, CONFIG_SCHEMA, _validate_model)


def _client_config(full, client_id):
    # get_declaring_config wasn't available throughout ESPHome 2026.
    return full.get_config_for_path(full.get_path_for_id(client_id)[:-1])


def _validate_assignment(config):
    version = fv.full_config.get().data.setdefault('sesame_core_version', config['core_version'])
    if version != config['core_version']:
        raise cv.Invalid('All Sesame locks on a node must use the same core_version')
    client_id = config[ble_client.CONF_BLE_CLIENT_ID]
    mac = str(_client_config(fv.full_config.get(), client_id)[CONF_MAC_ADDRESS])
    assigned = fv.full_config.get().data.setdefault('sesame', {})
    if mac in assigned:
        previous = assigned[mac]
        if previous == client_id:
            message = f"BLE client '{client_id}' is already assigned to a Sesame lock"
        else:
            message = f"BLE client '{client_id}' has the same MAC address as '{previous}'"
        raise cv.Invalid(
            f'{message}. Use a distinct BLE client and MAC address for each Sesame lock',
            path=[ble_client.CONF_BLE_CLIENT_ID],
        )
    assigned[mac] = client_id
    # IDs are resolved now. Let ESPHome generate and register the device as usual.
    if 'device' in config:
        fv.full_config.get()['esphome']['devices'].append(config.pop('device'))
    return config


FINAL_VALIDATE_SCHEMA = _validate_assignment


def FILTER_SOURCE_FILES():
    # Ignore legacy generated files left behind by older local builds.
    return list(CORE.data.get('sesame_core_files', {}))


async def to_code(config):
    if 'sesame_core_files' not in CORE.data:
        from .core_loader import prepare
        files = prepare(config['core_version'], CORE.data_dir / 'sesame-core')
        for name, path in files.items():
            if not esp32.add_extra_build_file(f'src/esphome/components/sesame/{name}', path):
                raise EsphomeError(f'Duplicate Sesame build file: {name}')
        CORE.data['sesame_core_files'] = files
    model = config[CONF_MODEL]
    if config['core_version'] != 'pinned':
        header = CORE.data['sesame_core_files']['upstream_Sesame.h'].read_text()
        enum = re.search(r'enum\s+class\s+model_t\b[^{]*\{([^}]*)\}', header)
        if not enum or not re.search(rf'^\s*{re.escape(model)}\s*[,=]', enum[1], re.M):
            raise EsphomeError(f"Sesame core {config['core_version']} does not declare {model} in model_t")
    if hasattr(esp32, 'require_mbedtls_tls_extras'):
        esp32.require_mbedtls_tls_extras(['CONFIG_MBEDTLS_CCM_C'])
    else:
        # Earlier builders configure these algorithms directly through ESP-IDF.
        esp32.add_idf_sdkconfig_option('CONFIG_MBEDTLS_CCM_C', True)
        esp32.add_idf_sdkconfig_option('CONFIG_MBEDTLS_CMAC_C', True)
    var = await lock.new_lock(config['lock'])
    await cg.register_component(var, config)
    await ble_client.register_ble_node(var, config)
    client = _client_config(CORE.config, config[ble_client.CONF_BLE_CLIENT_ID])
    if client[ble_client.CONF_AUTO_CONNECT]:
        cg.add(var.set_reconnect_backoff(True))
    cg.add(var.set_secret(getattr(SesameModel, model), config['secret']))
    cg.add(var.set_history_tag(config['history_tag']))
    for key in ('battery_pct', 'battery_voltage', 'connection_uptime', 'reconnect_count',
                'position', 'target', 'operation_time'):
        if key in config:
            entity = await sensor.new_sensor(config[key])
            cg.add(getattr(var, 'set_' + key)(entity))
    for key in ('battery_critical', 'connection_sensor', 'motor_stopped', 'clutch_failed'):
        if key in config:
            entity = await binary_sensor.new_binary_sensor(config[key])
            cg.add(getattr(var, 'set_' + key)(entity))
    for key in TEXT_ENTITIES:
        if key in config:
            entity = await text_sensor.new_text_sensor(config[key])
            cg.add(getattr(var, 'set_' + key)(entity))
