"""Automatic connection attempts back off after consecutive failures."""

from custom_components.chandler_legacy_view.const import CONNECTION_FAILURE_BACKOFF
from packets import dashboard_frames
from test_polling_policy import refresh_action, setup_readings

BACKOFF = [delay.total_seconds() for delay in CONNECTION_FAILURE_BACKOFF]


async def advertise_until(clock, bluetooth_io, predicate, budget):
    """Keep the valve advertising until ``predicate`` holds; return elapsed seconds."""
    start = clock.utcnow()
    while not predicate():
        elapsed = (clock.utcnow() - start).total_seconds()
        assert elapsed <= budget, f"condition not met within {budget} seconds"
        bluetooth_io.advertise()
        await clock.advance(1)
    return (clock.utcnow() - start).total_seconds()


async def test_automatic_attempts_back_off_to_cap_and_reset_on_success(
    hass, runtime_factory, bluetooth_io, transport, clock,
):
    _, connection, _ = await setup_readings(hass, runtime_factory, bluetooth_io)
    valve = transport.valve()
    valve.operations["dashboard"].failure = OSError("valve not answering")
    await clock.run(hass.async_start())
    await advertise_until(clock, bluetooth_io, lambda: connection._consecutive_failures == 1, 60)
    # Five steps, then the cap repeats; never sooner than the step.
    for failures, delay in enumerate([*BACKOFF, BACKOFF[-1]], start=1):
        attempts = len(transport.attempts)
        gap = await advertise_until(
            clock, bluetooth_io, lambda: len(transport.attempts) > attempts, delay + 10,
        )
        assert delay - 1 <= gap <= delay + 2, (failures, gap)
        await advertise_until(
            clock, bluetooth_io, lambda: connection._consecutive_failures == failures + 1, 30,
        )
    assert connection.last_success is None

    # A successful read clears the back-off.
    valve.operations["dashboard"].failure = None
    valve.dashboards.append(dashboard_frames(gallons=5))
    await advertise_until(
        clock, bluetooth_io, lambda: connection.last_success is not None, BACKOFF[-1] + 30,
    )
    await clock.drain()
    assert connection._consecutive_failures == 0
    assert connection._backoff_remaining() == 0


async def test_manual_refresh_is_not_held_by_backoff(
    hass, runtime_factory, bluetooth_io, transport, clock, refresh_action,
):
    _, connection, usage = await setup_readings(hass, runtime_factory, bluetooth_io)
    valve = transport.valve()
    valve.operations["dashboard"].failure = OSError("valve not answering")
    await clock.run(hass.async_start())
    await advertise_until(clock, bluetooth_io, lambda: connection._consecutive_failures == 3, 400)
    # Automatic attempts now wait five minutes; a manual refresh only
    # observes the normal 30-second minimum.
    assert connection._backoff_remaining() > 250
    valve.operations["dashboard"].failure = None
    valve.dashboards.append(dashboard_frames(gallons=7))
    started = clock.utcnow()
    await clock.run(refresh_action(usage), budget=60)
    assert (clock.utcnow() - started).total_seconds() <= 31
    assert hass.states.get(usage).state == "7"
    assert connection._backoff_remaining() == 0
