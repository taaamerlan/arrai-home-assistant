"""The safety rule: nothing but operate_access may open the home."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "arrai"))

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
    monkeypatch.setenv("ARRAI_ALLOW_ACCESS", "0")
    assert run("operate_access", name="Garage", action="open") == ("access_off", [])


@pytest.mark.parametrize("args", [{"name": ["Lamp"]}, {"name": "Lamp", "domain": {"a": 1}}, {"name": "Lamp", "area": [1]}])
def test_only_text_gets_through(args):
    assert run("turn_on_off", on=True, **args) == ("bad_request", [])


def test_the_link_must_be_encrypted(monkeypatch):
    from arrai_ha.link import check_server
    monkeypatch.delenv("ARRAI_INSECURE", raising=False)
    for url in ("http://ha-mcp.arrai.eu", "ws://ha-mcp.arrai.eu", ""):
        with pytest.raises(SystemExit):
            check_server(url)
