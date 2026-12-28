"""Sesame 5 US via ESPHome's native BLE client."""
import re

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import binary_sensor, ble_client, esp32, lock, sensor
from esphome.const import (
    CONF_MODEL, DEVICE_CLASS_BATTERY, DEVICE_CLASS_CONNECTIVITY, DEVICE_CLASS_VOLTAGE,
    ENTITY_CATEGORY_DIAGNOSTIC, STATE_CLASS_MEASUREMENT, UNIT_PERCENT, UNIT_VOLT,
)

AUTO_LOAD = ['lock', 'sensor', 'binary_sensor']
DEPENDENCIES = ['esp32', 'ble_client']
MULTI_CONF = True

SesameLock = cg.esphome_ns.namespace('sesame').class_(
    'SesameLock', lock.Lock, cg.Component, ble_client.BLEClientNode
)


def validate_key(value):
    value = cv.string_strict(value)
    if not re.fullmatch(r'[a-fA-F0-9]{32}', value):
        raise cv.Invalid('Expected a 16-byte Sesame key as 32 hexadecimal characters')
    return value


CONFIG_SCHEMA = cv.Schema({
    cv.Required(CONF_MODEL): cv.one_of('sesame_5_us'),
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
}).extend(cv.COMPONENT_SCHEMA).extend(ble_client.BLE_CLIENT_SCHEMA)


async def to_code(config):
    esp32.require_mbedtls_tls_extras(['CONFIG_MBEDTLS_CCM_C'])
    var = await lock.new_lock(config['lock'])
    await cg.register_component(var, config)
    await ble_client.register_ble_node(var, config)
    cg.add(var.set_secret(config['secret']))
    for key in ('battery_pct', 'battery_voltage', 'battery_critical', 'connection_sensor'):
        if key in config:
            create = sensor.new_sensor if key in ('battery_pct', 'battery_voltage') else binary_sensor.new_binary_sensor
            entity = await create(config[key])
            cg.add(getattr(var, 'set_' + key)(entity))
