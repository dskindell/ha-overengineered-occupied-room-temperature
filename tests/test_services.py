"""End-to-end tests of the hold actions on a real zone."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceNotSupported
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
import voluptuous as vol

from custom_components.overengineered_occupied_room_temperature.const import (
    CONF_OCCUPANCY_SENSORS,
    CONF_OPENING_SENSORS,
    DOMAIN,
)
from custom_components.overengineered_occupied_room_temperature.engine import Status, TauName
from tests.test_zone import (
    KITCHEN_WEIGHT,
    OFFICE_WEIGHT,
    TEMPERATURE,
    advance,
    person,
    record_states,
    restore_room_state,
    room,
    set_temperature,
    setup_zone,
    weight,
)

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

MOTION = "binary_sensor.kitchen_motion"
WINDOW = "binary_sensor.kitchen_window"


async def hold(
    hass: HomeAssistant, minutes: float = 30, *, target: dict[str, Any] | None = None
) -> None:
    await hass.services.async_call(
        DOMAIN,
        "hold_room",
        {"duration": {"minutes": minutes}},
        target=target or {"entity_id": KITCHEN_WEIGHT},
        blocking=True,
    )


async def cancel(hass: HomeAssistant, target: dict[str, Any] | None = None) -> None:
    await hass.services.async_call(
        DOMAIN, "cancel_hold", {}, target=target or {"entity_id": KITCHEN_WEIGHT}, blocking=True
    )


def kitchen(hass: HomeAssistant) -> dict[str, Any]:
    return dict(hass.states.get(KITCHEN_WEIGHT).attributes)


async def setup_kitchen(hass: HomeAssistant, **settings: float) -> None:
    set_temperature(hass, "kitchen", "20")
    set_temperature(hass, "office", "24")
    hass.states.async_set(MOTION, "off")
    hass.states.async_set(WINDOW, "off")
    hass.states.async_set("sensor.alex_area", "Office")
    await setup_zone(
        hass,
        [
            room(
                "kitchen",
                **{CONF_OCCUPANCY_SENSORS: [MOTION], CONF_OPENING_SENSORS: [WINDOW]},
            ),
            room("office"),
            person("Alex", "sensor.alex_area"),
        ],
        **settings,
    )


async def test_a_held_room_counts_as_a_person_until_the_hold_ends(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await setup_kitchen(hass, delay_person_enter=1.0)
    end = dt_util.utcnow() + timedelta(minutes=30)
    await hold(hass)
    attributes = kitchen(hass)
    assert (attributes["status"], attributes["hold_until"], attributes["person_present"]) == (
        "hold",
        end,
        False,
    )
    assert (attributes["tau_name"], attributes["target_weight"]) == (TauName.PERSON_RISE, 1.0)

    await advance(hass, freezer, 29, seconds=59)
    assert kitchen(hass)["status"] == "hold"
    assert weight(hass, KITCHEN_WEIGHT) > 0.99
    await advance(hass, freezer, seconds=1)
    attributes = kitchen(hass)
    assert (attributes["status"], attributes["hold_until"], attributes["tau_name"]) == (
        "unoccupied",
        None,
        TauName.PERSON_FALL,
    )


async def test_presence_changes_do_not_end_a_hold(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await setup_kitchen(hass, delay_person_enter=1.0)
    await hold(hass, 10)
    hass.states.async_set(MOTION, "on")
    hass.states.async_set("sensor.alex_area", "Kitchen")
    await advance(hass, freezer, 2)
    assert (kitchen(hass)["status"], kitchen(hass)["people"]) == ("hold", ["Alex"])
    hass.states.async_set(MOTION, "off")
    hass.states.async_set("sensor.alex_area", "Office")
    await advance(hass, freezer, 2)
    assert kitchen(hass)["status"] == "hold"
    # Back in the kitchen for more than the enter delay when the hold ends: still a person.
    hass.states.async_set("sensor.alex_area", "Kitchen")
    await advance(hass, freezer, 6)
    assert (kitchen(hass)["status"], kitchen(hass)["hold_until"]) == ("person", None)


async def test_holding_again_replaces_the_end(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await setup_kitchen(hass)
    await hold(hass, 60)
    await advance(hass, freezer, 5)
    await hold(hass, 2)
    assert kitchen(hass)["hold_until"] == dt_util.utcnow() + timedelta(minutes=2)
    await advance(hass, freezer, 2)
    assert kitchen(hass)["status"] == "unoccupied"


async def test_cancelling_ends_the_hold_at_once(hass: HomeAssistant) -> None:
    await setup_kitchen(hass)
    await hold(hass)
    await cancel(hass)
    assert (kitchen(hass)["status"], kitchen(hass)["hold_until"]) == ("unoccupied", None)


async def test_cancelling_a_room_without_a_hold_changes_nothing(hass: HomeAssistant) -> None:
    await setup_kitchen(hass)
    seen = record_states(hass)
    await cancel(hass)
    assert seen == []


async def test_an_open_room_stays_out_while_its_hold_runs(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await setup_kitchen(hass)
    hass.states.async_set(WINDOW, "on")
    await hold(hass, 10)
    assert (kitchen(hass)["status"], kitchen(hass)["target_weight"]) == ("open", 0.0)
    assert kitchen(hass)["hold_until"] is not None
    hass.states.async_set(WINDOW, "off")
    await advance(hass, freezer, 1)
    assert kitchen(hass)["status"] == "hold"


async def test_a_zone_target_holds_every_room_and_skips_the_temperature(
    hass: HomeAssistant,
) -> None:
    await setup_kitchen(hass)
    device_id = er.async_get(hass).async_get(KITCHEN_WEIGHT).device_id
    await hold(hass, target={"device_id": device_id})
    for entity_id in (KITCHEN_WEIGHT, OFFICE_WEIGHT):
        assert hass.states.get(entity_id).attributes["status"] == "hold"
    await cancel(hass, target={"device_id": device_id})
    assert kitchen(hass)["status"] == "unoccupied"
    assert hass.states.get(OFFICE_WEIGHT).attributes["status"] == "person"  # Alex is there


async def test_the_temperature_sensor_cannot_be_held(hass: HomeAssistant) -> None:
    await setup_kitchen(hass)
    with pytest.raises(ServiceNotSupported):
        await hold(hass, target={"entity_id": TEMPERATURE})


@pytest.mark.parametrize("minutes", [0.5, 24 * 60 + 1])
async def test_a_hold_lasts_1_minute_to_24_hours(hass: HomeAssistant, minutes: float) -> None:
    await setup_kitchen(hass)
    with pytest.raises(vol.Invalid):
        await hold(hass, minutes)
    assert kitchen(hass)["status"] == "unoccupied"


async def test_a_hold_carries_on_after_a_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await setup_kitchen(hass)
    await hold(hass, 10)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert kitchen(hass)["status"] == "hold"
    await advance(hass, freezer, 10)
    assert kitchen(hass)["status"] == "unoccupied"


@pytest.mark.parametrize(("left", "status"), [(120.0, "hold"), (-120.0, "unoccupied")])
async def test_a_hold_carries_on_after_a_restart_until_its_end(
    hass: HomeAssistant, left: float, status: str
) -> None:
    now = dt_util.utcnow().timestamp()
    restore_room_state(
        hass,
        weight=1.0,
        target=1.0,
        tau=2.0,
        tau_name=TauName.PERSON_RISE,
        status=Status.HOLD,
        last_occupied_state=Status.PERSON,
        last_known_temperature=20.0,
        last_seen=now,
        person_present=False,
        occupied=False,
        hold_until=now + left,
    )
    await setup_kitchen(hass)
    assert kitchen(hass)["status"] == status
