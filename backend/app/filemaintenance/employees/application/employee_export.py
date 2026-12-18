from collections.abc import Iterable, Sequence

from app.core.csv_export import export_csv


EMPLOYEE_EXPORT_FIELDS = (
    "employee_no", "first_name", "middle_name", "last_name", "suffix",
    "preferred_name", "birth_date", "gender_code", "personal_email",
    "mobile_no", "photo_reference", "record_status", "is_active",
)
PERSONAL_DETAILS_EXPORT_FIELDS = (
    "bank_account_no", "sss_no", "pagibig_no", "philhealth_no", "tin_no",
    "civil_status", "address_line_1", "address_line_2", "region",
    "province", "city_municipality", "barangay", "postal_code",
    "psgc_region_code", "psgc_province_code", "psgc_city_code", "psgc_barangay_code",
)


def employee_export_csv(rows: Iterable[Sequence[object]]) -> str:
    return export_csv(
        (*EMPLOYEE_EXPORT_FIELDS, *PERSONAL_DETAILS_EXPORT_FIELDS),
        ([None if value is None else str(value) for value in row] for row in rows),
    )
