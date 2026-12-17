"""C6.x valves split their manufacturer record across advertisement and scan response."""

from custom_components.chandler_legacy_view.const import (
    DATA_CONNECTION_MANAGER, DATA_DISCOVERY_MANAGER, DOMAIN,
)
from evb034_packets import frames
from packets import LOGGED_SHORT_ADVERTISEMENTS

# Captured from a Series 3 metered softener running C6.18 (name C2_01).
# The advertisement holds status, error, clock 07:06, valve type 1 and series 3.
STATUS_ADVERTISEMENT = bytes.fromhex("02010609ff3a07000007060103")
# The scan response holds the name, the firmware pair 06 12 and a 128-bit service.
SCAN_RESPONSE = bytes.fromhex(
    "05ff3a070612" "0609" + b"C2_01".hex()
    + "1107" + bytes.fromhex("8d53dc1d1db74cd3868b8a527460aa84")[::-1].hex()
)


def advertise_split(bluetooth_io, *order):
    records = {"status": (STATUS_ADVERTISEMENT, bytes.fromhex("000007060103")),
               "firmware": (SCAN_RESPONSE, bytes.fromhex("0612"))}
    for kind in order:
        raw, data = records[kind]
        bluetooth_io.advertise(name="C2_01", raw=raw, manufacturer_data={1850: data})


def discovered(hass, entry):
    return hass.data[DOMAIN][entry.entry_id][DATA_DISCOVERY_MANAGER].devices["valve-a"]


async def test_scan_response_firmware_identifies_c6_before_connecting(
    hass, runtime_factory, bluetooth_io,
):
    entry = await runtime_factory()
    advertise_split(bluetooth_io, "status", "firmware", "status")
    await hass.async_block_till_done()
    advertisement = discovered(hass, entry)
    assert advertisement.model == "Evb034"
    assert advertisement.firmware_version == 618
    assert advertisement.valve_data_parsed
    assert (advertisement.valve_time_hours, advertisement.valve_time_minutes) == (7, 6)
    assert advertisement.salt_sensor_status == 0
    assert advertisement.valve_error == 0
    assert advertisement.valve_type == "MeteredSoftener"
    assert advertisement.valve_series_version == 3


async def test_status_record_is_not_decoded_until_the_valve_is_known_to_be_c6(
    hass, runtime_factory, bluetooth_io,
):
    entry = await runtime_factory()
    advertise_split(bluetooth_io, "status")
    await hass.async_block_till_done()
    advertisement = discovered(hass, entry)
    assert advertisement.model is None
    assert not advertisement.valve_data_parsed


async def test_evb019_short_records_are_not_read_as_c6_status(hass, runtime_factory, bluetooth_io):
    entry = await runtime_factory()
    raw = bytes.fromhex(LOGGED_SHORT_ADVERTISEMENTS[0])
    bluetooth_io.advertise(raw=raw, manufacturer_data={1850: raw[7:13]})
    await hass.async_block_till_done()
    advertisement = discovered(hass, entry)
    assert advertisement.model is None
    assert advertisement.valve_time_hours is None


async def test_split_c6_valve_starts_with_the_documented_id_packet(
    hass, runtime_factory, bluetooth_io, transport, clock,
):
    """No Evb019 DeviceList request precedes EA on a C6.x valve."""
    entry = await runtime_factory()
    advertise_split(bluetooth_io, "status", "firmware")
    await hass.async_block_till_done()
    valve = transport.valve()
    valve.firmware_version = 618
    valve.identification_packets.append(frames({
        "dlc": 23, "dlf": 618, "dlvt": 1, "dli": 0, "dlvs": 3, "dlr": 0,
    }))
    connection = hass.data[DOMAIN][entry.entry_id][DATA_CONNECTION_MANAGER].get_connection("valve-a")
    await clock.run(connection.async_poll(), budget=30)
    writes = [payload for _, payload in valve.writes]
    assert writes[0] == b"\xea"
    assert bytes([116] * 20) not in writes


async def test_likely_c6_valve_is_not_probed_before_its_firmware_arrives(
    hass, runtime_factory, bluetooth_io, transport, clock,
):
    """HA can restore only the status advertisement at startup; wait for the scan response."""
    entry = await runtime_factory()
    advertise_split(bluetooth_io, "status")
    await hass.async_block_till_done()
    assert discovered(hass, entry).c6_status_candidate
    valve = transport.valve()
    valve.firmware_version = 618
    valve.identification_packets.append(frames({
        "dlc": 23, "dlf": 618, "dlvt": 1, "dli": 0, "dlvs": 3, "dlr": 0,
    }))
    connection = hass.data[DOMAIN][entry.entry_id][DATA_CONNECTION_MANAGER].get_connection("valve-a")
    assert not await clock.run(connection.async_poll())
    assert valve.clients == []
    advertise_split(bluetooth_io, "firmware")
    await hass.async_block_till_done()
    await clock.run(connection.async_poll(), budget=30)
    writes = [payload for _, payload in valve.writes]
    assert writes[0] == b"\xea"
    assert bytes([116] * 20) not in writes


async def test_likely_c6_valve_without_firmware_falls_back_after_the_grace_period(
    hass, runtime_factory, bluetooth_io, transport, clock,
):
    entry = await runtime_factory()
    advertise_split(bluetooth_io, "status")
    await hass.async_block_till_done()
    valve = transport.valve()
    connection = hass.data[DOMAIN][entry.entry_id][DATA_CONNECTION_MANAGER].get_connection("valve-a")
    assert not await clock.run(connection.async_poll())
    assert valve.clients == []
    await clock.advance(61)
    await clock.run(connection.async_poll(), budget=60)
    assert valve.clients
