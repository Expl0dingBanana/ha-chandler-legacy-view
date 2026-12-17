"""Fork-only read-only build: the integration never changes valve settings."""

import importlib

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.chandler_legacy_view import const
from custom_components.chandler_legacy_view.cycle import CycleAction
from evb034_packets import frames
from test_display_off import setup_display
from test_evb034_sessions import newer_connection


@pytest.fixture
def blocked(monkeypatch):
    monkeypatch.setattr(const, "VALVE_WRITES_BLOCKED", True)


def test_shipped_build_blocks_valve_writes():
    source = importlib.util.find_spec(const.__name__).origin
    namespace = {}
    exec(compile(open(source, encoding="utf-8").read(), source, "exec"), namespace)
    assert namespace["VALVE_WRITES_BLOCKED"] is True


async def test_sign_in_skips_battery_sampling_write(
    connection_factory, bluetooth_io, transport, clock, blocked,
):
    connection, valve = newer_connection(connection_factory, bluetooth_io, transport)
    valve.identification_packets.append(frames({
        "dlf": 622, "dlc": 23, "as": 1, "dlic": 0, "gbre": 0,
    }))
    await clock.run(connection.async_poll(), budget=20)
    assert connection.last_success is not None
    assert valve.packet_requests == []
    assert not any(payload[:2] in (b"\xc0{", b"\x80{") for _, payload in valve.writes)


@pytest.mark.parametrize("firmware", [440, 622])
async def test_controls_refuse_before_connecting(
    hass, runtime_factory, bluetooth_io, transport, clock, blocked, firmware,
):
    _, connection, valve = await setup_display(
        hass, runtime_factory, bluetooth_io, transport, clock, firmware=firmware,
    )
    await clock.drain()
    clients, writes = len(valve.clients), len(valve.writes)
    with pytest.raises(HomeAssistantError, match="never changes valve settings"):
        await connection.async_set_display_off(True)
    for action in CycleAction:
        with pytest.raises(HomeAssistantError, match="never changes valve settings"):
            await connection.async_cycle_action(action)
    await clock.drain()
    assert (len(valve.clients), len(valve.writes)) == (clients, writes)
