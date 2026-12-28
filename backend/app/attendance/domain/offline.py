import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

OFFLINE_LIFETIME = timedelta(hours=24)
CLOCK_TOLERANCE = timedelta(minutes=2)
OFFLINE_ACTIONS = (
    "clock_in", "clock_out",
    "first_break_out_at", "first_break_in_at",
    "meal_break_out_at", "meal_break_in_at",
    "second_break_out_at", "second_break_in_at",
    "ot_break_out_at", "ot_break_in_at",
)

OFFLINE_PUNCH_FIELDS = tuple(
    action if action.endswith("_at") else f"{action}_at" for action in OFFLINE_ACTIONS
)


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def event_message(payload_json: str) -> bytes:
    return ("magnus-offline-punch-v1\n" + payload_json).encode()


def parse_instant(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Offline timestamps must contain a timezone.")
    return result.astimezone(timezone.utc)


def validate_capture(payload: dict, permit: dict, received_at: datetime) -> None:
    captured_at = parse_instant(payload["captured_at"])
    if not parse_instant(permit["issued_at"]) <= captured_at < parse_instant(permit["expires_at"]):
        raise ValueError("The offline authorization was not valid at capture time.")
    if captured_at > received_at + CLOCK_TOLERANCE:
        raise ValueError("The offline punch is in the future.")
    gps_at = parse_instant(payload["gps_at"])
    if abs((captured_at - gps_at).total_seconds()) > 60:
        raise ValueError("The offline punch needs a fresh GPS reading.")
    for key in ("latitude", "longitude", "accuracy"):
        if not isinstance(payload.get(key), (int, float)) or not math.isfinite(payload[key]):
            raise ValueError("Offline GPS coordinates and accuracy must be finite numbers.")
    if not -90 <= payload["latitude"] <= 90 or not -180 <= payload["longitude"] <= 180:
        raise ValueError("Offline GPS coordinates are invalid.")
    if payload["accuracy"] <= 0:
        raise ValueError("Offline GPS accuracy must be positive.")
    if payload["action"] not in OFFLINE_ACTIONS:
        raise ValueError("Unknown offline attendance action.")
    if not isinstance(payload.get("sequence"), int) or payload["sequence"] < 1:
        raise ValueError("Offline event sequence must be positive.")


def capture_time_source(payload: dict, received_at: datetime) -> str | None:
    """What vouches for the capture time, or None when only the unverified phone clock does.

    Phones lose their own reference when the app restarts or the device sleeps, but prompt
    receipt lets the server clock confirm the time independently.
    """
    if payload.get("clock_trusted") is True:
        return "device"
    if abs(received_at - parse_instant(payload["captured_at"])) <= CLOCK_TOLERANCE:
        return "server_receipt"
    return None


@dataclass(frozen=True)
class EarlierPunch:
    """A punch the phone captured earlier under the same offline authorization."""

    action: str
    captured_at: datetime
    accepted: bool
    awaiting_review: bool


def snapshot_last_punch(permit: dict) -> datetime | None:
    last = permit.get("last_attendance") or {}
    punches = [parse_instant(last[field]) for field in OFFLINE_PUNCH_FIELDS if last.get(field)]
    return max(punches) if punches else None


def sequence_problem(
    previous_at: datetime | None,
    last_server_punch: datetime | None,
    permit: dict,
    earlier: Sequence[EarlierPunch],
) -> str | None:
    """Why a punch cannot be applied in order, or None when it can.

    The phone knows every punch up to its authorization plus its own captures, so only a
    newer server punch is a conflict. The phone's last attendance may be a day without
    punches, such as an absence, while the server's last punch is from an older day.
    """
    known_to_phone = earlier[-1].captured_at if earlier else snapshot_last_punch(permit)
    if previous_at != known_to_phone:
        return (
            "The attendance sequence is not ready for this punch. "
            "Approve any earlier offline punch for this employee first; "
            "if none remains, use the HR attendance correction process."
        )
    waiting = next((punch for punch in earlier if punch.awaiting_review), None)
    if waiting is not None:
        action = waiting.action.removesuffix("_at").replace("_", " ")
        return (
            f"Review this employee's earlier offline {action} "
            f"({_ph_text(waiting.captured_at)}) first, then approve this punch."
        )
    known_until = max(
        [parse_instant(permit["issued_at"]), *(punch.captured_at for punch in earlier if punch.accepted)]
    )
    if last_server_punch is not None and last_server_punch > known_until:
        return (
            f"Another punch was recorded at {_ph_text(last_server_punch)}, after this phone last synced. "
            "Check that punch, then use the HR attendance correction process if the times need changing."
        )
    return None


def _ph_text(value: datetime) -> str:
    return value.astimezone(ZoneInfo("Asia/Manila")).strftime("%b %d, %Y %I:%M %p")


def distance_meters(latitude: float, longitude: float, other_latitude: float, other_longitude: float) -> float:
    lat1, lat2 = math.radians(latitude), math.radians(other_latitude)
    dlat = lat2 - lat1
    dlon = math.radians(other_longitude - longitude)
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371008.8 * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0, 1 - a)))


def circle_contains(fence: dict, latitude: float, longitude: float, accuracy: float) -> bool:
    if fence["shape"] != "CIRCLE" or accuracy > fence["maximum_gps_accuracy_meters"]:
        return False
    radius = fence.get("radius_meters")
    if radius is None or radius <= 0 or fence.get("latitude") is None or fence.get("longitude") is None:
        return False
    return distance_meters(latitude, longitude, fence["latitude"], fence["longitude"]) + accuracy <= radius
