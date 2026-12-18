from collections import Counter
from datetime import date, datetime
from enum import Enum
from math import asin, cos, radians, sin, sqrt
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.attendance.domain.entities.supervisor_attendance_location import attendance_punch_locations
from app.audit.reporting import SortDirection


class AttendanceSort(str, Enum):
    TIME = "punched_at"
    OUTCOME = "outcome"
    ACCURACY = "accuracy_meters"
    LOCATION = "location_name"
    MOVEMENT = "distance_from_previous_meters"
    INDICATORS = "indicators"


def sort_attendance_entries(
    entries: list["AttendanceAuditEntry"], sort_by: AttendanceSort, direction: SortDirection,
) -> list["AttendanceAuditEntry"]:
    def value(entry: AttendanceAuditEntry):
        result = len(entry.indicators) if sort_by == AttendanceSort.INDICATORS else getattr(entry, sort_by.value)
        return result.casefold() if isinstance(result, str) else result

    stable = sorted(entries, key=lambda entry: entry.id)
    known = [entry for entry in stable if value(entry) is not None]
    missing = [entry for entry in stable if value(entry) is None]
    return sorted(known, key=value, reverse=direction == SortDirection.DESC) + missing


class AuditCompany(BaseModel):
    id: UUID
    company_code: str
    legal_name: str


class AttendanceIndicator(BaseModel):
    code: str
    level: Literal["info", "review"]
    message: str


class AttendanceAuditEntry(BaseModel):
    id: str
    work_date: date
    punched_at: datetime
    action: Literal["CLOCK_IN", "CLOCK_OUT"]
    outcome: Literal["RECORDED", "REJECTED"]
    record_status: str | None = None
    corrected_at: datetime | None = None
    latitude: float | None = None
    longitude: float | None = None
    accuracy_meters: float | None = None
    location_name: str | None = None
    client_channel: str | None = None
    rule_code: str | None = None
    reason: str | None = None
    repeated_coordinate_count: int = 0
    previous_event_id: str | None = None
    distance_from_previous_meters: float | None = None
    speed_from_previous_kmh: float | None = None
    indicators: list[AttendanceIndicator] = Field(default_factory=list)


class AttendanceAuditResult(BaseModel):
    company_id: UUID
    company_code: str
    employee_code: str
    employee_name: str
    from_date: date
    to_date: date
    recorded_count: int
    rejected_count: int
    review_count: int
    missing_gps_count: int
    entries: list[AttendanceAuditEntry]


def attributed_company(metadata: dict[str, Any], assignment_companies: set[UUID]) -> UUID | None:
    validation = metadata.get("geofence_validation")
    recorded_company = validation.get("company_id") if isinstance(validation, dict) else None
    if recorded_company is not None:
        try:
            company_id = UUID(str(recorded_company))
        except (ValueError, TypeError, AttributeError):
            return None
        return company_id if company_id in assignment_companies else None
    return next(iter(assignment_companies)) if len(assignment_companies) == 1 else None


def apply_location_evidence(
    entry: AttendanceAuditEntry,
    source_id: UUID,
    metadata: dict[str, Any],
) -> None:
    locations = attendance_punch_locations(
        attendance_id=source_id,
        employee_code="",
        employee_name="",
        work_date=entry.work_date,
        clock_in_at=entry.punched_at if entry.action == "CLOCK_IN" else None,
        clock_out_at=entry.punched_at if entry.action == "CLOCK_OUT" else None,
        punch_metadata={entry.action.lower(): metadata},
    )
    if locations:
        entry.latitude = locations[0].latitude
        entry.longitude = locations[0].longitude
        entry.accuracy_meters = locations[0].accuracy_meters
    validation = metadata.get("geofence_validation")
    if isinstance(validation, dict) and isinstance(validation.get("location_name"), str):
        entry.location_name = validation["location_name"]
    policy = metadata.get("clock_policy")
    if isinstance(policy, dict) and isinstance(policy.get("channel"), str):
        entry.client_channel = policy["channel"]


def _distance_meters(first: AttendanceAuditEntry, second: AttendanceAuditEntry) -> float:
    if first.latitude is None or first.longitude is None or second.latitude is None or second.longitude is None:
        raise ValueError("Both punches must have valid coordinates to calculate distance.")
    lat1, lat2 = radians(first.latitude), radians(second.latitude)
    dlat = lat2 - lat1
    dlon = radians(second.longitude - first.longitude)
    chord = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 6_371_000 * 2 * asin(sqrt(min(1, max(0, chord))))


def annotate_patterns(entries: list[AttendanceAuditEntry]) -> list[AttendanceAuditEntry]:
    ordered = sorted(entries, key=lambda entry: (entry.punched_at, entry.id))
    recorded = [entry for entry in ordered if entry.outcome == "RECORDED"]
    coordinate_counts = Counter(
        (round(entry.latitude, 6), round(entry.longitude, 6))
        for entry in recorded if entry.latitude is not None and entry.longitude is not None
    )
    previous: AttendanceAuditEntry | None = None
    for entry in ordered:
        if entry.outcome == "REJECTED":
            entry.indicators.append(AttendanceIndicator(
                code="PUNCH_REJECTED", level="review", message="The backend rejected this attempt; review its reason.",
            ))
        if entry.corrected_at is not None and entry.corrected_at != entry.punched_at:
            entry.indicators.append(AttendanceIndicator(
                code="TIME_CORRECTED", level="info",
                message="Attendance time was corrected. GPS remains associated with the original punch.",
            ))
        if entry.latitude is None or entry.longitude is None:
            entry.indicators.append(AttendanceIndicator(
                code="GPS_UNAVAILABLE", level="info", message="No valid stored GPS evidence is available.",
            ))
            continue
        if entry.accuracy_meters is None:
            entry.indicators.append(AttendanceIndicator(
                code="ACCURACY_UNAVAILABLE", level="info", message="GPS accuracy was not recorded.",
            ))
        elif entry.accuracy_meters > 100:
            entry.indicators.append(AttendanceIndicator(
                code="LOW_GPS_PRECISION", level="info", message="Reported GPS accuracy exceeds 100 metres.",
            ))
        if entry.outcome != "RECORDED":
            continue
        entry.repeated_coordinate_count = coordinate_counts[(round(entry.latitude, 6), round(entry.longitude, 6))]
        if entry.repeated_coordinate_count >= 3:
            entry.indicators.append(AttendanceIndicator(
                code="REPEATED_COORDINATES", level="info",
                message=f"These coordinates recur in {entry.repeated_coordinate_count} recorded punches in this period. "
                        "This is normal at a fixed workplace and is not proof of spoofing.",
            ))
        if previous is not None:
            distance = _distance_meters(previous, entry)
            seconds = (entry.punched_at - previous.punched_at).total_seconds()
            entry.previous_event_id = previous.id
            entry.distance_from_previous_meters = round(distance, 1)
            if seconds > 0:
                entry.speed_from_previous_kmh = round(distance / seconds * 3.6, 1)
                if previous.accuracy_meters is not None and entry.accuracy_meters is not None:
                    minimum_distance = max(0, distance - previous.accuracy_meters - entry.accuracy_meters)
                    if minimum_distance > 1000 and minimum_distance / seconds * 3.6 > 200:
                        entry.indicators.append(AttendanceIndicator(
                            code="HIGH_TRAVEL_SPEED", level="review",
                            message="Location change implies more than 200 km/h after allowing for reported GPS accuracy. "
                                    "Investigate timing, transport and GPS errors; this is not proof of spoofing.",
                        ))
        previous = entry
    return ordered
