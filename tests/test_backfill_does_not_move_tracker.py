"""Points a phone saved up and sends late (backfilled) don't move the tracker once it shows a position.

OwnTracks keeps the points it couldn't send and delivers them, oldest first, when it reaches Home Assistant again:
sometimes hours of them, a few a second. Each one was newer than the last, so each became the tracker's
position and a fresh update. A person goes with the most recently updated GPS tracker, so this morning's
"at home" points kept beating the Home Assistant app's real "away" while the person was out, and a trip that was
long over flipped them Away again when it finally arrived.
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


async def _setup(hass: HomeAssistant, name: str):
    await hass.config.async_update(latitude=HOME[0], longitude=HOME[1])
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "zone", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    m = await fl.async_add_member(name)
    await hass.async_add_executor_job(fl.db.delete_member, m["id"])  # the tests share one points file
    await hass.async_block_till_done()
    return fl, m["id"]


async def _point(hass, fl, mid, where, tst):
    assert await fl._add_point(mid, {"lat": where[0], "lon": where[1], "acc": 10, "tst": int(tst)})
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))
    await hass.async_block_till_done()


async def test_late_points_dont_move_the_tracker_but_an_on_time_one_does(hass):
    fl, mid = await _setup(hass, "Late Lou")
    trk = f"device_tracker.{DOMAIN}_{mid}"
    now = time.time()

    await _point(hass, fl, mid, HOME, now - 8 * 3600)  # the first position ever: shown even though it's old
    shown = hass.states.get(trk)
    assert shown.state == "home"

    # The phone catches up on hours it couldn't send, including a trip that ended long ago.
    for i, where in enumerate((HOME, HOME, AWAY, AWAY, HOME)):
        await _point(hass, fl, mid, where, now - 7 * 3600 + i * 60)
    after = hass.states.get(trk)
    assert after.state == "home"
    assert after.last_updated == shown.last_updated  # no fresh update for the person to pick
    assert fl.last[mid]["tst"] == int(now - 7 * 3600 + 4 * 60)  # the card and history still have them

    await _point(hass, fl, mid, AWAY, now)  # on time again
    live = hass.states.get(trk)
    assert live.state == "not_home"
    assert live.last_updated > shown.last_updated


async def test_the_regular_refresh_doesnt_show_a_late_point_either(hass):
    fl, mid = await _setup(hass, "Late Lia")
    trk = f"device_tracker.{DOMAIN}_{mid}"
    now = time.time()

    await _point(hass, fl, mid, AWAY, now - 3 * 3600)
    before = hass.states.get(trk)
    await _point(hass, fl, mid, HOME, now - 2 * 3600)  # saved up, sent late

    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))  # what the 30-second refresh sends
    await hass.async_block_till_done()
    after = hass.states.get(trk)
    assert after.state == "not_home" and after.last_updated == before.last_updated


async def test_tracker_catches_up_when_the_replay_reaches_the_present(hass):
    fl, mid = await _setup(hass, "Late Rae")
    trk = f"device_tracker.{DOMAIN}_{mid}"
    now = time.time()

    await _point(hass, fl, mid, HOME, now - 3 * 3600)
    before = hass.states.get(trk)
    for i in range(10):  # still late: held back
        await _point(hass, fl, mid, AWAY, now - 3600 + i * 60)
    assert hass.states.get(trk).last_updated == before.last_updated

    await _point(hass, fl, mid, AWAY, now - 240)  # the last saved-up point, 4 minutes late: on time
    caught_up = hass.states.get(trk)
    assert caught_up.state == "not_home"
    assert caught_up.last_updated > before.last_updated
    assert caught_up.attributes["last_seen"].startswith(
        time.strftime("%Y-%m-%dT%H:%M", time.gmtime(int(now - 240)))
    )
