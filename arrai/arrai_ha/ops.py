"""Everything Arrai can ask this home to do. There is no other way in.

The server names one of OPERATIONS; anything else is refused. Whatever opens
the home (locks, gates, garage and other doors, valves) is refused by every
operation except `operate_access`, for which Arrai asks the user every time.
That check runs here, inside the home, on the state Home Assistant reports.
"""

import hashlib
import os
from datetime import datetime, timezone

from .ha import HaError, HomeAssistant

ACCESS_DOMAINS = {"lock", "valve", "alarm_control_panel"}
ORDINARY_COVERS = {"awning", "blind", "curtain", "damper", "shade", "shutter", "window"}
# Things with a state but nothing to switch. A door sensor often has the same
# name as the lock beside it, and must not make that name ambiguous.
READ_ONLY = {"sensor", "binary_sensor", "weather", "sun", "person", "zone", "device_tracker", "calendar", "todo", "event"}
FULL_DETAIL_LIMIT = 60
# What the card of the home can draw; the rest (lists, scenes, people) is not a device in a room.
CARD_DOMAINS = {
    "light", "switch", "input_boolean", "fan", "climate", "humidifier", "water_heater", "media_player", "cover",
    "valve", "lock", "vacuum", "alarm_control_panel", "sensor", "binary_sensor",
}
CARD_LIMIT = 150


def is_access(entity: dict) -> bool:
    domain = entity.get("domain")
    if domain in ACCESS_DOMAINS:
        return True
    # A cover that does not say what it is may be a garage door: ask.
    device_class = (entity.get("attributes") or {}).get("device_class")
    return domain == "cover" and device_class not in ORDINARY_COVERS


def _names(entity: dict) -> list[str]:
    full = str(entity.get("names", "")).strip()
    return [full, *(n.strip() for n in full.split(", "))]


def _label(entity: dict) -> str:
    area = entity.get("areas")
    return f"{entity.get('names')} ({entity.get('domain')}{', ' + str(area) if area else ''})"


async def _one(ha: HomeAssistant, args: dict, domains: set[str] | None) -> dict:
    """Exactly one shared entity for the name, or an error that says why not."""
    name = str(args.get("name") or "").strip()
    if not name:
        raise HaError("bad_request", "name is required")
    found = await ha.entities(name=name, area=args.get("area"))
    wanted = {args["domain"]} if args.get("domain") else domains
    found = [e for e in found if (e.get("domain") in wanted if wanted else e.get("domain") not in READ_ONLY)]
    exact = [e for e in found if name.casefold() in (n.casefold() for n in _names(e))]
    found = exact or found
    if not found:
        raise HaError("no_such_device", f"No shared device called '{name}' that can do this")
    if len(found) > 1:
        options = "; ".join(_label(e) for e in found[:15])
        raise HaError("ambiguous", f"Several devices match '{name}': {options}")
    main_name = _names(found[0])[1]
    if main_name.casefold() != name.casefold():
        # The command goes out under the main name, so that is the name that has
        # to be unique: an alias can lead to a lamp whose main name a gate shares.
        return await _one(ha, args | {"name": main_name}, domains)
    return found[0]


async def _targets(ha: HomeAssistant, args: dict, domains: set[str] | None) -> dict:
    """Arguments naming the target for an intent. Never an access device."""
    if args.get("name"):
        entity = await _one(ha, args, domains)
        _refuse_access([entity])
        target = {"name": _names(entity)[1], "domain": [entity["domain"]]}
        if args.get("area"):
            target["area"] = args["area"]
        return target
    area = args.get("area")
    domain = args.get("domain") or (next(iter(domains)) if domains and len(domains) == 1 else None)
    if not area or not domain:
        raise HaError("bad_request", "Give a device name, or an area together with a domain")
    found = await ha.entities(area=area, domain=domain)
    if not found:
        raise HaError("no_such_device", f"No shared {domain} in '{area}'")
    _refuse_access(found)
    return {"area": area, "domain": [domain]}


def _refuse_access(entities: list[dict]) -> None:
    guarded = [_label(e) for e in entities if is_access(e)]
    if guarded:
        raise HaError(
            "needs_operate_access",
            "Use operate_access, one device at a time, for: " + "; ".join(guarded[:15])
            + ". (A blind or curtain listed here has no device class set in Home Assistant.)",
        )


def _number(args: dict, key: str, low: float, high: float):
    value = args.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise HaError("bad_request", f"{key} must be a number from {low:g} to {high:g}")
    return value


def _done(data: dict) -> dict:
    d = data.get("data") or {}
    out = {"done": [x.get("name") for x in d.get("success", []) if x.get("type") == "entity"]}
    if d.get("failed"):
        out["failed"] = [x.get("name") for x in d["failed"]]
    return out


async def get_state(ha: HomeAssistant, args: dict) -> dict:
    found = await ha.entities(name=args.get("name"), area=args.get("area"), domain=args.get("domain"))
    brief = len(found) > FULL_DETAIL_LIMIT
    devices = []
    for e in found:
        item = {"name": e.get("names"), "domain": e.get("domain"), "state": e.get("state")}
        if e.get("areas"):
            item["area"] = e["areas"]
        if not brief:
            item.update({k: v for k, v in (e.get("attributes") or {}).items() if v not in (None, "")})
        devices.append(item)
    out = {"count": len(devices), "devices": devices}
    if brief:
        out["note"] = "Details left out; ask again with a name, area or domain to get them."
    if not devices:
        out["note"] = "Nothing shared with Assist in Home Assistant matches."
    return out


def _access_allowed() -> bool:
    return os.getenv("ARRAI_ALLOW_ACCESS", "1") == "1"


def _numeric(value):
    """Home Assistant sends whole numbers as text and the others as numbers."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or abs(number) > 1e6:
        return None
    return int(number) if number.is_integer() else round(number, 1)


def _card_device(entity: dict, climate: dict[str, dict]) -> dict:
    domain, name = entity["domain"], _names(entity)[1]
    area = str(entity.get("areas") or "").split(", ")[0]
    a = entity.get("attributes") or {}
    brightness = _numeric(a.get("brightness"))
    more = climate.get(name, {}) if domain == "climate" else {}
    device = {
        # Assist addresses a device by these three, so together they are its identity.
        "id": hashlib.sha256("\0".join((domain, name, area)).encode()).hexdigest()[:12],
        "name": name[:255], "area": area[:255], "domain": domain,
        "state": str(entity.get("state"))[:60], "device_class": a.get("device_class"),
        "access": is_access(entity) or None,
        "temperature": _numeric(a.get("temperature")),
        "current_temperature": _numeric(a.get("current_temperature")),
        "min": _numeric(more.get("min_temp")), "max": _numeric(more.get("max_temp")),
        "step": _numeric(more.get("target_temp_step")), "action": more.get("hvac_action"),
        # `brightness_pct` is newer than the oldest Home Assistant we support.
        "brightness": _numeric(a.get("brightness_pct")) or (brightness and max(1, round(brightness / 2.55))),
        "position": _numeric(a.get("current_position")), "percentage": _numeric(a.get("percentage")),
        "humidity": _numeric(a.get("humidity")), "unit": str(a.get("unit_of_measurement") or "")[:20] or None,
    }
    return {k: v for k, v in device.items() if v not in (None, "")}


async def home_card(ha: HomeAssistant, args: dict) -> dict:
    """Every shared device as data for the card Arrai draws. Changes nothing."""
    found = [e for e in await ha.entities() if e.get("domain") in CARD_DOMAINS]
    found.sort(key=lambda e: e["domain"] in READ_ONLY)  # if some must go, let it be sensors
    shown = found[:CARD_LIMIT]
    climate = await ha.climate_details() if any(e["domain"] == "climate" for e in shown) else {}
    out = {
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "access": _access_allowed(),
        "devices": [_card_device(e, climate) for e in shown],
    }
    if len(found) > CARD_LIMIT:
        out["left_out"] = len(found) - CARD_LIMIT
    return out


async def turn_on_off(ha: HomeAssistant, args: dict) -> dict:
    if not isinstance(args.get("on"), bool):
        raise HaError("bad_request", "on must be true or false")
    target = await _targets(ha, args, None)
    if target["domain"] == ["cover"]:
        raise HaError("bad_request", "Use set_cover for blinds and curtains")
    return _done(await ha.call("HassTurnOn" if args["on"] else "HassTurnOff", target))


async def set_light(ha: HomeAssistant, args: dict) -> dict:
    target = await _targets(ha, args, {"light"})
    change = {}
    if args.get("brightness") is not None:
        change["brightness"] = int(_number(args, "brightness", 0, 100))
    if args.get("temperature") is not None:
        change["temperature"] = int(_number(args, "temperature", 1000, 10000))
    if args.get("color"):
        change["color"] = str(args["color"])
    if not change:
        raise HaError("bad_request", "Give brightness, color or temperature")
    return _done(await ha.call("HassLightSet", target | change))


async def set_temperature(ha: HomeAssistant, args: dict) -> dict:
    value = _number(args, "temperature", -30, 120)
    target = await _targets(ha, args, {"climate"})
    del target["domain"]  # this intent has no such argument
    return _done(await ha.call("HassClimateSetTemperature", target | {"temperature": value}))


async def set_cover(ha: HomeAssistant, args: dict) -> dict:
    target = await _targets(ha, args, {"cover"})
    if args.get("stop") is True:
        return _done(await ha.call("HassStopMoving", target))
    position = int(_number(args, "position", 0, 100))
    if position in (0, 100):  # the same thing, and also works for a cover that has no positions
        return _done(await ha.call("HassTurnOn" if position else "HassTurnOff", target))
    return _done(await ha.call("HassSetPosition", target | {"position": position}))


async def set_fan(ha: HomeAssistant, args: dict) -> dict:
    speed = int(_number(args, "speed", 0, 100))
    target = await _targets(ha, args, {"fan"})
    return _done(await ha.call("HassFanSetSpeed", target | {"percentage": speed}))


async def vacuum(ha: HomeAssistant, args: dict) -> dict:
    tool = {"start": "HassVacuumStart", "return": "HassVacuumReturnToBase"}.get(args.get("action"))
    if tool is None:
        raise HaError("bad_request", "action must be start or return")
    return _done(await ha.call(tool, await _targets(ha, args, {"vacuum"})))


async def operate_access(ha: HomeAssistant, args: dict) -> dict:
    """The one operation that opens things. Arrai confirms each call with the user."""
    action = args.get("action")
    entity = await _one(ha, args, {"lock", "valve", "cover"})
    domain = entity["domain"]
    if not is_access(entity):
        raise HaError("bad_request", f"{_label(entity)} is not a lock, gate, door or valve")
    # Assist's own wording: turning a lock ON locks it, a cover or valve ON opens it.
    on = {"lock": {"lock": True, "unlock": False}}.get(domain, {"open": True, "close": False}).get(action)
    if on is None:
        raise HaError("bad_request", f"{_label(entity)}: action must be "
                      + ("lock or unlock" if domain == "lock" else "open or close"))
    target = {"name": _names(entity)[1], "domain": [domain]}
    if args.get("area"):
        target["area"] = args["area"]
    return _done(await ha.call("HassTurnOn" if on else "HassTurnOff", target))


OPERATIONS = {
    f.__name__: f
    for f in (get_state, home_card, turn_on_off, set_light, set_temperature, set_cover, set_fan, vacuum, operate_access)
}


async def run(ha: HomeAssistant, op: str, args: dict) -> dict:
    handler = OPERATIONS.get(op) if isinstance(op, str) else None
    if handler is operate_access and not _access_allowed():
        raise HaError("access_off", "The owner switched off locks, gates and doors for Arrai in this home")
    if handler is None:
        raise HaError("unknown_operation", f"This version of the Arrai module cannot do '{op}'")
    for key in ("name", "area", "domain", "color", "action"):
        if not isinstance(args.get(key, ""), str):
            raise HaError("bad_request", f"{key} must be text")
    return await handler(ha, args)
