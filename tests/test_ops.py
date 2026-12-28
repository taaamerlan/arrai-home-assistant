"""The safety rule: nothing but operate_access may open the home."""

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT / "arrai"), str(ROOT / "custom_components" / "arrai")]

from arrai_ha import ops  # noqa: E402
from arrai_ha.ha import HaError  # noqa: E402

HOME = [
    {"names": "Lamp", "domain": "light", "state": "off", "areas": "Kitchen"},
    {"names": "Garage", "domain": "cover", "state": "closed", "attributes": {"device_class": "garage"}, "areas": "Yard"},
    {"names": "Mystery", "domain": "cover", "state": "closed", "areas": "Yard"},
    {"names": "Blind", "domain": "cover", "state": "open", "attributes": {"device_class": "blind"}, "areas": "Kitchen"},
    {"names": "Front door, Entrance", "domain": "lock", "state": "locked", "areas": "Hall"},
    {"names": "Front door", "domain": "binary_sensor", "state": "off", "areas": "Hall"},
    {"names": "Water", "domain": "valve", "state": "open", "areas": "Hall"},
    {"names": "Side, Porch light", "domain": "cover", "state": "open", "attributes": {"device_class": "blind"}},
    {"names": "Side", "domain": "cover", "state": "closed", "attributes": {"device_class": "gate"}},
    {"names": "Lamp left", "domain": "light", "state": "off", "areas": "Hall"},
    {"names": "Lamp right", "domain": "light", "state": "off", "areas": "Hall"},
]


class FakeHome:
    allow_access = True

    def __init__(self):
        self.calls = []

    async def entities(self, name=None, area=None, domain=None):
        return [e for e in HOME if (not name or name.casefold() in e["names"].casefold())
                and (not area or area == e.get("areas")) and (not domain or domain == e["domain"])]

    async def call(self, tool, args):
        self.calls.append((tool, args))
        return {"data": {"success": [{"type": "entity", "name": args.get("name")}], "failed": []}}


def run(op, **args):
    home = FakeHome()
    try:
        asyncio.run(ops.run(home, op, args))
        return None, home.calls
    except HaError as e:
        return e.code, home.calls


@pytest.mark.parametrize("op,args", [
    ("turn_on_off", {"on": True, "name": "Garage"}),
    ("turn_on_off", {"on": True, "name": "Mystery"}),
    ("turn_on_off", {"on": False, "name": "Entrance"}),
    ("turn_on_off", {"on": False, "name": "Front door"}),
    ("turn_on_off", {"on": True, "name": "Water"}),
    ("turn_on_off", {"on": False, "area": "Hall", "domain": "lock"}),
    ("set_cover", {"position": 100, "name": "Garage"}),
    ("set_cover", {"position": 100, "area": "Yard"}),
])
def test_ordinary_operations_never_reach_what_opens_the_home(op, args):
    assert run(op, **args) == ("needs_operate_access", [])


def test_operate_access_moves_exactly_the_named_device():
    assert run("operate_access", name="Garage", action="open") == (
        None, [("HassTurnOn", {"name": "Garage", "domain": ["cover"]})])
    assert run("operate_access", name="Front door", action="unlock") == (
        None, [("HassTurnOff", {"name": "Front door", "domain": ["lock"]})])
    assert run("operate_access", name="Front door", action="lock") == (
        None, [("HassTurnOn", {"name": "Front door", "domain": ["lock"]})])


@pytest.mark.parametrize("args", [
    {"name": "Front door", "action": "open"}, {"name": "Garage", "action": "unlock"},
    {"name": "Blind", "action": "open"}, {"action": "open"}, {"name": "Garage"},
])
def test_operate_access_refuses_the_rest(args):
    error, calls = run("operate_access", **args)
    assert error == "bad_request" and calls == []


def test_ambiguous_names_do_nothing():
    assert run("turn_on_off", on=True, name="Lam") == ("ambiguous", [])
    assert run("turn_on_off", on=True, name="lamp")[0] is None  # the exact name wins


def test_unknown_operation_is_refused():
    assert run("call_service", name="Lamp") == ("unknown_operation", [])


def test_an_alias_cannot_lead_to_a_gate_with_the_same_main_name():
    assert run("set_cover", name="Porch light", position=100) == ("ambiguous", [])


def test_the_owner_can_forbid_access_in_the_home(monkeypatch):
    monkeypatch.setattr(FakeHome, "allow_access", False)
    assert run("operate_access", name="Garage", action="open") == ("access_off", [])


@pytest.mark.parametrize("args", [{"name": ["Lamp"]}, {"name": "Lamp", "domain": {"a": 1}}, {"name": "Lamp", "area": [1]}])
def test_only_text_gets_through(args):
    assert run("turn_on_off", on=True, **args) == ("bad_request", [])


def test_the_link_must_be_encrypted():
    from arrai_ha.link import check_server
    for url in ("http://ha-mcp.arrai.eu", "ws://ha-mcp.arrai.eu", "http://127.0.0.1.evil.example:1", ""):
        with pytest.raises(ValueError):
            check_server(url)


def test_a_cover_without_positions_can_still_open_and_close():
    target = {"name": "Blind", "domain": ["cover"]}
    assert run("set_cover", name="Blind", position=100) == (None, [("HassTurnOn", target)])
    assert run("set_cover", name="Blind", position=0) == (None, [("HassTurnOff", target)])
    assert run("set_cover", name="Blind", position=40) == (None, [("HassSetPosition", target | {"position": 40})])


class CardHome:
    allow_access = True

    def __init__(self, entities, climate=None):
        self._entities, self._climate = entities, climate or {}

    async def entities(self, **_):
        return self._entities

    async def climate_details(self):
        return self._climate


def card(entities, climate=None):
    return asyncio.run(ops.run(CardHome(entities, climate), "home_card", {}))


def test_the_card_gets_plain_numbers_and_only_what_it_draws():
    out = card([
        {"names": "Lamp, Reading light", "domain": "light", "state": "on", "areas": "Hall, Corridor",
         "attributes": {"brightness": "128", "effect_list": ["x"] * 50}},
        {"names": "AC", "domain": "climate", "state": "cool", "attributes": {"temperature": "21", "current_temperature": 23.46}},
        {"names": "Speed", "domain": "sensor", "state": "nan", "attributes": {"unit_of_measurement": "W", "temperature": "warm"}},
        {"names": "Shopping", "domain": "todo", "state": "3"},
    ], {"AC": {"min_temp": 16, "max_temp": 30, "target_temp_step": 0.5, "hvac_action": "idle"}})
    lamp, ac, speed = out["devices"]
    assert lamp.pop("id") and ac.pop("id") != speed.pop("id")
    assert lamp == {"name": "Lamp", "area": "Hall", "domain": "light", "state": "on", "brightness": 50}
    assert ac == {"name": "AC", "domain": "climate", "state": "cool", "temperature": 21, "current_temperature": 23.5,
                  "min": 16, "max": 30, "step": 0.5, "action": "idle"}
    assert speed == {"name": "Speed", "domain": "sensor", "state": "nan", "unit": "W"}
    assert out["access"] is True and out["at"].endswith("Z")


def test_the_card_marks_what_opens_the_home(monkeypatch):
    monkeypatch.setattr(CardHome, "allow_access", False)
    out = card(HOME)
    assert {d["name"] for d in out["devices"] if d.get("access")} == {"Garage", "Mystery", "Front door", "Water", "Side"}
    assert out["access"] is False


def test_an_identity_survives_a_new_state_and_tells_twins_apart():
    twins = [{"names": "Light", "domain": "light", "state": s, "areas": a} for s, a in
             (("on", "Hall"), ("off", "Hall"), ("on", "Bath"))]
    first, later, other = (d["id"] for d in card(twins)["devices"])
    assert first == later != other


def test_a_huge_home_loses_sensors_first():
    many = [{"names": f"S{i}", "domain": "sensor", "state": "1"} for i in range(300)]
    out = card(many + [{"names": "Lamp", "domain": "light", "state": "on"}])
    assert len(out["devices"]) == ops.CARD_LIMIT and out["left_out"] == 301 - ops.CARD_LIMIT
    assert out["devices"][0]["name"] == "Lamp"


@pytest.mark.parametrize("answer,expected", [
    ((200, [{"entity_id": "climate.a", "attributes": {"friendly_name": "AC", "min_temp": 16}},
            {"entity_id": "climate.b", "attributes": {"friendly_name": "Twin", "min_temp": 1}},
            {"entity_id": "climate.c", "attributes": {"friendly_name": "Twin", "min_temp": 2}},
            {"entity_id": "light.d", "attributes": {"friendly_name": "Lamp"}}]), {"AC"}),
    ((403, "no"), set()),
    (HaError("ha_unreachable", "gone"), set()),
])
def test_thermostat_limits_are_taken_only_from_an_unmistakable_name(answer, expected):
    from ha_http import HttpHome
    home = HttpHome(None, "http://ha", "t")

    async def request(method, path, body=None):
        if isinstance(answer, HaError):
            raise answer
        return answer

    home._request = request
    assert set(asyncio.run(home.climate_details())) == expected
