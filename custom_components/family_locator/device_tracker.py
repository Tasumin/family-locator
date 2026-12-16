"""One location entity per family member."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_MEMBER_ADDED, SIGNAL_MEMBER_UPDATED
from .hub import KMH_TO_MPH, FamilyLocator, member_device_info


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    fl: FamilyLocator = entry.runtime_data
    async_add_entities(MemberTracker(fl, mid) for mid in fl.members)

    @callback
    def _added(mid: str) -> None:
        async_add_entities([MemberTracker(fl, mid)])

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_MEMBER_ADDED, _added))


def live_attributes(fl: FamilyLocator, mid: str) -> dict[str, Any]:
    """What changes without a new position: kept on the member's Status sensor, not on the tracker."""
    if mid not in fl.members:
        return {}
    info = fl.member_info(mid)
    attrs: dict[str, Any] = {
        "member_id": mid,
        "status": info["status"],
        "mode": info["mode"],
        "watching": info["watching"],
        "connected": info["connected"],
        "motion": info.get("motion"),  # drive, drive_stopped, walk or stop (movement.py)
    }
    if fl.last.get(mid):
        if info.get("checked"):
            attrs["last_checked"] = datetime.fromtimestamp(info["checked"], timezone.utc).isoformat()
        attrs["charging"] = fl.battery(mid)[1]
    dh = fl.drive.get(mid)
    if dh:
        attrs["drive_home_miles"] = dh["miles"]
        attrs["drive_home_minutes"] = dh["minutes"]
    return attrs


class MemberTracker(TrackerEntity):
    _attr_has_entity_name = True
    _attr_name = None  # the entity is named after the member's device: just their name
    _attr_should_poll = False

    def __init__(self, fl: FamilyLocator, mid: str) -> None:
        self._fl = fl
        self._mid = mid
        self._attr_unique_id = f"{DOMAIN}_{mid}"
        self.entity_id = f"device_tracker.{DOMAIN}_{mid}"
        self._attr_device_info = member_device_info(fl.members[mid])

    @property
    def available(self) -> bool:
        return self._mid in self._fl.members

    @property
    def _p(self) -> dict[str, Any] | None:
        return self._fl.last.get(self._mid)

    @property
    def source_type(self) -> SourceType:
        return SourceType.GPS

    @property
    def force_update(self) -> bool:
        # Home Assistant counts every write of a pushed tracker as an update, even an unchanged one, and this
        # tracker is written every 30 seconds. A person goes with the most recently updated GPS tracker, so an
        # old position here kept winning over a newer one from the Home Assistant app on the same phone (a person
        # who had left stayed Home). Only a real change (a new position) is an update.
        return False

    @property
    def latitude(self) -> float | None:
        return self._p["lat"] if self._p else None

    @property
    def longitude(self) -> float | None:
        return self._p["lon"] if self._p else None

    @property
    def location_accuracy(self) -> float:
        return float(self._p["acc"]) if self._p and self._p.get("acc") is not None else 0

    @property
    def icon(self) -> str:
        return "mdi:human-child" if self._fl.members.get(self._mid, {}).get("kid") else "mdi:account"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Only what belongs to the last position, so the tracker changes only when a new position comes in.

        Home Assistant's person goes with whichever GPS tracker was updated most recently. Status, "last checked",
        charging and the drive home change without a new position (the phone check answered, the battery moved);
        on this entity they made an old position look new, and a person with a second tracker (like the Home
        Assistant app) flipped between the two places. Those live on the Status sensor (live_attributes).
        """
        if self._mid not in self._fl.members:
            return {}
        p = self._p or {}
        attrs: dict[str, Any] = {"member_id": self._mid, "platform": self._fl.members[self._mid].get("platform")}
        if p:
            attrs["last_seen"] = datetime.fromtimestamp(p["tst"], timezone.utc).isoformat()
            if p.get("vel") is not None:
                attrs["speed_mph"] = round(max(0.0, p["vel"]) * KMH_TO_MPH, 1)
                attrs["speed"] = round(max(0.0, p["vel"]) / 3.6, 2)  # m/s, like the mobile app
            if p.get("cog") is not None:
                attrs["heading"] = p["cog"]
            if p.get("alt") is not None:
                attrs["altitude"] = p["alt"]
        return attrs

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_MEMBER_UPDATED.format(self._mid), self._update)
        )

    @callback
    def _update(self) -> None:
        if self._mid not in self._fl.members:
            self.hass.async_create_task(self.async_remove(force_remove=True))
            return
        self.async_write_ha_state()
