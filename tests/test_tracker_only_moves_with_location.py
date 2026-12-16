"""Family Locator's tracker only changes with a new position, so a person with a second tracker doesn't flip.

Home Assistant's person goes with whichever GPS tracker was updated most recently. Status, "last checked",
charging and the drive home used to be attributes of the tracker, so they made an old position look new: a
person whose Home Assistant app said Away jumped back Home every time Family Locator's status changed.
"""

from __future__ import annotations

import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN, SIGNAL_MEMBER_UPDATED

HOME = (41.0, -81.0)
AWAY = (41.05, -81.08)  # a few miles away


async def _setup(hass: HomeAssistant):
    await hass.config.async_update(latitude=HOME[0], longitude=HOME[1])
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "zone", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    await hass.async_add_executor_job(fl.db.delete_member, "flip_tess")
    m = await fl.async_add_member("Flip Tess")
    await fl._add_point(m["id"], {"lat": HOME[0], "lon": HOME[1], "acc": 10, "tst": int(time.time()) - 1800, "batt": 80})
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(m["id"]))
    await hass.async_block_till_done()
    return fl, m["id"]


async def test_status_changes_dont_make_an_old_position_look_new(hass):
    fl, mid = await _setup(hass)
    trk = f"device_tracker.{DOMAIN}_{mid}"
    before = hass.states.get(trk)
    assert before is not None and before.state == "home"

    fl.drive[mid] = {"lat": 0, "lon": 0, "at": time.time(), "miles": 3.2, "minutes": 9}  # drive home worked out
    fl.watch_until[mid] = time.time() + 600  # someone started watching
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))
    await hass.async_block_till_done()

    after = hass.states.get(trk)
    assert after.last_updated == before.last_updated  # same position: the tracker didn't change
    status = hass.states.get(f"sensor.{DOMAIN}_{mid}_status").attributes
    assert status["drive_home_miles"] == 3.2 and status["watching"] is True and "status" in status

    await fl._add_point(mid, {"lat": AWAY[0], "lon": AWAY[1], "acc": 10, "tst": int(time.time())})
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))
    await hass.async_block_till_done()
    assert hass.states.get(trk).last_updated > before.last_updated  # a new position does change it
    await fl.async_remove_member(mid)


async def test_person_with_the_home_assistant_app_doesnt_flip(hass):
    fl, mid = await _setup(hass)
    trk = f"device_tracker.{DOMAIN}_{mid}"
    assert await async_setup_component(hass, "person", {})
    storage = hass.data["person"][1]  # what Settings > People uses
    await storage.async_create_item({"name": "Tess", "device_trackers": [trk, "device_tracker.tess_phone"]})
    await hass.async_block_till_done()

    # They left. OwnTracks missed it, but the Home Assistant app on the same phone reports Away.
    hass.states.async_set("device_tracker.tess_phone", "not_home",
                          {"source_type": "gps", "latitude": AWAY[0], "longitude": AWAY[1], "gps_accuracy": 10})
    await hass.async_block_till_done()
    assert hass.states.get("person.tess").state == "not_home"

    # Family Locator's status changes while its position is still the old one at home.
    fl.drive[mid] = {"lat": 0, "lon": 0, "at": time.time(), "miles": 4.0, "minutes": 11}
    fl.watch_until[mid] = time.time() + 600
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))
    await hass.async_block_till_done()
    assert hass.states.get("person.tess").state == "not_home"  # no jump back Home
    await fl.async_remove_member(mid)
