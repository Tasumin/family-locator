"""The card's focus: option (#30): open on one person without an exclude list per person."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).parent.parent
CARD = (ROOT / "custom_components" / "family_locator" / "frontend" / "family-locator.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_focus_option_is_documented() -> None:
    assert "focus: person.mum" in README


def test_focus_only_applies_to_someone_the_card_shows() -> None:
    # persons is already filtered by exclude, admin-hidden and this login's permissions,
    # so focusing must go through that list rather than trusting the config value.
    assert "persons.includes(focus)" in CARD
    assert "this._applyFocus(persons)" in CARD


def test_focus_is_applied_once_so_back_stays_on_everyone() -> None:
    assert "this._focusDone = false" in CARD
    assert "if (this._focusDone || !focus || this._person" in CARD
    assert "this._focusDone = true" in CARD
