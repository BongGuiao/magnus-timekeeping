# Magnus Timekeeping

## AUDITOR attendance-pattern review

**Dashboard > Auditor mode > Attendance Patterns** is a read-only web viewer backed by
`GET /attendance/audit/patterns`.
All company filtering, evidence parsing, summary counts and pattern detection
run in the backend. It uses existing attendance and rejected-punch records;
Elasticsearch, Kibana, Filebeat and a mobile rebuild are not required.

The API checks the current database AUDITOR role, not JWT role claims or
frontend visibility. It intersects active employee company assignments with
effective company-wide AUDITOR role assignments. Global AUDITOR roles remain
limited to the auditor's employment companies. Org-unit roles do not grant
company-wide audit access. HR_ADMIN/SYSTEM_ADMIN alone have no bypass.
Attendance Patterns automatically uses the auditor's latest active employee
company assignment (effective date, creation time, then ID order), and requires
AUDITOR authorization for that company. There is no company selector or accepted
company override; another authorized company is never substituted if the current
one is missing or unauthorized. The returned company code is shown read-only.
Historical evidence requires a matching stored geofence company or a unique
historical employment company; conflicting/ambiguous evidence is withheld.
Queries cover one employee and at most 90 inclusive past/current days, with
explicit errors above 500 attendance records or 500 rejected attempts.

GPS indicators are review aids, not proof of spoofing. High-speed warnings
require both accuracy values, over 1 km of accuracy-adjusted movement and over
200 km/h. Original timestamps anchor GPS travel comparisons; correction-only
times have no original GPS evidence. No attendance or payroll data is changed
or purged. General file-log viewing and 90-day archive cleanup are not part of
this viewer.

Deployment: run `backend/sql/20261218_auditor_attendance_patterns_role.sql` if
AUDITOR is not already configured, using the usual `psql -v ON_ERROR_STOP=1`
workflow. This only adds a role catalog entry; no schema migration is required.
An authorized administrator must then assign AUDITOR to the intended accounts
through each employee's **Roles** panel, with the intended company, effective
dates and no org-unit restriction. Review an existing inactive role before
enabling it; the setup SQL does not overwrite existing role configuration.
Deploy the updated source and rebuild/recreate only backend and frontend:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml build web frontend
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-deps web frontend
```

Do not add the optional observability overlay for this feature.

## AUDITOR monthly application analytics

**Dashboard > Auditor mode > Application Analytics** provides monthly counts, category breakdowns
and application/approval timelines. Categories cover OT/rest-day filings, OB,
attendance corrections, leave, emergency schedules, early-out incentives,
schedule uploads and invalid-attendance reviews. Payroll approvals are not
included. There is no company selector: both report and detail endpoints enforce
the same current AUDITOR/company scope described above. Filtering, aggregation
and pagination are backend-owned.

Both audit detail grids have sortable column headings and **Export CSV**.
The backend sorts before pagination; CSV exports include every matching row in
the selected order and automatic company scope, not only the current page.
Application exports retain the applied month/category/basis, employee/reviewer
filters and status drilldown; pending form edits are ignored. Full approval
timelines remain in **View history**. Attendance exports retain the existing
90-day/source limits and chronological GPS calculations regardless of display
order. CSV text is spreadsheet-formula protected, timestamps use Philippine
time, and download responses are not cached. Protect exported employee, GPS and
approval information as confidential. Sorting/export requires the matching
backend and frontend but no additional schema migration.

**By filing category** also has its own **Export CSV** for category totals,
including zero-count categories. It uses the applied report filters and the
same backend aggregation as the on-screen summary, independently of the
application list's status drilldown.

Application audit history has **no automatic expiry** under the current
implementation; it is not deleted after 90 days. The append-only event table
rejects updates/deletes/truncation. Full history begins when audit capture is
installed, and previously unrecorded actions cannot be reconstructed.

Select **AUDITOR** in the dashboard's **View as** selector when multiple roles
are assigned. Auditor-only accounts open the Auditor dashboard directly.
Audit tools are dashboard cards, not a top-navigation menu.

Before deploying the matching backend and frontend, back up the database and
apply `backend/sql/20261218_application_audit.sql` using the existing production
SQL workflow. For an untracked production database, run from the repository root
in the production Bash shell:

```bash
docker exec -i postgres_db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < backend/sql/20261218_application_audit.sql
```

Use the actual PostgreSQL container name if it differs. The guarded script can
be reapplied without deleting history. Alembic-managed databases can instead
upgrade through `e2a4c6e8f0b3`. Do not stamp an untracked database merely to run
this migration. Missing audit setup returns an explicit service error.
Then use the backend/frontend rebuild commands above. No mobile rebuild,
Elasticsearch, Kibana or Filebeat is required.

If both audit tools return **Not Found**, check the deployed backend, not just
the frontend. Gunicorn does not automatically reload mounted Python source:
rebuild/recreate `web` as above after updating it. A credential-free request to
`/attendance/audit/companies` must reach authentication (401/403), not return 404.
Missing application-audit schema instead produces an explicit 503 after
authentication. Do not change role assignments or reset the database to fix
missing routes.

The schema adds an append-only event table and transactional source-table
triggers. Future successful changes preserve whitelisted snapshots, verified
request actors when available, reasons and server timestamps; rollbacks leave
no audit events. System/offline changes may have no recorded actor. Historical
records are not backfilled with invented approver timestamps: missing evidence
is labelled explicitly, and `updated_at` is never treated as approval time.
Ambiguous company attribution and mixed-company schedule uploads are withheld.
Recorded status means the latest state within authorized company scope, not a
month-end snapshot. See manual section 1.2 for month and turnaround definitions.

Keep this business history separate from disposable technical logs. No automatic
90-day deletion is applied to application history. Database triggers prevent
ordinary updates/deletes, not tampering by a database owner or superuser.
Direct SQL text writes can capture changes without a request actor; use the
authenticated application workflows when actor attribution is required.

## Docker Compose environments

The base `docker-compose.yml` defines the shared services. Combine it with
exactly one environment overlay when starting the stack: the development
overlay provides the HTTP proxy, while the production overlay configures the
production runtime, HTTPS proxy, and certificates.

### Automatic absences

The automatic absence worker is disabled unless `AUTO_ABSENCE_ENABLED=true` is
set in the worker's environment. Every five minutes it checks today and
yesterday in Philippine time. It records an absence once an approved,
punch-required work schedule has started at least 60 minutes ago without a
valid clock-in. It skips rest days, nonworking holidays, schedule-credited
days, employees without an approved schedule, and days with approved leave or
official business, including partial-day approvals.

An approved clock-in updates the generated record and removes the absence;
an unapproved punch clears it only after approval. Later approved leave or
official business clears the generated record on the next check. Employees can
request corrections for both missing punches on generated absence records after
the shift ends. Existing punches cannot be overwritten. Cleared records are
retained for audit when they cannot be reused. The supervisor team dashboard
still requires both `attendance.read_team` and `leave.approve_team`; this
feature does not grant permissions.

The worker skips locked or finalized attendance, closed cutoffs, and employees
whose cutoff results have already been calculated. Review these cases with HR;
the worker does not recalculate payroll. A pending correction on a subsequently
cleared absence may need to be rejected by its reviewer.

Deploy the backend, frontend, Celery worker and beat before enabling the
worker. The following production Bash commands preview, then explicitly apply,
the requested backfill while the worker is disabled. Review the counts and
payroll state before running the second command; the preview rolls its changes
back. The backfill commits each employee-day independently, so a failed run may
be partially applied; inspect the errors and rerun it after fixing them. The
end date is the current Philippine date.

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T web \
  python -m app.tasks.automatic_absence_tasks --start 2026-11-24 --end "$(TZ=Asia/Manila date +%F)"
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T web \
  python -m app.tasks.automatic_absence_tasks --start 2026-11-24 --end "$(TZ=Asia/Manila date +%F)" --apply
```

After review, add `AUTO_ABSENCE_ENABLED=true` to the production environment
file and recreate the Celery worker and beat so the worker receives it.
Monitor worker logs for failures. The backfill uses currently active accounts
and currently active, approved assignments covering each date; it cannot
reconstruct missing or deactivated historical assignments.

### Regularization candidates

The HR Admin dashboard shows a compact **Regularization candidates** card when
active employees have a currently effective, active employment assignment whose
employment type is not `REGULAR` (case and surrounding whitespace are ignored)
and whose six-month date is at most 15 calendar days away or has passed. All
non-regular employment types are included, including contractual types; review
the list rather than assuming it establishes an employee's legal status. The
six-month date is six calendar months after the assignment's hire date, clamped
to the final day of the target month when necessary. Separated or inactive
employees and inactive, expired, or future assignments are excluded. Concurrent
assignments are shown separately with their company and org unit.

The card and reminder are hidden when there are no candidates. Expand the card
for employee, company, org unit, type, hire date, six-month date, and remaining
or overdue days. A candidate remains visible until the assignment becomes
`REGULAR` or otherwise ceases to be eligible. The screen does not change the
employee's employment type. Use **Refresh** after assignment changes.

Only users currently assigned the exact `HR_ADMIN` role can access the API;
the dashboard displays it in the HR Admin view. For each HR user, one in-app
reminder is created per Philippine calendar day when candidates exist and that
user opens or refreshes the dashboard. It remains visible until dismissed;
the list remains available after dismissal. A dashboard left open checks for a
new day within one minute and refreshes on window focus. There is no email,
push notification, or background delivery while the dashboard is closed.
Candidate and notification errors are shown rather than treated as an empty list.

Before deploying, back up the database and upgrade an Alembic-managed database
through revision `a9c3e5f7b1d2`, then deploy the matching backend and frontend.
The migration adds `hr.regularization_notifications` for per-user daily reminder
state; it does not change employee records. Coordinate deployments for manually
maintained databases rather than applying the fresh-install baseline.

### Monthly contributions and withholding tax

**Reports > Monthly Contributions and WTax** is restricted to users with a
current, company-wide `HR_ADMIN` role for their assigned company (or a global
`HR_ADMIN` role). Other roles, including system administrators without
`HR_ADMIN`, cannot access it. The server first resolves the signed-in user's
latest currently active employee company assignment in Philippine time; there
is no company selector or accepted company query parameter. No active
assignment or no matching HR Admin role results in an explicit access error.

Generate the report for a year and payment month. After generating, an optional
payroll-group filter lists only that company's groups. View all programs or
SSS, PhilHealth, Pag-IBIG and WTax separately, then print or export CSV.
Employee (EE) and employer (ER) shares are separate; ER is not deducted from
employee pay. Each agency view includes its corresponding employee identifier:
SSS number, PhilHealth number, Pag-IBIG MID number or TIN for WTax. All programs
shows all four. These come from current employee personal details, not a
historical payroll snapshot; missing identifiers show **Not recorded** without
changing contribution totals. Screen, print and CSV use the same columns.
Import identifier columns as Text when opening CSVs in a spreadsheet to
preserve leading zeros. Treat the screen and downloads as confidential payroll data.

The report sums saved `contribution_lines` and `withholding_tax` from current
`READY` payroll results whose cutoffs are locked, using each cutoff's
`pay_date`. It includes withholding from `PAID` off-cycle runs by actual
payment date, including off-cycle-only employees. Historical/inactive employees
remain included when they have eligible results. It does not recalculate rates,
use annual opening balances, include old calculations, or count draft/unlocked
payroll. Missing, invalid, duplicate or unreconciled contribution breakdowns
produce employee warnings and **Incomplete** contribution amounts/totals;
missing saved withholding likewise stays incomplete rather than becoming zero.

This is a payment-month payroll summary, not an agency filing form, an
applicable-month remittance ledger, or proof of remittance. No schema migration
is needed for this report on the current schema; deploy the updated backend and
frontend. It does not change payroll calculations or add remittance tracking.

### HR analytics

**Reports > HR Analytics**, the last item in Reports, contains five read-only
reports, plus a shortcut on the HR Admin dashboard. Its menu, workspace tab and
page are visible only in selected **HR_ADMIN** mode with an assigned HR_ADMIN role.
Switching mode clears the displayed report. Access uses the same server-enforced company-wide
`HR_ADMIN` check as monthly contributions. The company always comes from the
signed-in user's latest active employee assignment; client-supplied company or
payroll-group parameters are rejected. System-admin preview does not grant access.

Select the current or a previous month and generate a report:

| Report | Reporting basis and limitations |
| --- | --- |
| Headcount | Distinct employees with effective ACTIVE assignments at the as-of date; six reconstructed month-end points, organization mix, hires and separations. Overlaps count once, with the latest assignment supplying labels. Reconstructed history uses retained active assignment records, not immutable snapshots; profile disablement alone is not treated as separation. |
| Attendance Trends | Saved VALID records by work date through as-of, excluding merged sources. Multiple unmerged records on an employee-day are flagged and excluded from classifications; absence requires an explicit absence record. Missing saved lateness/undertime is incomplete, not zero. No scheduled-day absence rate is invented. |
| Overtime | Applications by work date; REST_DAY_WORK is separate from pure OT. Saved costs use current READY results from locked cutoffs by payment month. OT earning lines include the NIGHT_OT differential, but overlapping night hours are not counted twice. Currencies remain separate; this is not evidence of payment. |
| Payroll Readiness | Active cutoffs by payment month, using full cutoff periods. Includes assigned employees without saved calculations and employees already in saved results. Checks covering assignments/compensation, missing or HOLD time/payroll results, exceptions, stale calculations, attendance finalization and pending leave/OT/OB/corrections. This preflight does not replace payroll approval or recalculate schedules. |
| Data Completeness | Effective assignments/rates at as-of, current saved profile fields and all four government identifiers. Flags missing fields, overlapping rates/assignments and normalized within-company duplicate IDs. Does not verify government numbers or compare other companies; identifier values are not included in this report's exports. |

Attendance and application work dates without an unambiguous company assignment
are excluded. Historical/current record limitations are displayed on each report.
The as-of date is the earlier of today in Philippine time or month end.

Each report includes KPIs, accessible charts, sortable/searchable paginated detail
tables, summary/detail CSV exports and landscape print/save-PDF with confidentiality
marking. CSV and print include **all** detail rows, not just the current search/page.
Incomplete values stay explicit in exports. CSV rejects formula-like values; import
employee-number columns as Text to preserve formatting.

`GET /payroll/reports/analytics/{headcount|attendance|overtime|readiness|completeness}`
accepts `year`, `month` and optional `refresh=true`. Reports use bounded bulk reads
only when requested, with no polling, new scheduled jobs, or payroll recalculations.
Redis snapshots are company/report/month/date-scoped for 60 seconds; every request
revalidates access and company status before cache access. **Refresh saved data**
bypasses the cache. Cache outages are logged and identified on live-generated
reports; responses use `Cache-Control: no-store`.

No schema changes or migrations are required on the current schema. Deploy the
matching backend/frontend; existing data is not changed.

### Tardiness review preview

**Timekeeping → Tardiness Review** and `GET /attendance/tardiness-review` provide
a read-only preview for users with a currently active `HR_ADMIN` role. It screens the previous calendar month in
Philippine time, independently of payroll cutoffs. The result includes
employees with at least four distinct late work dates, their valid attendance
records, effective clock-ins, and dates with duplicate records or pending
correction requests. Merged source records are excluded; schedule-credited
days do not count as late, consistent with the attendance detail report.
The response must be treated as confidential.

This preview does not create cases, issue notices, block issuance, send
notifications, or run on a schedule. HR must review the underlying records;
the preview can change if attendance or corrections change. Scheduled
screening and the notice workflow are not yet implemented.

HR administrators can use **Timekeeping → Notice Templates**, or expand
**Notice templates** on the Tardiness Review page, to upload, preview, and
activate an HTML template for Tardiness or Return to Work.
Each upload creates a separate version, and activation only changes which
version is selected for that module. Uploading or activating a template does not create or
issue a notice. Only users with a current `HR_ADMIN` role can access the API.

Uploads must be UTF-8 `.html` or `.htm` files, at most 100,000 bytes. Templates
must contain `{{signature}}`; the HR head's signature is inserted at issuance,
not uploaded in the HTML. Available fields are `{{employee_name}}`,
`{{employee_no}}`, `{{employee_position}}`, `{{notice_date}}`,
`{{signatory_name}}`, `{{signatory_title}}`, and `{{signature}}`. Tardiness
templates can also use `{{period_start}}`, `{{period_end}}`, `{{late_dates}}`,
and `{{attendance_records}}`; the attendance-records field is intended for dated
arrival and scheduled-start details. Return-to-Work templates can instead use
`{{employee_address}}`, `{{salutation}}`, `{{last_attendance_date}}`,
`{{consecutive_absence_days}}`, `{{expected_return_date}}`, and
`{{signatory_contact}}`. Fields from another module are rejected.

The server strips scripts, styles, links, images, attributes, and other
unsupported HTML. Review the sanitized preview before activation; uploaded
formatting may differ from the original. The backend image must be rebuilt to
install the sanitizer listed in `requirements.txt`.

Formal notice issuance and the mobile notice inbox require matching backend,
mobile and database versions. Have HR or legal review return-to-work wording
before use. Review the migration chain and reconcile any manually created tables
before upgrading an existing deployment. For an existing untracked database, if
`attendance.notice_templates` is missing, the reviewable
[manual notice-template setup SQL](backend/sql/manual_create_notice_templates.sql)
creates only that table and its index. If the table already exists with the
original TARDINESS-only constraint, the
[manual return-to-work template SQL](backend/sql/manual_return_to_work_notice_templates.sql)
widens that constraint. Both refuse tracked or unexpected schemas. Back up first
and reconcile manually created notice tables with the migrations before using
Alembic; do not blindly stamp it.

If Official notices fails on an existing untracked database because the base
notice tables or `issued_notices.absence_alert_id` / `module` are missing,
back up and review the
[manual notice-schema repair SQL](backend/sql/20261201_issued_notice_automation.sql).
Run the entire script in a maintenance window after confirming that the selected
database is the one used by the API. It creates missing base notice tables,
absence-alert and per-user acknowledgement storage, adds the notice source/module columns and
constraints, and preserves existing notice snapshots and receipt timestamps.
It refuses Alembic-tracked databases, rolls back on errors, and does not stamp
the migration history, create push tables, seed templates, issue historical
notices, or enable automatic notices. Existing TARDINESS-only template module
constraints still use the separate return-to-work template script above.
Creating the attendance index may temporarily block attendance writes.
For example:

```sh
psql -v ON_ERROR_STOP=1 -h <host> -U <user> -d <database> -f backend/sql/20261201_issued_notice_automation.sql
```

### Leave computation matrix

Under Work Rules, **Leave Computation Matrix** stores company-specific ranges
of decimal worked hours and fixed leave hours. Both endpoints are inclusive
and ranges must not overlap. The matrix is configuration only: it is not used
by leave previews, approvals, balances, attendance, or payroll. Company-wide
`leave.manage` access is required. Changes do not affect historical leave.
The page automatically uses the logged-in employee's latest active company
assignment (latest effective date, then creation time). If there is no active
assignment or permission for that company, it displays an error.
Tracked databases require the migration through `a2c4e6f8b0d1`; for untracked
databases, review and run
[the manual matrix SQL](backend/sql/manual_leave_computation_matrices.sql)
after taking a backup. Do not blindly stamp an untracked database.

### Consecutive absence alerts

When enabled, a Celery task checks for current streaks every five minutes,
including streaks already present at deployment. It alerts eight elapsed hours
after the third recorded absent workday's scheduled shift starts, regardless of
the scheduled shift end. Rest days and nonworking
holidays are skipped; approved leave, approved official business, attendance,
and unknown evidence interrupt screening. Missing schedules, duplicate
conflicting records, and missing attendance are not treated as absences.

The employee, their currently assigned supervisor and organizational-unit
manager, and HR administrators with a current company-wide role for the
employee's company (or a global role) can see an in-app alert. Dismissal is
per user. Alerts are marked resolved when an underlying absence is corrected,
voided, or removed. Ambiguous records that still include an absence do not
silently resolve an alert. Dashboard roles show a consecutive absence alerts
summary that opens a review panel below the overview.
A zero count means there are no visible alerts; it does not indicate whether
the feature is enabled. The alerts
are informational, not formal return-to-work notices, and do not send email.
The mobile app must be rebuilt and distributed to receive this feature.

Optional mobile push alerts use the Expo Push Service, Apple Push Notification
service and Firebase Cloud Messaging. Their lock-screen text is generic; open
the app to see details. A device must have granted notification permission and
have an unexpired signed-in session. Existing unresolved alerts are queued when
an eligible device registers; dismissals and current permissions are checked
again before sending. Signing out unregisters the device when online. If it
cannot reach the server, generic notifications may continue until the session
expires; messages are kept by providers for at most one hour. Push delivery is
not guaranteed. Expo receipt errors and retries appear in the worker logs.

The feature is off by default. Before enabling it, back up and review the
database, deploy the matching backend, worker, web frontend and mobile builds,
and apply the schema in a maintenance window. For Alembic-tracked databases,
review the migration chain through `e4f6a8b0c2d4`, including the
notice workflow dependencies above, and reconcile any manually created tables
before upgrading. For an untracked database, the reviewable
[manual absence-alert SQL](backend/sql/manual_absence_streak_alerts.sql), followed
by [manual push SQL](backend/sql/manual_absence_push_notifications.sql), creates
the alert and push tables and indexes. Each refuses tracked or unexpected
schemas. If the alert script was already applied, review the existing schema
and apply only the push script. Do not apply both migration paths. Creating the attendance index can lock writes
while it is built.

Set `ABSENCE_STREAK_ALERTS_ENABLED=true` in the backend environment and
recreate `web`, `celery_worker`, and `celery_beat` so they load it. Keep the
flag disabled until the schema and all matching backend services are deployed.
Check the worker logs for screening failures and verify alerts on test accounts
before relying on them.

For push, also configure the Expo project with valid APNs credentials for iOS
and FCM v1 credentials for Android, build and distribute the new mobile app,
then set `ABSENCE_STREAK_PUSH_ENABLED=true` and recreate `web`, `celery_worker`
and `celery_beat`. Both feature flags default to false. If Expo enhanced push
security is enabled, supply `EXPO_PUSH_ACCESS_TOKEN` through the server's secure
environment; never commit it. Verify delivery on a physical iOS and Android
device, including sign-out and revoked permissions. A successful Expo ticket
means only that Expo accepted the message, not that the phone displayed it.

For a new database, apply the migrations before starting the application as
described in [Database migrations](#database-migrations). Do not apply the
fresh-install baseline to an existing database.

```powershell
# Development: HTTP on http://localhost
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

```

Use the same pair of `-f` options with `docker compose down` to stop that
environment.

### Employee personal and government information

The Add/Edit Employee form includes optional bank account, SSS, Pag-IBIG,
PhilHealth and TIN numbers, a structured complete address, and civil status.
These are stored separately in `hr.employee_personal_details`, not in the
existing employee record. Only users with `employees.manage` can read or
write them; general employee list/detail responses do not include these fields.
Numbers are text, preserving leading zeroes. Form edits can intentionally
replace or clear these values. Employee creation/update and personal-details
saving run in the same transaction.

The employee address form uses the same PSGC Region, Province, City/Municipality
and Barangay dropdowns as Locations. Existing free-text addresses remain
visible and unchanged until a new region or other address value is selected.
Changing a parent selection clears its dependent selections. The dropdowns
require the PSGC reference service; errors are shown without removing saved text.
CSV address imports remain text-only and do not assign PSGC codes.

Apply `backend/sql/20261112_create_employee_personal_details.sql` to an existing
database before using the feature. It is additive and safe to rerun: it does
not update existing employee rows. For Alembic-managed databases, revision
`d0e1f2a3b4c5` provides the same table; use the normal migration procedure above.
Do not run the fresh-install Alembic baseline on an existing unversioned database.
After that table exists, apply `backend/sql/20261112_add_employee_psgc_address.sql`.
This additive migration preserves existing addresses and can be rerun. The
corresponding Alembic revision is `e1f2a3b4c5d6`.

For the local development containers, run from the project root in PowerShell:

```powershell
Get-Content .\backend\sql\20261112_create_employee_personal_details.sql | docker compose -f docker-compose.yml -f docker-compose.dev.yml exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1'
if ($LASTEXITCODE -eq 0) {
    Get-Content .\backend\sql\20261112_add_employee_psgc_address.sql | docker compose -f docker-compose.yml -f docker-compose.dev.yml exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1'
    if ($LASTEXITCODE -eq 0) {
        docker compose -f docker-compose.yml -f docker-compose.dev.yml restart web
    }
}
```

On the Employees page, **Import personal information** provides a CSV template,
preview and confirmation. The template includes the earliest saved personal-details
record (ordered by creation time and employee ID); it contains employee information
and should be handled securely. If no record exists, it uses an example row instead;
replace every `EXAMPLE_` value or remove the row before uploading. Values that could
be interpreted as spreadsheet formulas cause the download to fail with an error.
The uploader matches existing `employee_no` values and fills
only empty personal-details fields. Blank cells do nothing; conflicting fields
are reported and preserved, while other empty fields in the row may be filled.
Existing employee profiles are never changed by this uploader. Unknown or
duplicate employee numbers reject the entire upload. Maximum: 5 MB / 500 rows.
All columns except `employee_no` are optional; civil status accepts `SINGLE`,
`MARRIED`, `WIDOWED`, `SEPARATED`, `DIVORCED`, or `OTHER`. Format identifier cells
as text in spreadsheet software. Imports recheck saved values at confirmation
and serialize with concurrent imports/form saves before filling fields.

Focused checks:

```powershell
docker exec -w /app/backend app_backend python -m unittest tests.test_employee_personal_details -q
docker exec app_frontend node --test tests/employeePersonalDetails.test.cjs
```

Database-backed tests additionally require `EMPLOYEE_DETAILS_TEST_DATABASE_NAME`
to name an existing, disposable `employee_details_test_*` database accessible with
the configured database credentials. They create the employee/details tables,
verify the SQL migration can be rerun, and roll back all fixture employee data.

### Celery dependency compatibility

Keep the Celery, Kombu, and Redis Python client pins in `requirements.txt`
together. Celery 5.3.6 permits newer Kombu releases whose Redis transport is
incompatible with the pinned Redis 5.0.1 client. Kombu is pinned to 5.3.7 to
prevent workers from crash-looping with `kombu.exceptions.VersionMismatch`.
The Python client version is separate from the Redis server image.

After changing these dependencies, rebuild the backend services using the same
environment overlay as the running stack:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build web celery_worker celery_beat
docker exec -w /app/backend celery_worker celery -A celery_app:app inspect ping --timeout 10
```

### Uploading leave entitlements

In an employee's Entitlements tab, users with `leave.manage` can delete an
entitlement after confirmation. Deletion is blocked when that employee and
leave type have any application overlapping the entitlement year, any ledger
entry dated in that year, or a nonzero used, reserved, expired, or converted
balance. This preserves leave activity and history.

Users with `leave.manage` can download a CSV template and upload balances from
either the Entitlements tab of an employee record or the Employee Entitlements
page. A file can include multiple employees, including employees other than the
one currently open. Save it as UTF-8 or Excel CSV; format employee numbers as
text in Excel so leading zeroes are preserved.

Each row requires an employee number, leave code, entitlement year (1900-2200),
and all nine balance amounts. Enter `0` rather than leaving an amount blank.
The columns are:

```csv
employee_no,leave_code,entitlement_year,opening_balance,granted,accrued,carryover,adjustment,used,reserved,expired,converted
0001,VL,2026,0,12,0,0,0,1,0,0,0
E002,SL,2026,0,5,0,0,0,0,0,0,0
```

The employee numbers and leave codes above are examples and must match records
in the system. Amounts use the unit configured for each employee's leave type:
days, hours, or minutes (one day is eight hours). Minute values must be whole;
day and hour values are rounded to the nearest minute. Only opening balance
and adjustment can be negative. Available balance is calculated automatically.

Check the file and review the create/update preview before applying it.
Matching employee, leave type, and year records are **replaced with the
supplied amounts**, including used and reserved balances. This does not change
existing leave ledger entries. Employees must have an active employment
assignment and satisfy the same company, active leave type, and service
eligibility rules as a manual entitlement. A file is limited to 1 MB and 1,000
rows; any error rejects the entire file. If an existing balance changes after
the preview, check the file again before applying it. If an entitlement already
uses an older leave-type record with the same code and year, resolve that
record first; the upload will not silently create a duplicate.

The optional PostgreSQL upload tests require `ENTITLEMENT_UPLOAD_TEST_DATABASE_URL`
to point to an **empty, disposable** database named `entitlement_upload_test_*`.
They create and remove test schemas and must never target the application database.
HTTP endpoint tests also require the optional `httpx` test dependency.

### Database migrations

Alembic migrations run as an explicit deployment step; the API does not create
or alter tables during startup. For a new database, apply the initial schema
and seed catalog before starting the application:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --build --rm web alembic -c alembic.ini upgrade head
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

This creates the current model schema, the initial system roles and
role-permission grants, company setup types, payroll parameter defaults, and
one `XYZ Company` record. Seed inserts use `ON CONFLICT DO NOTHING`, so they
do not overwrite existing company, role, permission, or grant records.

For production, build the release image, run the migration explicitly, then
start the release:

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml build web
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm web alembic -c alembic.ini upgrade head
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

Always take a database backup before a production migration. The initial
baseline is for a new, empty database and must not be run against an existing
production database. Existing installations need a separately reviewed
baseline for their current schema and seed state before Alembic is used there.
Do not run the initial `upgrade head` or blindly use `alembic stamp head`
against an existing installation; stamping records a revision but does not
apply or verify its changes.

For the organization-approval routing migration, stop **all application
writers** (API instances, workers, scheduled jobs, and integrations) before
running the migration. Start only the matching new application version after
the migration completes; do not run old and new writers together. An old
writer running after the backfill can create a pending request without a
routing record, which the new application deliberately refuses to approve.
Back up the database first. The migration cannot be downgraded after
organization-assigned or unresolved routes have been recorded.

For an existing installation **without Alembic tracking**, review
[manual_org_unit_approval_routes.sql](backend/sql/manual_org_unit_approval_routes.sql)
against its actual baseline before authorizing execution. This transactional
script applies only revision `f4a6b8c0d2e4`, adds the schedule-row company snapshot,
and preserves existing request routing as `LEGACY`. It does not create or stamp
Alembic state, assign org-unit approvers to old requests, or reconcile earlier
schema differences. It refuses tracked databases, missing prerequisite tables
(including the prior attendance merge-audit tables), and existing or partially
installed routing schema. Run with `psql`'s `ON_ERROR_STOP=1` only after a backup
and stopping every writer as described above; a lock timeout aborts the upgrade
rather than waiting indefinitely. Restart only the matching release after
commit. Do not remove the routing schema after new routes have been recorded.

For an untracked installation, also review
[manual_revoke_supervisor_approval_permissions.sql](backend/sql/manual_revoke_supervisor_approval_permissions.sql)
and apply it after the routing script, while writers remain stopped. It mirrors
revision `a7b9c1d3e5f7`: the SUPERVISOR role alone no longer grants team approval
permissions; active org-unit managers receive them through the application.
Neither manual script should be applied to an Alembic-managed installation.

For each schema change, update the SQLAlchemy model, generate and review a
revision, and then apply it:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm web alembic -c alembic.ini revision --autogenerate -m "describe schema change"
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm web alembic -c alembic.ini upgrade head
```

Autogenerated revisions must be reviewed and adjusted for data migrations,
custom PostgreSQL objects, and any destructive operation before deployment.
Do not delete the PostgreSQL Docker volume when applying migrations.

### Attendance concurrency checks

Clock-in/out and break punches serialize changes for the same account using a
PostgreSQL row lock; different employees do not share that lock. An overlapping
clock request is rejected if another request closed the shift while it was
waiting, instead of accidentally starting a new shift. This is not a general
idempotency guarantee for later retries; clients should refresh attendance after
an uncertain response before resubmitting.

Attendance face extraction runs outside the API event loop, with at most one
extraction per API worker. Excess requests wait rather than starting an
unbounded number of CPU-heavy jobs. Punch dashboard-refresh publishing also
runs outside the event loop. Attendance is committed before the refresh/audit
steps; a dashboard refresh is not proof of persistence.

Run the focused checks with the existing backend container:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec -T web python -m unittest backend.tests.test_attendance_concurrency backend.tests.test_punch_use_cases backend.tests.test_early_clock_in backend.tests.test_flexible_break_rules backend.tests.test_face_matching_rules -q
```

Database concurrency tests are skipped unless
`ATTENDANCE_LOAD_TEST_DATABASE_URL` points to a separately migrated, disposable
PostGIS database named `attendance_load_test_*`. Never use the application or
production database. These tests create synthetic fixtures and a temporary
delay trigger for an overlapping-insert test, then clean them up. They verify
100 simultaneous mixed punches (50 in, 50 out), committed record counts, and
overlapping punches for one account. Image extraction is stubbed; face matching,
attendance rules, SQLAlchemy sessions, and PostgreSQL writes are real.

These are persistence/concurrency checks, not a production capacity guarantee.
Before rollout, load-test the complete HTTP endpoint with representative images,
enrollment counts, geofences, device proofs, network conditions, and production
hardware. Include upload, face-processing, queue, and audit latency; a successful
database-only test does not measure those stages.

### Production deployment

The production overlay builds the frontend as static assets served by Nginx,
removes application source-code bind mounts, keeps PostgreSQL and Redis
unpublished, waits for those services to become healthy, and disables the
development Elasticsearch logging stack by default. The `static` directory
remains mounted for employee face images. Protect it and the `.env` file on
the production host, and back up the database and uploaded files regularly.

On the production host, configure `.env` with unique production credentials
and application settings. Do not commit this file. Ensure DNS for
`mbsione.com` and `www.mbsione.com` points to the host and that inbound ports
80 and 443 are allowed. The TLS-enabled Nginx configuration requires a
certificate to exist before the stack can start; issue the initial
Let's Encrypt certificate using the HTTP-01 webroot challenge before starting
the production stack. The Certbot service renews existing certificates; it
does not issue the first one.

For a new, empty production database, apply the initial migration before
starting the application. Do not run this baseline against an existing
production database; establish its baseline separately as described above.

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --build --rm web alembic -c alembic.ini upgrade head
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
```

Use the same Compose files and order to view logs or stop the stack:

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f
docker compose -f docker-compose.yml -f docker-compose.prod.yml down
```

Elasticsearch, Kibana, and Filebeat are excluded by default in production
because the base configuration is intended for development. Do not enable the
`observability` profile in production until Elasticsearch authentication,
network access, and log collection have been configured securely. Back up the
database before applying reviewed migrations.

For secured, opt-in location logging with automatic 90-day Elasticsearch
retention, follow [production observability activation](observability/README.md#secure-production-activation-location-logs-90-days).
Use its additional Compose overlay; the plain profile is still development-only.

Face-enrollment resets have a PostgreSQL audit trail independent of that logging
stack. Before deploying the reset feature, apply
[`backend/sql/20261113_add_face_enrollment_reset_audit.sql`](backend/sql/20261113_add_face_enrollment_reset_audit.sql)
to the application's database, or use Alembic revision `f2a3b4c5d6e7` on an
already correctly tracked installation. The reset and its audit commit together;
an unavailable audit table blocks the reset. Then apply
[`backend/sql/20261113_add_face_enrollment_similarity_overrides.sql`](backend/sql/20261113_add_face_enrollment_similarity_overrides.sql)
(Alembic `f3a4b5c6d7e8`) for HR-approved similar-face enrollments. Enrollment
flags a possible duplicate identity at `FACE_ENROLLMENT_CONFLICT_THRESHOLD`
(default `0.3`), separate from the attendance acceptance distance
(`FACE_MATCH_THRESHOLD`, default `0.5`). Face punches compare only the active
enrolled samples belonging to the employee linked to the authenticated user. See the
[face enrollment correction guide](frontend/README.md#reviewing-and-correcting-face-enrollment)
for deployment prerequisites, retained audit history, and inspection queries.

### Local holiday date scopes

Apply `backend/sql/20261027_add_local_holiday_geographic_scope.sql` before
deploying this change. A calendar is a shared company/year container; enter
each holiday date once. When a date is assigned type `LOCAL`, select its
applicable region and province in the location modal. For NCR, select one of
the four districts (1st through 4th) instead; assign each NCR location its
district in Location maintenance. No city-to-district mapping is assumed.
For installations managed with manual SQL, apply
`backend/sql/20261119_add_local_holiday_municipality_lists.sql`. For an
Alembic-managed installation, apply revision `b5e7f9a1c3d5` instead. Use only
one of these paths for the same database.
Leave the include list empty to cover **all municipalities in the selected
province or NCR district**, or select multiple municipalities to limit it.
Select any municipalities to exclude; exclusions take precedence over inclusions.
For NCR, the municipality list shows all NCR cities, so select only cities in
the chosen district. Existing single-municipality dates retain their scope and
are shown in the include list when edited. Other holiday types remain nationwide.
An exclusion affects only its own holiday record; another applicable holiday on
the same date can still apply. When exclusions are configured, an employee's
primary location must have the municipality code (or name for a name-only
legacy selection) needed to evaluate them; otherwise the local holiday does not
apply.

Employees may be assigned multiple locations where they can punch. Set one of
those as the assignment's primary work location; local holiday eligibility
uses that primary location, not the location where the employee punched.
Choose the primary location in the assignment form or provide
`primary_location_code` in an employment-assignment CSV (it must also appear in
`location_codes`). If omitted from a CSV, the first location remains the
backward-compatible default. Existing attendance records are not automatically
reclassified; the new primary-location rule applies when attendance day types
are determined going forward. Municipality changes also do not automatically
reclassify existing attendance or recalculate saved payroll results. Reports
and cutoff calculations that resolve a date without a punch use the current
holiday scope.

Declared local holidays are non-working days for attendance and absence
calculations. If worked, their minutes are classified as special-day work and
paid using the payroll group's `SPECIAL_DAY` earning rule; overtime uses
`SPECIAL_DAY_OT`. These are configurable full-rate multipliers per payroll
group (for example, `1.30` means 130% of the base rate). Confirm the applicable
rates in Earning Multipliers for every production payroll group.

### Regular holiday pay attendance rule

Apply `backend/sql/20261101_holiday_pay_attendance_rule.sql` (Alembic revision
`e1b2c3d4f5a6`) before deploying this change. An employee who does not work on
a regular (`RH`) or double (`DBL`) holiday is paid for it only when present, on
paid leave, on approved official business, or schedule-credited on the workday
immediately before the holiday. Rest days and other non-working days are
skipped when locating that workday (up to 14 days), and work performed on a
skipped day, such as the first of two successive regular holidays, counts as
presence. Days that have not happened yet, or fall before the employee's
employment, never disqualify.

Set the rule per company in **Company Parameters → Regular holiday pay
attendance**: `BEFORE_ONLY` (default, the DOLE rule) or `BEFORE_AND_AFTER`
(company policy or CBA that also requires the following workday). Recalculate
open cutoffs after changing it.

Daily- and hourly-rated groups are paid unworked holidays through the
`UNWORKED_HOLIDAY` (default `1.00`) and `UNWORKED_DOUBLE_HOLIDAY` (default
`2.00`) earning rules, crediting the payroll group's standard minutes per day.
The migration seeds both rules for every payroll group that already has earning
rules; configure them for new groups. Monthly-rated salaries already include
unworked holidays, so a disqualified holiday is instead deducted through
`UNPAID_TIME_DEDUCTION`. Cutoff results expose `unworked_holiday_minutes`,
`unworked_double_holiday_minutes`, and `disqualified_holiday_minutes`.

## Statutory contribution and tax schedules

Before deploying the program-specific schedule calculations, apply
`backend/sql/20261021_add_program_specific_statutory_calculation_fields.sql`.
New withholding-tax schedules use taxable pay for each payroll period; for a
semi-monthly schedule, the semi-monthly tax brackets are applied on every
calculated cutoff without requiring a second cutoff record to exist first.
Legacy schedules retain annual year-to-date calculation. Pag-IBIG brackets use
monthly basic salary rates and separate employee/employer monthly caps. Verify
all bracket values against the applicable official source before activating a
schedule.
Existing Pag-IBIG brackets do not receive assumed caps during migration; create
and activate a draft with the verified caps before using the new calculation.

The Alembic seed creates the SSS schedule published as effective January 2025
(SSS Circular No. 2024-006) as a DRAFT and inserts its 61 brackets only when
they are absent. It never replaces existing brackets; if an existing draft
does not match the official table, the migration fails rather than altering
the data. Review the schedule in Payroll → Statutory Setup and verify it
against the official SSS source before activation. The official page may
publish a newer schedule; this seed does not claim to represent 2026 rates.
The current payroll schema stores combined employee/employer SSS amounts
(including MPF) and the employer EC amount; it does not report separate SS
and MPF subtotals. PhilHealth and Pag-IBIG bracket tables are not seeded until
their official datasets are provided and verified.

The Alembic seed also creates the semi-monthly withholding-tax schedule
effective 2026-01-01 as a DRAFT using the six bands and rates listed at
[MPM's BIR tax table](https://mpm.ph/bir-tax-table/). It must be reviewed
against the applicable BIR issuance before activation. The bracket amounts
are per semi-monthly payroll period; the schedule uses the repository's
₱90,000 annual shared exemption for qualifying 13th-month and other benefits.

`backend/sql/manual_seed_sss_2025_contribution_table.sql` remains available
for manually creating or completing that same DRAFT schedule in installations
that are not yet using the Alembic seed revision.

The optional year-end WTAX reconciliation is controlled from Payroll → 
Statutory Setup → Company Parameters for the selected company. It defaults to off.
When enabled, the final active December cutoff calculates annual liability
using the active semi-monthly table at 24 periods per year, then compares that
amount with year-to-date withholding. A positive difference is withheld; a
negative difference is returned as a refund. Recalculate prior payroll cutoffs
before the final December cutoff so the year-to-date figures include all
earlier payroll results. Apply
`backend/sql/20261021_create_payroll_system_parameters.sql` before deploying
this feature.

Payroll → Statutory Setup provides a company-specific statutory contribution
deduction timing alongside the SSS, PhilHealth, and Pag-IBIG schedules.
For semimonthly payroll with "Every payroll cutoff", First Half selects each
program's bracket using half-month compensation and saves the full bracket
result (base times rate plus fixed amounts). Monthly-rated employees use
monthly base salary / 2; daily-rated employees use daily base rate times the
payroll group's annual divisor / 24. Second Half selects the bracket using
monthly compensation (monthly base salary, or daily base rate times the annual
divisor / 12), then subtracts the latest current READY First Half contribution
for that employee in the same payroll group whose cutoff ends before the
Second Half cutoff starts. This follows the explicit First Half/Second Half
designation even across calendar months; the latest eligible First Half is
used rather than summing older cutoffs. Employee and
employer shares are reconciled separately. First Half ignores earlier amounts
without deleting historical payroll; if no READY First Half contribution exists,
Second Half subtracts zero and charges the full monthly amount.

"Final cutoff of each month only" charges zero on First Half and the full monthly
bracket result on Second Half, without subtracting prior contributions. The
cutoff's explicit First Half/Second Half designation controls these rules;
missing designations place payroll on HOLD. Other payroll frequencies retain
their frequency-based allocation for every-cutoff timing.

Pag-IBIG retains its salary-times-rate calculation and configured monthly caps.
The cap applies to the First Half bracket result too, so reaching the monthly
cap in First Half can leave zero for Second Half. Absences do not change the
salary basis. Deductions exceeding available cash pay still place payroll on
HOLD, as do saved First Half contributions exceeding the new monthly total.
Recalculate First Half before Second Half after changing compensation,
brackets, or timing; saved later payroll results are not automatically updated.
Existing companies default to every cutoff.

Taxable one-time bonus types can separately use either pay-period withholding
or year-end settlement. Year-end-settled bonuses remain part of payroll taxable
income and year-to-date taxable totals, but their withholding is deferred until
the final December reconciliation. This option requires the year-end WTAX
setting enabled and a semi-monthly tax schedule; otherwise payroll holds when
such a bonus is present. Existing benefit types default to withholding in the
pay period. Apply
`backend/sql/20261021_add_bonus_tax_withholding_timing.sql` before deploying
this option.

Per-cutoff employee benefits can be imported from the benefits page using a CSV
template. Each row identifies an employee by employee number and an active
benefit type by code, with amount and optional notes. The upload is atomic:
unknown employees, benefit types, duplicate rows, or invalid amounts reject
the whole file. Matching existing employee/type entries are updated, and
missing entries are created. Recalculate payroll for the cutoff after import.

13th-month pay can be enabled in Payroll → Statutory Setup → Company Parameters for the selected
company. Its
separate calculation run uses current READY payroll results for the selected
tax year and computes eligible regular/basic and paid-leave earnings divided
by 12. It includes employees with year earnings even if they are no longer
active. Lates, undertime, and unpaid absences reduce the benefit only when
they already reduce the recorded basic earnings. Overtime, night differential,
allowances, reimbursements, and other benefit lines are excluded from the
calculation base. The taxable portion is the amount exceeding the remaining
shared benefit exemption on the active tax schedule; the recommended setting
is ₱90,000 for the calendar year, shared with other qualifying benefits
(Presidential Decree No. 851 and National Internal Revenue Code
Section 32(B)(7)(e), as amended). The calculation is based only on current
READY payroll results, so confirm all applicable cutoffs are calculated before
relying on the output. Recalculate the 13th-month run after fixing source
payroll results, then recalculate the final December cutoff so taxable excess
is included in the WTAX true-up for employees with a current result in that
cutoff. The separate 13th-month calculation does not itself post payment or
withholding; employees who left before the final December cutoff need their
final-pay tax reconciliation handled separately. Apply
`backend/sql/20261021_add_thirteenth_month_calculation.sql` before deploying
this feature, then apply
`backend/sql/20261022_company_payroll_system_parameters.sql`. The company-scoped
migration copies the existing WTAX and 13th-month switches to each existing
company. Apply
`backend/sql/20261022_add_thirteenth_month_cutoff_coverage.sql` to save the
company's selected From/To payroll cutoff dates on each 13th-month run. For each
tax year, enter the date range of the last payroll cutoff to include; completed
payroll results through that cutoff are used. This lets companies releasing
13th-month pay by December 15 use a November cutoff, or select a December cutoff
when December earnings should be included. Also apply
`backend/sql/20261022_add_company_payroll_parameters_permission.sql` to add
`payroll.company_parameters.manage`. This dedicated permission is granted by
default to HR Admin and System Admin, but not Supervisor or Manager roles.
Company-scoped role assignments can manage only their assigned company; global
System Admin assignments can manage any company. The System Parameters company
selector lists only companies available to the user's active permission
assignments.

## Employment assignment CSV import

Employee form lookup dropdowns support searching by code or name, mouse selection,
and arrow-key/Enter selection. Escape closes the options without changing the
selected value. Simple fixed choices and the read-only role company remain unchanged.

From Employees, open an employee form and select the **Assignments** tab.
Use **Import Assignments** in the tab header to upload assignments for existing
employees. Download the CSV template for the supported columns. Required
columns are `employee_no`, `company_code`, `employment_type`,
`employee_category`, `hire_date`, and `effective_from`. Optional references
use company-scoped codes for `org_unit_code`, `payroll_group_code`, and
semicolon-separated `location_codes`; supervisors are identified by
`supervisor_employee_no`. Dates use `YYYY-MM-DD`.

The importer validates the complete file before saving. Duplicate
employee/company pairs in the file, an existing assignment for that
employee/company, or any other invalid row rejects the entire upload. The
server creates all accepted rows in one database transaction, with a maximum
of 500 rows per file.

# During deployement include runing the 
# nginx in the dev and prod env. 

## Payroll salary basis

For a `MONTHLY` rate type, payroll pays the monthly base according to pay
frequency: monthly salary divided by 2 for semimonthly, by 1 for monthly, by
26/12 for biweekly, or by 52/12 for weekly. Monthly-rated cutoff pay is reduced
by unpaid scheduled minutes (including absences, unpaid leave, lateness, and
undertime) at the daily equivalent derived from the annual divisor and standard
minutes per day. Paid leave and approved official business count as covered
scheduled time. The calculation breakdown shows the monthly cutoff base and
unpaid-time deduction separately. Daily and hourly rates continue to be
calculated from approved time minutes.

## Payroll approval

Payroll can be approved only after a current calculation exists, every employee
result is READY, and the source time results remain acknowledged. Approval
records the approver and locks the cutoff against recalculation and edits.
Administrators with `system.manage` can unlock a cutoff for corrections; both
approval and unlock actions are audited. Apply
`backend/sql/20261023_add_payroll_cutoff_approval_permission.sql` to add
`payroll.approve` and grant it to HR and system administrator roles.

## Shared attendance kiosk

The `/kiosk` frontend entry opens the existing Attendance workflow without an
employee/admin session. It uses separate shared-device authorization, not the
employee-specific browser registrations or the legacy IP/role kiosk policy.
Opening the URL does not record a punch or authorize a new browser.

Deployment requires Alembic revision `c9d0e1f2a3b4`, followed by the matching
backend and frontend release. Follow the migration/backup procedure above.
For an existing, manually maintained database without Alembic tracking, review
[manual_shared_attendance_kiosks.sql](backend/sql/manual_shared_attendance_kiosks.sql)
against its actual schema and apply it with `psql`'s `ON_ERROR_STOP=1` after a
backup. It adds only the two kiosk tables and refuses tracked or partially
installed databases. Use either this script or Alembic, never both. Do not run
the fresh-install baseline or blindly stamp an existing untracked database.

To register a station:

1. Open `https://mbsione.com/kiosk` (or your deployed HTTPS origin). Localhost
   also works for development; an HTTP LAN address does not support device keys
   and camera capture.
2. Enter a recognizable station name and request registration.
3. On a separate trusted browser, sign in as a **system administrator**, open
   **Settings > Kiosk Devices**, and enter the station's 16-character pairing
   code. Verify the station with IT, then select its active location.
   The company is read-only and comes from the signed-in administrator's current
   active employment assignment. Exactly one distinct active company is required;
   missing or ambiguous assignments show an explicit error. The backend derives
   the company independently and limits device listing/revocation to it.
   Pairing codes expire after 15 minutes; the station can renew a pending code.
4. Select **Check approval** on the station, or wait for its periodic check.
   Allow camera access. Employees use their employee number, explicit Time In /
   Time Out, and the existing blink/camera and server-side face-match flow.
   Existing scheduled break actions remain available.

Only active employees with active accounts and a currently effective employment
assignment to that company and location (primary or additional location) can
use the station. The employee's **Enabled for use** checkbox must be checked
(`is_active=true`) and their record status must be `ACTIVE`, not archived.
The linked user account must also be enabled with `account_status=ACTIVE`,
and the effective employment assignment must be enabled with `status=ACTIVE`.
These checks run during identification and again for every clock/break request;
disabling an employee after identification blocks their next punch.
Existing schedule, early-punch, break, locked-attendance and
face-match rules still apply. The selected action is checked under the existing
employee lock; a repeated Time In never silently becomes Time Out.

Kiosk proofs are single-use, expire after 90 seconds, and bind the operation,
employee, selected action and image hash. Revocation is checked server-side on
every operation. Kiosk requests do not inherit an administrator bearer token.
The browser stores a non-exportable signing key in IndexedDB; copying the URL
or using another browser/private window does not copy authorization. This is
browser-profile authorization, not hardware attestation, and does not protect
against malware or a compromised operating-system administrator.

New kiosk clock-ins set attendance `created_by` and `updated_by` to the
face-verified employee's user ID. Kiosk clock-outs and breaks update only
`updated_by`, preserving the original creator. Each punch retains
`performed_by`, `kiosk_device_id`, and the station-name snapshot
`kiosk_device_name` in its metadata. Audit events identify the employee as the
actor and include the kiosk ID/name separately, never the administrator who
approved the station. These changes apply prospectively; historical punches
are not backfilled. No additional database migration is required.

Successful attendance/break confirmations clear after five seconds; an
identified employee's inactive screen clears after 60 seconds when no capture
or submission is running. Camera capture stops between attempts. Authorization
or network-check failure hides the attendance workflow; server validation is
still required for each request. Failed submissions never show success. If a
response is lost, check attendance before retrying.

Test in an ordinary browser without changing Windows settings, using a test
database/employees to avoid changing actual attendance. For deployment, IT can
configure Windows Assigned Access/Edge to open `/kiosk` at startup. Preserve
browser-profile storage across restarts; clearing it requires new registration.
Revoked browser identities cannot be reapproved; revoke the old identity and
clear that station's kiosk storage/profile before registering a replacement.
Existing mobile/desktop attendance remains unchanged.

Targeted validation:

```powershell
docker exec -w /app/backend app_backend python -m unittest tests.test_kiosk tests.test_punch_use_cases -q
Set-Location frontend
node --test tests/kiosk.test.cjs
npm.cmd run build
```

The database integration case additionally requires `KIOSK_TEST_DATABASE_URL`
pointing to a migrated, **disposable** database named `kiosk_test_*`. It writes
synthetic fixtures; never point it at the application database.

## Overtime application availability

`GET /attendance/overtime-attendance-options` is the shared source of filing
availability for web and mobile. Its `records` contain only attendance dates
with an available regular or night OT type. Minute fields are zero for types
with an active pending or approved application; recorded attendance and payroll
calculations are not changed.

`editing_records`, keyed by application ID, supplies web edit options for
unposted pending/rejected applications within the current cutoff. Each edit
excludes that application itself from the duplicate check, but still blocks
other pending/approved types. Clients render these server-provided options and
reload availability after filing. Submission/update validation remains enforced
in the backend. Deploy the backend before the updated web client; existing
mobile builds also receive the filtered `records` without an app update.

## Organization-based employee approvals

New leave, overtime, official-business, attendance-correction, emergency
schedule, schedule-upload, and invalid-attendance approvals use the manager
of the employee's currently effective org unit. Ordinary members use their
own-unit manager. A manager's own request skips self-approval and uses the nearest
eligible ancestor manager. This is a single approval, not a chain up to the President.
A manager cannot approve their own request.
For a schedule batch uploaded by its manager, the uploader is excluded and
the nearest independent eligible ancestor is considered. Disabled approvers and
excluded branches are skipped. Missing managers and inactive units/accounts remain
explicit configuration errors; a request with no eligible approver is held unresolved.

In the org-unit form, **Manager is an approver** defaults to checked for both
existing and new units. **Excluded org units** is a searchable multi-selection
containing only non-deleted descendants in the same company, with hierarchy labels.
Each exclusion covers that descendant's entire subtree for this manager only;
it does not disable the descendant's own approver. New units must be saved before
exclusions can be configured. Exclusions are retained when the approver checkbox
is unchecked, so re-enabling it restores the configured scope. Reparenting or
deleting a unit is rejected if it would invalidate an existing exclusion; remove
that exclusion explicitly first.

Before deploying these settings, back up the database and apply Alembic revision
`b8c0d2e4f6a8`. Manually maintained installations can apply
[manual_org_unit_approval_settings.sql](backend/sql/manual_org_unit_approval_settings.sql)
instead; do not apply both paths. Deploy the matching backend and frontend after
the migration. Existing approval routes are not rewritten.

Each employee must have one current company/org-unit assignment, and the
hierarchy must contain active units in the same company without cycles. The
selected manager needs an active employee-linked account. Being the active
approval-enabled manager of an org unit grants the team approval permissions
`leave.approve_team`, `overtime.approve_team`,
`official_business.approve_team`, `attendance.approve_corrections_team`,
`schedule.approve_emergency`, `schedule.approve` (schedule upload batches),
and `attendance.read_team` (invalid attendance); no role grant is needed.
Disabling approval does not remove existing team-read permissions. Active
employee-linked accounts retain the specific permission needed to review their
already-assigned, still-pending organization requests, even after manager or
approval-setting changes; completed requests do not supply this permission.
The `SUPERVISOR` role alone does not authorize new approvals. Existing role-based
team read access and legacy pending-request scope are preserved.
The optional Position ID does not grant approval authority. A configured
manager who lacks an active account or a required role permission is a
configuration error; the system does not silently skip them for another
manager.

The approver is saved when the request is submitted and does not change when
the org chart changes. Requests that were already pending before the migration
continue using their previous supervisor-based scope, but self-approval is blocked.
An organization-routed leave cannot be approved through the generic
leave-update endpoint; use its
assigned approval queue. If an approver's account is linked to a different
employee or their roles change, their current account and permissions govern
access; sign in again after an employee-link change.

Changing an org-unit manager does not reassign existing pending requests. If the
saved approver's employee profile or account becomes inactive, restore their
access or cancel and resubmit the request where supported. There is currently
no reassignment control for an already assigned route; plan manager transitions
accordingly. Recovery applies only to currently unresolved, still-pending requests;
it never replaces an already assigned organization or legacy approver.

When an org approver cannot be found, new requests are saved pending with
`UNRESOLVED` routing, rather than choosing an unrelated supervisor. Attendance
punches are still recorded. Requesters see a dashboard alert directing them to HR.
Users with `employees.manage` see unresolved requests across all seven resource
types (up to the latest 100 per type), with **Retry routing** after correcting the
configuration. Alternatively, HR can select an independent active org-unit manager
and supply an audit reason. The selected manager must have an active employee-linked
account and manage an active, approval-enabled unit in each affected company,
without excluding the affected employee's branch. The requester, schedule
uploader, and assigning HR employee cannot be selected. This assigns one reviewer,
not an approval; the usual approval queues remain in use. Failed recovery retains
the alert and displays the routing error. Existing invalid-attendance HR endpoints
remain available for compatibility.

An **Approval routing alerts unavailable** message means the lookup failed;
it does not confirm that requests lack an approver. A missing endpoint (HTTP 404)
indicates that the running backend does not provide the new routing API. Complete
the reviewed database upgrade and deploy the matching backend version together;
do not restart the new backend against the old schema. Use **Retry loading
alerts** after resolving the deployment or connection problem.

These rules apply to new submissions only. Payroll approval rules are unchanged.

The optional PostgreSQL routing tests require
`APPROVAL_ROUTING_TEST_DATABASE_URL` to point to a separately migrated,
disposable database named `approval_routing_test*`. They roll back their
synthetic fixtures and must never target the application database. When running
them alongside other database tests, also set `DATABASE_URL` to that same
disposable database.

## Schedule approval policy

Team Schedule Upload is available from the Timekeeping menu and an employee
form's **Schedule** tab. In team mode, employees must belong to org units
managed by the uploader. In HR_ADMIN mode, the existing
`supervisor_employee_code` CSV column must contain each employee's org-unit
manager; one batch is created per specified manager. If a batch would require
more than one approver, split it into separate uploads. Schedule upload
approvals are available from the Timekeeping menu to users with
`schedule.approve`. A saved batch keeps its assigned approver if the org chart
changes, but must be rejected and reuploaded if an employee changes company.

The company-level **Require schedule approval** parameter controls direct
employee schedule assignments and supervisor schedule-upload batches. It is
enabled by default. When enabled, direct assignments remain drafts and uploads
wait for an independent reviewer; when disabled, new direct assignments and
uploads are approved immediately and do not require a manager's linked account
or approval permission. Changing the parameter does not automatically
approve existing drafts or pending uploads. For a batch spanning multiple
companies, approval is required if any included company requires it. Apply
`backend/sql/20261024_add_schedule_assignment_approval_parameter.sql`.

## Schedule-credited attendance

Employee schedule assignments support an **Attendance mode** setting:
**Punch required** remains the default, while **Schedule credited** credits
scheduled work time without clock punches. For schedule-credited days, approved
paid/unpaid leave and approved official business are counted separately and
reduce the remaining scheduled-work minutes, preventing those minutes from
being counted twice. Lateness, undertime, and absence caused only by missing
punches are not recorded for this mode. Actual punch timestamps, when present,
remain actual timestamps and are not fabricated for no-punch days.

The mode is effective over the schedule assignment's existing date range.
Changes remain subject to the configured schedule-approval policy and are
audited. Existing assignments retain **Punch required** after applying
`backend/sql/20261028_add_schedule_credited_attendance_mode.sql`.

## Payroll cutoff designation

For a two-cutoff payroll group, explicitly mark each cutoff as **First cutoff**
or **Second cutoff** in Payroll Cutoffs. The designation follows the payroll
cycle and does not depend on the dates being inside one calendar month; for
example, the first cutoff can run from September 25 through October 10 and the
second from October 11 through October 26. Recurring benefits, employee
deductions, and loan repayments configured for the first or second cutoff use
this designation. Every-cutoff schedules do not require it.
Existing cutoffs are left undesignated by the migration and must be assigned
before calculating payroll when a first-half or second-half schedule applies.
Apply `backend/sql/20261023_add_payroll_cutoff_half_designation.sql`.

### Downloading cutoff results

The Payroll Cutoffs results panel can download the displayed time totals as a
CSV, including cutoff and payroll-group details, employee identifiers, days,
hours, exceptions, and payroll status. The export contains confidential
employee information; store and share it according to the organization's
payroll-data handling rules. It contains time totals only, not monetary payroll
amounts.

## Attendance finalization before payroll

Payroll Cutoffs has an **Employee filing deadline** and an **Approval
deadline** (the existing `attendance_deadline`). Both must be timezone-aware and
after the last cutoff day ends in Philippine time. Approval must be on or after
filing; setting a filing deadline requires an approval deadline.

After filing closes, employees cannot create, edit, submit, or cancel OT,
leave, or official business requests covered by that cutoff. Emergency schedule
requests and employee attendance recalculation also respect the filing window.
Assigned approvers can still approve or reject submitted requests until approval closes.
The exact deadline instant remains allowed. Finalized attendance or locked
payroll closes both windows. Requests spanning cutoffs must satisfy every
applicable cutoff. Dates without a matching employee cutoff retain the existing
unrestricted deadline behavior.

Existing cutoffs with no separate filing deadline use `attendance_deadline`
for both stages. Leave filing, previously missing the cutoff deadline check,
now follows this policy too. Employee application screens and approval review
screens display the applicable deadlines in Philippine time. Reviewers see
deadlines for their direct reports and employees with pending requests assigned
to them through org-unit routing.

**Production schema prerequisite:** apply
`backend/sql/20261101_employee_filing_deadline.sql` to update **payroll.cutoffs**
before deploying this backend. Alternatively, for Alembic-managed installations,
upgrade through revision `f2c3d4e5a6b7`; do not apply both migration paths blindly.
If the holiday-pay change has not yet been deployed, also apply
`backend/sql/20261101_holiday_pay_attendance_rule.sql`, which updates
**payroll.company_system_parameters**, **payroll.employee_cutoff_results**,
and **payroll.earning_rules**. The deadline migration leaves existing filing
deadlines NULL; HR can set separate dates through Payroll Cutoffs.

Attendance for a payroll cutoff must be calculated and reviewed in Attendance
Detail before an HR administrator can finalize it. Finalization is available
only after the cutoff's attendance deadline and requires the `attendance.finalize`
permission. The finalization action records the actor and time; attendance changes
and recalculation are then blocked, and payroll calculation remains unavailable
until the cutoff is finalized. Payroll approval remains a separate action that
locks the completed payroll. Apply
`backend/sql/20261028_add_attendance_finalization_workflow.sql` before deploying.
The migration treats cutoffs already locked or past their attendance deadline as
finalized to preserve existing cutoff behavior.

## Rest-day work filing

Employees can file **Rest-Day Work** on the web dashboard or in the mobile app
after completing both punches. The request covers the whole elapsed interval
without break deductions. One assigned approver may approve fewer minutes;
approved minutes start at clock-in. The first 480 approved minutes are rest-day
work and the remainder is rest-day overtime. Late and undertime do not apply.
Night differential is calculated only for the approved interval. Only one
pending or approved rest-day request is allowed per employee and work date;
merge multiple attendance records before filing.

Only approved rest-day requests contribute rest-day work, overtime, and night
differential to recalculated cutoff totals. This also applies to existing
attendance in open cutoffs, including previously calculated time totals.
Finalized, locked, exported, and deadline-closed cutoffs cannot be filed or
approved. Review existing open cutoffs and legacy rest-day overtime applications
before deployment and recalculate affected time totals after approval. Closed
cutoff results are not recalculated by this change.

Configure the regular-holiday, double-holiday, and special-holiday rest-day
work and overtime multipliers for each payroll group in **Earning Rules**.
No rates are assumed or seeded; payroll holds when an applicable combined rate
is missing. Existing night differential rates remain premium-only add-ons.
Apply `backend/sql/20261125_rest_day_payroll.sql` before deploying, or upgrade
Alembic through revision `f5b7d9e1a3c5` for Alembic-managed installations.
Do not run both migration paths without coordinating the Alembic revision.

## Missing-punch attendance corrections

### Manual database backups

**Account options (three dots) → Database Backup** is available only to
SYSTEM_ADMIN / SYSTEM_ADMINISTRATOR accounts. The backend checks the user's
current active roles in PostgreSQL on every request; HR_ADMIN and a cached
administrator token alone do not grant access. No new permission tables or
database migration are needed.

Click **Create & download backup**, keep the tab open, and save the browser
download to your computer. The custom-format `.dump` contains the configured
PostgreSQL database's schema and data, including all companies. It does not
contain uploaded files, Elasticsearch data, or cluster-wide role definitions.
Downloads are unencrypted: protect them with encrypted local storage and restricted
access, and keep another copy on separate/off-site storage. They are not public files.

The backend runs PostgreSQL 16 `pg_dump` (matching the Compose database version)
without putting the database password in command arguments. It uses a private
temporary directory and removes the archive after response delivery, or on failure.
Only one dump generation runs at a time across workers, enforced by a PostgreSQL
transaction advisory lock. The five-minute generation limit is for manual backups;
larger databases require an operational backup job. Dumps are consistent snapshots,
but consume server CPU, I/O and temporary disk space. A killed container can leave
temporary files until its filesystem is removed; administrators should monitor
private temporary storage and clean only inactive backup directories.

**Deployment:** rebuild the backend image to install `pg_dump` / `pg_restore`
and their runtime libraries, then recreate the web service. Deploy the updated
frontend and Nginx configuration; the exact `/auth/database-backup` location
allows a 360-second response timeout without changing other API timeouts.
No Docker socket mount is required. The PostgreSQL client must be upgraded
alongside any future server major-version upgrade.

Test backups in a separate database, never by overwriting production:

```text
pg_restore --list magnus-database-YYYYMMDDTHHMMSSZ.dump
pg_restore --exit-on-error --dbname=<separate-test-database> <backup-file.dump>
```

Provision the test server's roles/extensions first when required by the archive.
This feature does not restore production or schedule automatic backups. Browser
download initiation is not proof the user saved the file; verify local file size
and test recovery. PostgreSQL backup failure returns an error, not a partial file.

Employees with `attendance.correct_own` can file **Missing-Punch Corrections**
from their Employee Dashboard using **Apply for Attendance Correction** in
**My actions & records**, next to **Apply for Leave**. The correction action is
also available directly below **Apply for Leave** inside My Leave Requests.
The button opens the correction detail panel. Load the work date, enter the actual missing
clock-in and/or clock-out, provide a reason, and optionally supply a ticket,
job-order, or other evidence reference. Reference text is stored; this feature
does not upload attachments. No scheduled clock-out is automatically credited.
At least one existing clock-in or clock-out is required on that work date.
Both punches missing, including dates without an attendance row, must be
handled by HR outside this missing-punch workflow.

Requests are limited to scheduled, punch-required working days after the shift
ends. Enter times in Philippine time; clock-in must be on the selected work
date, clock-out may be on the next day, and the interval cannot exceed 24 hours
or extend into the future. Existing punches and recorded break intervals are
preserved. Schedule-credited days do not need corrections. Locked or invalid
attendance must first be resolved through the existing HR/review process.

**Supervisor/Manager Dashboard → Team overview → Review queue → Attendance corrections** shows the
pending request count when the role has team approval rights. Click the button to open or hide **Attendance Correction
Approvals**, which shows pending requests assigned to the reviewer, original and requested times, reason, and supporting
reference. `attendance.approve_corrections_team` permits Approve/Reject with
mandatory review notes. Self-approval, duplicate pending requests, stale
versions, and approval after punches have changed are rejected. Employees
can view their request history and refile a rejected request within the filing
window.

Supervisor and Manager dashboards use compact, color-accented attendance metrics and a grouped,
permission-filtered review queue. Opening a review category closes the previous
review list and Team Hours; opening Team Hours closes any active review list.
The entire Team Hours card is hidden until the top Hours metric is selected.
Supervisor punch locations use a colored Review queue button, with the full
panel hidden until selected; switching categories also hides this panel.
The existing supervisor role and team attendance permission requirements remain;
the duplicate team leave summary is removed.

All dashboard roles share the standard full-width compact, colored overview
with a prominent personalized Welcome heading instead of a separate hero banner.
The compact header retains a purple Today card displaying the Philippine date.
Administrator metrics and reviews use the same presentation and exclusive panel
behavior; offline attendance review is opened from its Review queue button.
Existing permissions remain required. Approval queues follow the org-unit
routing above; other dashboard data retains its existing scope.
Dashboard navigation actions use an arrow icon; expandable records use a
chevron. Unloaded counts say **Not loaded** instead of a dash, and positive
pending counts are emphasized without changing their order. Failed approval-list
loads show an error rather than a misleading zero/empty state. Approval buttons
use green, rejection buttons soft red, and filing buttons indigo, with visible
keyboard focus and disabled states.

The Employee dashboard uses the same full-width, color-accented overview with
compact live attendance and leave metrics. **My actions & records** groups
permission-gated Leave, Attendance Correction, OT, OB, and Payroll Review actions.
Leave balances, leave requests, recent attendance, work hours, corrections, and
holidays/announcements open one detail panel at a time; clicking the selected
record again hides it. Attendance opens expanded so a second click is not needed.
The team **Recorded absences** metric counts attendance records marked absent
this month, excluding leave days and shifts before their expected clock-in time;
dates without an attendance record are not
included. It is not a count of clock-out-only records.
Records without an expected clock-in time retain the existing absence treatment.
**Missing clock-out** flags eligible incomplete clocked-in records from this
month at 22 hours after the effective clock-in, even without a scheduled
clock-out. At the same boundary, a new punch starts a new shift instead of
closing the old one; the missing clock-out remains available for correction.

Filing follows the employee filing deadline; decisions follow the supervisor
approval deadline. Finalization and payroll locking close both windows.
Approval fills only missing corrected-punch fields, leaves raw punches intact,
records the reviewer/time, and recalculates lateness, undertime, worked hours,
night differential, and potential overtime using the saved schedule and break
policy. It does not approve overtime; existing non-rejected OT applications
must be resolved first. Approval invalidates the applicable cutoff attendance
calculation and resets the affected employee's confirmations and payroll status
to PENDING/HOLD. HR must recalculate and review cutoff attendance before
finalization, and recalculate payroll if necessary.

In **HR Admin Dashboard → Review queue → Resolve Attendance Exceptions**, HR
Admins with organization attendance access can review pending correction
requests for valid, unlocked records with one existing punch but no saved
schedule policy. Select **Load pending exceptions**, then **Review schedule**.
Magnus resolves the configured schedule for the work date; HR must verify that
it was actually in force and confirm the requested punch with the supervisor
before approving with review notes. If no eligible schedule can be verified,
or it conflicts with the original shift, the request stays pending.
Approval saves the reviewed schedule and fills only the missing punch in the
same transaction, preserving raw punches and recording the reviewer and notes.
It follows cutoff deadlines and cannot change finalized, locked, closed, or
processed payroll. Recalculate and review cutoff attendance afterward. This
does not create a request for a day with no punches or assign a new schedule.

Attendance finalization now rejects pending correction requests and incomplete
punch-required attendance records. Explicit absence records and
schedule-credited days are excluded from the incomplete-punch check. A day
with no attendance row and no correction request is not automatically assumed
to be a missing-punch case. If a deadline expires before resolution, authorized
HR must extend the appropriate deadline on the still-unfinalized cutoff;
there is no silent late-approval or locked-payroll bypass.

**Production prerequisite:** apply
`backend/sql/20261101_attendance_correction_requests.sql` before restarting the
backend. It creates **attendance.correction_requests** and updates
**identity.permissions** and **identity.role_permissions**. No existing punches
are backfilled. Alternatively, Alembic-managed installations can upgrade through
revision `a3d4e5f6b7c8` instead. Employee filing is granted by default to EMPLOYEE
and SUPERVISOR roles; team approval is granted only to SUPERVISOR. Other roles
need explicit grants and still cannot bypass direct-report scoping. Refresh
authorization (sign out/in if necessary) to show the new dashboard panels.

## Employee loans

Payroll management includes employee loans with a manually assigned, unique
reference number, principal, installment amount, and deduction schedule. Choose
the first cutoff, second cutoff, or both cutoffs. Loan installments are included
in payroll calculation and capped at the outstanding balance. A saved payroll
calculation records one repayment per loan and cutoff; recalculating that cutoff
replaces its repayment rather than counting it twice.

Retiring a loan stops future deductions and preserves its balance and payment
history. Restructuring retires the current loan and creates a linked replacement
record whose principal is the old loan's unpaid balance plus any additional
principal. Apply `backend/sql/20261023_create_employee_loans.sql` before
deploying the feature.

Recurring employee benefits are assigned per employee with an amount per
occurrence, effective dates, and a schedule of first cutoff, second cutoff, or
every cutoff. Existing benefit entitlements keep their prior benefit-type
schedule when upgraded. Apply
`backend/sql/20261023_add_schedule_to_employee_benefit_entitlements.sql` to
store the cadence on each employee entitlement.
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build