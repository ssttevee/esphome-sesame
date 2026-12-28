"""Sesame 5 series via ESPHome's native BLE client."""
import re

import esphome.codegen as cg
import esphome.config_validation as cv
import esphome.final_validate as fv
from esphome.core import CORE
from esphome.components import binary_sensor, ble_client, esp32, lock, sensor
from esphome.const import (
    CONF_MAC_ADDRESS, CONF_MODEL, DEVICE_CLASS_BATTERY, DEVICE_CLASS_CONNECTIVITY, DEVICE_CLASS_VOLTAGE,
    DEVICE_CLASS_DURATION, ENTITY_CATEGORY_DIAGNOSTIC, STATE_CLASS_MEASUREMENT,
    STATE_CLASS_TOTAL_INCREASING, UNIT_PERCENT, UNIT_SECOND, UNIT_VOLT,
)

AUTO_LOAD = ['lock', 'sensor', 'binary_sensor']
DEPENDENCIES = ['esp32', 'ble_client']
MULTI_CONF = True

SesameModel = cg.global_ns.namespace('libsesame3bt').namespace('Sesame').enum('model_t', is_class=True)
MODELS = {name: getattr(SesameModel, name) for name in ('sesame_5', 'sesame_5_pro', 'sesame_5_us')}

SesameLock = cg.esphome_ns.namespace('sesame').class_(
    'SesameLock', lock.Lock, cg.Component, ble_client.BLEClientNode
)


def validate_key(value):
    value = cv.string_strict(value)
    if not re.fullmatch(r'[a-fA-F0-9]{32}', value):
        raise cv.Invalid('Expected a 16-byte Sesame key as 32 hexadecimal characters')
    return value


CONFIG_SCHEMA = cv.Schema({
    cv.Required(CONF_MODEL): cv.enum(MODELS),
    cv.Required('secret'): cv.sensitive(validate_key),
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
}).extend(cv.COMPONENT_SCHEMA).extend(ble_client.BLE_CLIENT_SCHEMA)


def _validate_assignment(config):
    client_id = config[ble_client.CONF_BLE_CLIENT_ID]
    mac = str(fv.get_declaring_config(client_id)[CONF_MAC_ADDRESS])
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
    return config


FINAL_VALIDATE_SCHEMA = _validate_assignment


async def to_code(config):
    esp32.require_mbedtls_tls_extras(['CONFIG_MBEDTLS_CCM_C'])
    var = await lock.new_lock(config['lock'])
    await cg.register_component(var, config)
    await ble_client.register_ble_node(var, config)
    client = fv.get_declaring_config(config[ble_client.CONF_BLE_CLIENT_ID], CORE.config)
    if client[ble_client.CONF_AUTO_CONNECT]:
        cg.add(var.set_reconnect_backoff(True))
    cg.add(var.set_secret(config[CONF_MODEL], config['secret']))
    for key in ('battery_pct', 'battery_voltage', 'connection_uptime', 'reconnect_count'):
        if key in config:
            entity = await sensor.new_sensor(config[key])
            cg.add(getattr(var, 'set_' + key)(entity))
    for key in ('battery_critical', 'connection_sensor'):
        if key in config:
            entity = await binary_sensor.new_binary_sensor(config[key])
            cg.add(getattr(var, 'set_' + key)(entity))
