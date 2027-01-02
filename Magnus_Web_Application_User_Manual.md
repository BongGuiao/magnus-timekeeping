# Magnus Timekeeping

*Web Application User Manual*

For employees, approvers, HR administrators and payroll staff

Prepared 26 November 2026 | Based on the application source in this workspace

> This guide describes available application behavior, not the current configuration of your organization or proof of a deployed release. Menu visibility depends on permissions, assigned roles, selected company and system version. Verify payroll policy, statutory rates and implementation details with authorized HR and payroll personnel before processing live payroll.

## Contents

- 1. Getting started and navigation

- 2. Employee self-service

- 3. Approver workflows

- 4. Initial configuration sequence

- 5. Company and organization setup

- 6. Locations, geofences and kiosks

- 7. Employees, accounts and assignments

- 8. Schedule and rest-day setup

- 9. Leave and holiday setup

- 10. Payroll groups and cutoffs

- 11. Compensation and earning rules

- 12. Benefits, deductions and loans

- 13. Statutory schedules and company parameters

- 14. Period-end attendance and time totals

- 15. Gross-to-net payroll calculation and approval

- 16. 13th-month and off-cycle payroll

- 17. Reports, exports and security

- 18. Troubleshooting and operational checklist

## 1. Getting started and navigation

Use the web address supplied by your organization. Sign in with your account credentials. Change your password when prompted, and sign out using the account menu when finished. Contact your administrator for account or password issues.

On the login page, use the eye icon beside the password to show or hide what you typed. The password is hidden when the page first opens.

The top navigation contains Dashboard, Timekeeping, Reports, People, Settings and Payroll. Individual actions appear only when your account has access. A View as selector may appear when multiple dashboard roles are available; it changes the dashboard view, not the permissions granted by the server.

For company-scoped setup and payroll, select the intended company in the top navigation. In payroll management, also select the payroll group. Confirm these selections before saving or calculating. Open modules appear as workspace tabs; Dashboard stays available.

Open **Help** from the account menu (the ⋮ button beside Sign Out, also available on narrow screens) to read this manual inside the application. Help shows only the sections relevant to your roles and permissions: employees see getting started and self-service (including viewing payslips), approvers also see approver workflows, and HR and system administrators see the full manual. Use the search box to filter sections by keyword, the contents list to jump to a section, and **Print / Save as PDF** to print the displayed sections. A small **?** button on pages such as leave, overtime, official business, early-out incentive, payroll cutoffs, Attendance Detail, payroll calculation, payslips and statutory setup opens Help at the matching section.

> Times may be displayed in Philippine time. Payroll cutoff deadline inputs use the browser’s local time: verify your computer time zone and the displayed deadlines before saving.

### 1.1 Audit attendance patterns (AUDITOR)

On **Dashboard**, select **AUDITOR** using **View as**, then select the **Attendance Patterns** card. Auditor-only accounts open this dashboard directly. Audit tools are not in the top navigation. Only users with the current, active **AUDITOR** role can access them. HR Admin and System Admin do not receive access unless they also have AUDITOR. Authorized companies must be covered by both the auditor's current active employee assignments and an effective company-wide AUDITOR role assignment; a global AUDITOR assignment still does not grant access to other employment companies. Org-unit-restricted roles do not authorize company-wide audit evidence.

1. Your current employee company is applied automatically by the backend; there is no company selector. If you have concurrent assignments, the latest effective active assignment determines the company. That company must also be authorized by your AUDITOR rights. Enter the employee code and select up to 90 inclusive days through today, then select **Review attendance**. The report shows its company code read-only. Narrow the period if the backend reports too many records.
2. Review recorded clock-in/out punches and rejected attempts, original and corrected times, stored GPS coordinates and accuracy, work location, channel and rejection reasons. Correction-only times are identified and are not shown as original GPS captures.
3. Review backend-calculated indicators: missing GPS/accuracy, low precision above 100 metres, repeated coordinates in at least three recorded punches, and location changes implying over 200 km/h after subtracting both reported accuracy allowances and requiring over 1 km of remaining movement. Rejected attempts do not replace the previous recorded GPS punch used for travel calculations.
4. Click a column heading to sort ascending; click it again to reverse the order. GPS sorts by accuracy in metres, Movement by distance from the previous punch, and Review indicators by indicator count. Missing values stay last. Sorting does not change the chronological movement calculations.
5. Select **Export CSV** to download all entries matching the displayed employee and period, across all pages, in the selected order. The existing report limits still apply; narrow the period if instructed. Times include the Philippine timezone offset. Treat downloaded GPS and employee evidence as confidential.

GPS is client-reported, not proof of physical presence. Repeated coordinates are normal at a fixed workplace; high travel speeds can reflect transport, timing or GPS errors. Existing records cannot reliably identify mock-location apps. Indicators never automatically reject, edit or discipline anyone. Missing or ambiguous historical company attribution is withheld; an empty result is not proof of no activity.

This read-only viewer uses existing attendance data, not Elasticsearch. It does not delete attendance/payroll records or implement a general request-log viewer or 90-day file-log cleanup.

### 1.1a Offline attendance audit

On Dashboard, open **Offline attendance audit**. AUDITOR users see events attributed unambiguously to their currently authorized company at capture time. HR Admins see other employees' events across the organization; org-unit approvers see other employees currently routed to them for attendance corrections. Employee-view access and supervisor title alone do not grant access.

Choose a captured-date range of up to 90 days, an optional employee code, and a status. **Needs review - pending** is the default; choose **Needs review - closed without applying** for older events marked reviewed without applying attendance, or select approved / accepted, disapproved / rejected, or all statuses. Reviewer decisions are distinguished from automatic acceptance or system rejection. Times are Philippine time. The report shows the reason, reviewer code, review notes and linked attendance ID when available; **Not applied** means there is no linked attendance record.

The report also shows the phone-reported GPS coordinates and accuracy, plus the names of all geofences saved when offline attendance was prepared. For circular geofences it shows the saved radius and approximate distance from the reported point to the center, and whether the reading fits the saved circle including GPS accuracy. Multiple geofences may be shown; this does not identify which one was ultimately applied. Polygon geofences have no radius or center distance. Missing evidence is shown as unavailable. GPS is client-reported and is not proof of physical presence; protect this location information.

This report is read-only and uses stored offline events, not Elasticsearch. It does not include punches that have not reached the server, restore deleted photos, reopen closed reviews, or approve punches. Pending punches must be handled through **Offline attendance review**; previously closed events require the HR correction process. Missing or ambiguous company attribution is withheld from auditors and is not proof that no event exists. Deploy the backend and web frontend together; no database migration or mobile update is required.

### 1.2 Monthly application analytics (AUDITOR)

On **Dashboard**, select **AUDITOR** using **View as**, then select the **Application Analytics** card. An active **AUDITOR** role is required. Company access is applied automatically using the same role and employment scope as Attendance Patterns; there is no company selector. HR Admin or System Admin alone does not grant access.

1. Select the **Month** and **Filing category**, or leave **All filings** selected. Categories include OT/rest-day filings, official business, attendance corrections, leave, emergency schedules, early-out incentives, schedule uploads and invalid-attendance reviews. Payroll approvals are not included.
2. Choose the **Month basis**:
   - **Submission month:** first available recorded submission. Older records without a submission timestamp use creation month and are clearly marked. Resubmissions remain visible in history but do not become additional applications.
   - **Decision month:** applications with a recorded approval or rejection during the month. An application is counted once even if reviewed several times.
   - **Applicable work month:** applications whose work period overlaps the month, including filings made earlier. Schedule uploads use the batch submission date.
3. Optionally enter an exact **Employee code** or **Reviewer code**. Reviewer matches assigned reviewers or recorded review/return actors. Select **Show report**.
4. Read the summary cards and category breakdown. Counts represent applications, not hours or leave days. Select a status card to narrow the application list, or a category name to report that category. **All applications** clears the status filter. Use **Previous / Next** for more rows.
   The separate **Export CSV** button beside **By filing category** downloads the category totals (Applications, Pending, Approved, Rejected, Cancelled and Other), including zero-count categories. It uses the displayed report's month, category, month basis and employee/reviewer filters, not pending form edits. Like the summary on screen, it includes all statuses regardless of the application list's status selection.
5. Select **View history** beside a filing to open its reason, nature, requested/approved amounts, recorded creator and chronological actions in a dialog without scrolling to the bottom of the report. Long histories scroll inside the dialog; **Close history** or **Escape** returns to the same report position. Times are Philippine time. Return/rejection remarks appear when captured.
6. Click an application column heading to sort across all pages; click again to reverse the order. Missing values stay last. Filed uses the recorded submission date or the clearly labelled creation-date fallback.
7. Select **Export CSV** to download all matching applications, not just the visible page, using the displayed report's month, category, month basis, employee/reviewer filters, status selection and sort order. Unsubmitted filter edits are not exported. The file includes applicant details, reasons, recorded submission/decision times and decision actors; full action timelines remain in **View history**. Company access is still enforced by the backend. Protect downloaded employee and approval information as confidential.

**How to read the figures:** Status is the latest state recorded within your authorized company scope, not a frozen month-end snapshot. Therefore, a filing approved in the selected decision month and later returned may appear pending. Average decision turnaround measures the first available recorded submission to the latest recorded decision; it is not the average of individual approval cycles. Missing or invalid time intervals are excluded, with the usable sample count shown.

**Historical limits:** Durable history starts when the audit schema is installed. Older filings may show **Not recorded** or an incomplete-history warning; an update time is never substituted for an approval time. Existing stored reviewer information is shown only when available. Unknown system/offline actors are not guessed. Current catalogue names, where shown, are labelled as such, not presented as historical names. Ambiguous company attribution and mixed-company schedule batches are withheld.

This page is read-only. It does not approve, edit or delete applications, and it requires no Elasticsearch or mobile update. **Retention: application/approval audit history has no automatic expiry (indefinite retention under the current implementation), not a 90-day limit.** This append-only business evidence is separate from technical logs. Full history begins when audit capture is installed; older actions cannot be reconstructed if they were never recorded.

## 2. Employee self-service

### 2.1 Review attendance and schedule

1. On Dashboard, open attendance, weekly hours, leave balances or recent requests as available. Use Reports > Attendance Detail for the detailed report within your permitted scope.

   On regular workdays, displayed hours worked exclude the schedule's unpaid break: for example, 8:00 AM to 5:00 PM with 480 required minutes shows 8 hours. Holiday and rest-day hours show the full punched time unless the schedule has a configured meal break. These figures can include time before or after the shift, so they can be higher than the regular hours in Attendance Detail.

   Select **Recorded absences this month** to see your recorded absence dates from the first of the calendar month through today in Philippine time. This is not the payroll cutoff; recent attendance uses the current cutoff.

2. Use Timekeeping > Emergency CWS to view My Schedule and, when needed, request an emergency schedule change for a work date. Select the eligible replacement schedule and provide the reason.

3. Confirm an emergency request is submitted and check its status. An approved change applies to the specified day, not the permanent assignment. Past-date requests are restricted by the filing window and eligibility rules.

### 2.2 Record attendance at a shared kiosk

1. At an approved kiosk provided by the organization, open the kiosk address. Enter your employee number, select Time In or Time Out, and follow the face-verification prompts.

2. Use available break actions for break out and break in. Read any confirmation, including an early time-out warning, and verify that the punch was recorded. When you time out, Total hours worked follows the same unpaid-break rule as the Dashboard.

> The web attendance page states that browser punches are available only from an administrator-approved attendance kiosk at its assigned location. A kiosk must be registered and paired before use; see section 6. Mobile attendance is a separate workflow.

### 2.3 Apply for overtime

1. On Dashboard choose Apply for Overtime. Choose a completed attendance date and an available overtime type.

2. Review the effective clock-in and clock-out, enter the requested start and end within those punches, and check the automatically calculated requested minutes against the displayed maximum.

3. Enter the reason and optional work accomplished, then select Submit for approval. Note the application number and check My Overtime Applications for status.

Regular and night overtime are separate options when available. Night differential within a regular shift does not require a separate overtime filing. Pending or approved applications cannot be duplicated for the same type.

Requested and approved OT amounts are rounded down to 15-minute increments (for example, 31 minutes becomes 30). For an application of at least five hours, the estimated payable amount deducts the unpaid meal-break duration from the most recent prior regular workday's schedule. If no prior schedule or unpaid meal rule is available, one hour is used. A break already deducted from that application is not deducted again. The estimate can change if the schedule or attendance changes before approval.

### 2.4 File rest-day work

1. After both punches, select File Rest-Day Work on Dashboard. Select Completed rest-day attendance.

2. Enter the reason and optionally work accomplished. Select Submit for approval and check My rest-day applications.

The request covers the complete clock-in-to-clock-out interval, rounded down to 15 minutes. A qualifying unpaid break reduces payable time unless the approver waives it. Payable minutes begin at clock-in: the first 480 minutes are rest-day work and the remainder is rest-day overtime. Only one pending or approved rest-day application per employee and date is allowed. Only approved rest-day work is included in recalculated cutoff totals.

### 2.5 Apply for leave

1. On Dashboard choose + Apply for Leave. Select the leave type and enter the start and end, reason and optional contact information.

   The duration is calculated from approved schedules, excluding rest days and non-working holidays. It uses published company calendars and the assigned work location; missing calendar or location information is treated as an ordinary workday. A missing schedule prevents filing. The period is limited to 93 days and cannot cross entitlement years. A period with no scheduled work cannot be filed.

   Enter the full shift's start and end times, including the meal-break period. Leave is limited to 480 minutes (8 hours, or 1 leave day) per scheduled workday: a 9:00 AM to 6:00 PM full-shift request counts as 480 minutes, not 540. Configured unpaid breaks are deducted when the entire shift is covered, then the daily limit is applied. Shorter durations remain based on the covered scheduled work; multiple workdays are calculated separately and added together.

   For an overnight shift, the shift's work/start date determines its daily limit, holiday and rest-day status. The calculated duration is checked again on submission and approval; if a previously filed duration differs from the current calculation, the application may need to be updated or refiled. Existing approved applications and leave charges are not automatically rewritten.

2. Select Save draft. In My Leave Applications, locate the DRAFT and select Submit for approval. Saving the draft alone does not submit it.

   **My Leave Applications** always lists only the signed-in employee's requests, including when that account also has HR Admin rights. Organization-wide records remain separate from this personal list.

3. Check the application status and, once approved, its paid/unpaid breakdown. Leave balance is deducted only on approval; available paid balance is allocated to the earliest leave days first. Contact HR if the leave type or balance is missing.

### 2.6 File official business

1. Choose File Official Business on Dashboard. Enter the start and end, destination and purpose. Add client, job order, geofence or vehicle details if applicable.

2. Check requested minutes, calculated from the period after the schedule template's unpaid meal break, without requiring a break punch. If no unpaid meal rule is configured, the difference between the scheduled span and required minutes is deducted instead. The deduction applies regardless of the filed period's duration. Credited minutes may be lower when other attendance already covers the shift. Choose Save as draft to finish later or Submit for approval to send it. Submit a saved draft from My Official Business Requests.

3. If the scheduled template allows overtime, an OB request may extend up to 12 hours beyond the scheduled end. When approved OB minutes exceed the schedule's required minutes by at least 60 minutes (or the higher overtime minimum configured on the schedule template), the system creates a pending overtime application from that excess. The assigned overtime approver or HR Admin must review it before it is payable.

4. Track the request status. Overlapping draft, pending or approved requests are not allowed.

Deploy the backend and web changes together: older web versions submit elapsed minutes and may be rejected by the updated backend. Existing requests keep their saved minutes; when editing an older draft, use the calculated minutes if prompted.

### 2.6a Apply for an early-out incentive

Use this when you finished your job order early and clocked out before your scheduled end. Clock in and out as usual; the incentive is filed afterwards.

1. On the employee Dashboard choose **Apply for Early-Out Incentive** (web), or **Early-out incentive** in the mobile menu. The option appears only when your current Operational Group is entitled to the incentive. Only completed, valid, unlocked attendance days with late or undertime minutes in your current payroll cutoff, on which you belonged to an entitled group, can be filed. Previous cutoff days cannot be filed even if their filing deadline is still open.

2. Select the day, then enter the **Job order reference** and **Accomplishment remarks**. Both are required. The late and undertime minutes come from the attendance record and cannot be edited. Submit for approval.

3. The application goes to your org-unit approver. HR Admin can also review it company-wide; nobody can approve their own application. Approvers approve the full amount or reject with a reason.

4. When approved, payroll excuses that day's late and undertime, so you are credited the full required hours with no deduction. The attendance record keeps the original times and minutes. The excused minutes are capped at the amount approved: if the attendance is later corrected and the late or undertime increases, the extra minutes are still deducted unless a new incentive is filed and approved. Only approvals made before the cutoff's attendance deadline count for that payroll.

5. A pending application can be cancelled from your history. Filing and cancelling follow the cutoff filing deadline, and approval follows the approval deadline.

The payroll cutoff results show the excused time in **Incentive excused (hours)**. Recalculate open cutoff results after approvals to include them.

Deployment: apply `backend/sql/20261211_early_out_incentive_applications.sql` (or Alembic revision `e5f7a9b1c3d5`) before deploying the backend, then deploy the web and a new mobile build.

### 2.7 Request a missing-punch correction

1. On Dashboard choose + Apply for Attendance Correction. Select the work date, load the attendance and review the existing recorded punches.

2. Supply the actual missing punch, reason and any requested supporting reference. Submit and check the confirmation and subsequent review status.

Corrections are subject to schedule, attendance and cutoff eligibility. Existing punches are protected; if your situation cannot be filed or an existing punch needs changing, contact HR.

In HR Admin mode, choose **Edit clock-in / clock-out** on Dashboard, enter the employee number and work date, and load the attendance. Select **Edit punches**, enter the verified Philippine times and a reason, then save. HR Admins cannot edit their own attendance. This action edits completed, valid, unmerged attendance only, after the scheduled shift ends and before the attendance approval deadline; locked, finalized or processed cutoffs are blocked. Resolve pending corrections and overtime applications first. Original punches and the edit history are retained. Recalculate and review cutoff attendance before finalizing.

> Filing deadlines matter. A submitted request is not an approval. Check the application number and status, and follow up before the cutoff’s applicable deadlines.

### 2.8 HR Admin regularization candidates

In the HR Admin dashboard view, **Regularization candidates** appears in the review queue only when there are eligible active non-regular assignments. Select it to see employees, companies, org units, hire dates, six-month dates and days remaining or overdue. All non-regular employment types are included; the list is for HR review and does not change employment status.

In the HR Admin dashboard, open **Employees punched today**, choose the date, and select **Download CSV**. The download includes all loaded employees for that date, regardless of table search or page. Protect the exported attendance and location information.

Select a column heading to sort the candidate list; select it again to reverse the order.

An assignment appears starting 15 calendar days before its six-month date and remains until its employment type is changed to `REGULAR` or it is no longer active and current. Use **Refresh** after updating an assignment. The six-month date uses calendar months, with month-end dates adjusted to the last day of the target month.

The **Regularization candidates** count in the review queue shows how many assignments need review; there is no separate daily reminder banner, email or push notification.

### 2.9 Return an approved leave application

In the HR Admin or Supervisor dashboard review queue, open **Return approved leave for approval**, choose a date range and search. Select the application, enter the reason, then confirm **Return for approval**. HR Admin can return any employee's approved leave except their own. A Supervisor can retrieve and return only applications they personally approved, even if the employee is an HR Admin. Current team membership or a saved reviewer assignment alone does not grant return rights. Nobody can return their own application.

Select a column heading to sort the results across all pages. Changing the sort returns the list to its first page.

The application returns to pending and is assigned to the current eligible org-unit approver. If routing cannot be resolved, the return is blocked until HR corrects the organization setup. The paid leave charge is restored and the reason and reversal are recorded in the leave ledger. A new approval recalculates and charges the eligible paid amount again.

The action is blocked for payroll-posted leave, closed approval deadlines, finalized or locked cutoffs, or inconsistent leave ledger/entitlement records. If payroll or attendance results were already calculated but remain open, recalculate them after the return. Older applications with missing or inconsistent charge records require HR review rather than automatic reversal.

### 2.10 Return an approved overtime application

In the HR Admin or Supervisor dashboard review queue, open **Return approved overtime for approval**, choose the work-date range and search. This includes regular overtime, night overtime, night differential and rest-day work. Sort by selecting a column heading; sorting applies across all pages. HR Admin can return any employee's approved application except their own; a Supervisor can retrieve and return only applications they personally approved.

Select an application, enter a reason and confirm **Return for approval**. The application returns to pending and is assigned to the current eligible org-unit approver. Its approved payable minutes are cleared and attendance totals are recalculated without removing other approved overtime types. The return reason, actor and previous approved and payable minutes are recorded. Another HR Admin or the Supervisor who personally approved it must return an HR Admin's own application.

The action is blocked when routing or the employee's payroll cutoff cannot be resolved, another open application conflicts, attendance is locked or invalid, payroll is posted or exported, or the approval deadline or cutoff is closed. Recalculate affected payroll results if they were previously calculated and remain open.

For both modules, approvals made before per-application approver tracking was deployed remain HR Admin-only when the actual approver is unknown. The system does not guess from the last editor or current org chart. After a return and a new approval, only the new actual approver has Supervisor return rights.

Deployment: apply `backend/sql/2026_application_original_approvers.sql` or Alembic revision `c2e4a6b8d0f1` before deploying the updated backend. This adds nullable `approved_by_id` columns and indexes to leave and overtime applications; it does not backfill unverified historical approvers.

## 3. Approver workflows

### 3.1 Who receives a request

New employee requests use the employee’s current org-unit hierarchy to select one independent eligible manager. The manager’s own request moves to an eligible ancestor instead of self-approval. Units with approval disabled and excluded descendant branches are skipped. The chosen manager needs an active employee-linked account. A supervisor title alone does not assign approval authority.

The selected reviewer is saved at submission. Later org-chart changes do not automatically reassign existing pending requests. Older legacy-routed requests may use supervisor-based scope. If routing cannot find an approver, the request remains pending and unresolved; HR should correct the setup and use the routing alert recovery controls. A submission confirmation does not guarantee that routing was resolved.

### 3.2 Review requests

1. Sign in with the assigned approver account and select an available Supervisor or HR Admin dashboard view. On Dashboard, open the relevant team review: Leave, Overtime, Official business, Early-out incentives, Attendance corrections or Invalid attendance, as available. Team reviews do not appear in Employee view; Payroll Review there remains available for your own payroll.

To monitor return-to-work notices, open **Return-to-work notices** on Dashboard. Search by employee name or number, or filter by acknowledgement status. The list shows receipt time and the first valid clock-in strictly after receipt, with its corresponding clock-out, in Philippine time. Corrected punches take precedence; refresh to see later changes. Acknowledgement confirms receipt, not agreement or a return to work. HR Admins see their authorized company scope and supervisors/managers see their assigned team.

After the employee acknowledges the notice and HR verifies compliance, an authorized HR Admin can select **Confirm compliance**. This confirmation cannot be undone. The notice remains on the HR/supervisor monitoring list with its confirmation time but disappears from the employee's mobile notice list on its next refresh (up to five minutes, or when the app returns to the foreground). Attendance punches alone do not automatically confirm compliance.

For **Offline attendance review**, HR Admins can review other employees' pending events; org-unit approvers see only employees currently routed to them by the organization hierarchy. Nobody may approve their own punch. Identify the employee by code and user ID; a missing employee link is shown as **Unavailable**.

Select **View attendance** to see that employee's attendance records from seven days ago through today, by work date in Philippine time. Corrected clock times are identified; record status and break punches are also shown. Close and reopen the view to refresh it.

Verify the photo, action and original **Captured (Philippine time)** timestamp, enter review notes and select the confirmation checkbox. Choose either **Approve and apply to attendance** or **Disapprove - do not apply**. There is no separate mark-reviewed step.

Approval writes the punch at its captured time and succeeds only when it is linked to a valid attendance record. The review list is sorted by employee code and then captured date and time; search by employee code to narrow it. Approve each employee's related punches in captured-time order, starting with clock-in; when an earlier punch is still pending, the reason names it. An absence or other day without punches does not block the next offline punch. A reviewed offline clock-out can be applied to its original open shift even if a later shift has started. Conflicting punches on the original shift still block approval. If another punch was recorded after the phone last synced, the reason shows its time. Refresh Attendance In and Out to see it. A lost phone clock reference needs review only when the punch reached the server more than two minutes from its captured time; otherwise the server's clock confirms it. Approval may confirm a lost phone clock reference, but it does not bypass face, GPS, device, schedule, punch-sequence, duplicate or locked/finalized/processed-payroll checks. If the attendance record is already invalid or another check fails, the punch remains pending with its photo; resolve the underlying issue through HR.

Disapproval records the reviewer and reason without applying the punch. Both decisions remove the retained face photo and cannot be undone in this review. Previously closed reviews are not reopened; use HR corrections instead. Deploy the backend and web frontend together; stale web pages using the old review action must be refreshed. No database migration or employee mobile update is required.

2. Review the employee, date, request, reason and supporting information. For overtime and rest-day work, open Overtime; choose an approved amount in 15-minute increments up to the requested amount. The panel shows the automatic break and payable amount. An approver can waive the new break deduction by selecting **Waive automatic break** and entering a reason; this does not restore existing deductions. The deduction is allocated from the end of the approved period, including for rest-day night differential.

OT break decisions require database revision `a1b3d5f7c9e0`. For manually maintained databases, back up and apply `backend/sql/20261229_overtime_break_policy.sql` before deploying the backend and web frontend together. New rules apply when pending requests are approved; previously approved requests are not changed automatically. Update the employee mobile app to show the rounded request and payable estimate.

3. Select the appropriate approval or rejection action and save. A rejection reason is required for leave, overtime, rest-day work and official business. Attendance corrections require review notes; emergency schedule and schedule-upload rejections also require remarks. An emergency schedule for a past date cannot be approved while that attendance has a pending or approved overtime application: return approved overtime, reject it, approve the schedule, then have the employee refile. Overtime also cannot be approved above the amount currently calculated from attendance. Employees can see the reviewer's reason in their application history on the web and, for their mobile filing workflows, in the mobile app. Existing rejected applications may have no recorded reason.

Deployment for rejection reasons: tracked databases require Alembic revision `f6a8c0e2b4d6`. For an untracked database, back up and review the schema first, then use `backend/sql/manual_application_rejection_reasons.sql` with `psql -v ON_ERROR_STOP=1`; do not stamp or run Alembic against an untracked database without a separately reviewed migration plan. Apply the schema before deploying the backend and worker, then deploy the web and mobile updates.

4. For schedule batches use Timekeeping > Schedule Upload Approvals. Review the batch before deciding. Follow up on unresolved routing or errors with HR.

Approvers must finish before the approval deadline. Payroll approval is a separate role-controlled step and is not the employee’s org-unit request approval.

## 4. Initial configuration sequence

Complete the following in a test or controlled environment before the first live period. Effective dates, active status, company context and permissions must align. Not every optional setup applies to every company.

1. Create company, org-unit types, units, parent hierarchy and independent managers; configure approval settings and exclusions.

2. Configure locations, geofences and the holiday calendar; create payroll groups and the applicable work schedule templates and rest-day patterns.

3. Create employees and linked accounts; establish active employment assignments, organizational placement, payroll group, work locations, roles, face enrollment and schedules.

4. Configure leave types and employee entitlements. Create cutoff periods and filing/approval deadlines.

5. Enter employee compensation, earning rules, applicable benefits, deductions, loans and opening balances. Verify and activate the applicable statutory schedules and company parameters.

6. Run a small representative test with approved schedules, punches, filings, reviews, time totals and payroll. Compare results with an independently checked calculation before live processing.

## 5. Company and organization setup

### 5.1 Company and hierarchy

1. Navigate to Settings > Company Setup > Organization > Companies and create or update the company using its correct identifying information and active status.

2. Under Org Units, configure Org Unit Types and Operational Groups as needed. Create the company’s units, parent-child relationships, effective dates and manager employee.

3. On each unit review Manager is an approver and Excluded org units. Exclusions apply to the selected descendant branch for that manager; they do not disable the descendant manager. Save new units before adding exclusions.

4. Use Org chart to check hierarchy and manager placement. Verify that employee assignments point to the intended unit and that managers have active linked accounts.

> Missing managers, inactive units, invalid assignments or inactive manager accounts can leave requests unresolved. Do not assume an unrelated supervisor or administrator automatically receives a newly organization-routed request. HR can use Dashboard routing alerts to retry routing or assign an eligible independent manager after correction.

## 6. Locations, geofences and kiosks

1. Under Settings > Company Setup > Organization, create Location Types and Locations for the selected company. Configure each location’s required details and active status.

2. Under Geofences, configure the location boundary and permitted GPS accuracy according to company policy. Assign employees to appropriate locations through their employment assignment.

3. Enroll each employee’s face using the employee record’s Face Enrollment tab, subject to permissions and consent/policy.

4. For a shared browser kiosk, open the organization’s HTTPS kiosk address, enter a station name and request registration. A system administrator opens Settings > Kiosk Devices on another trusted browser, enters the pairing code, confirms the station and selects its active location.

5. On the station select Check approval, allow the camera and test identification and a punch using an authorized test employee. The pairing code expires after 15 minutes and can be renewed on the station.

Kiosk use requires an active employee and account, an effective assignment to the kiosk’s company and location, and successful face verification. Handle biometric data and kiosk access according to organizational policy.

### 6.1 Registered mobile devices

On the administrator dashboard, open **Pending device reviews** and select the three-dot button beside a request to show or hide that employee's approved devices before making a decision. The list includes approved browser and mobile registrations and identifies inactive devices. For each device, select **Retain** to leave it approved, or select **Revoke**, enter a reason, save and confirm to block its attendance access. The server verifies the current statuses and records each decision, actor, time and revocation reason in the database. These decisions are separate from the pending request; retaining a device does not change its status.

Deployment: tracked databases require Alembic revision `b2d4f6a8c0e1`. For an untracked database, back up and review the schema, then apply `backend/sql/20270101_device_review_decisions.sql` with `psql -v ON_ERROR_STOP=1` before deploying the backend and web frontend together.

System Admins can open **Settings > Registered Mobile Devices** to view Android and iOS registrations, including pending, approved, rejected and revoked devices. Search by employee code, employee name or device, or filter by registration status. The list includes device identifiers, app/OS versions and registration/last-seen times in Philippine time. Select **Refresh** for current server data.

To block a device, enter its revocation reason, select **Revoke device** and confirm the employee and device. The system records the reason, revocation time and acting administrator, and blocks subsequent attendance requests from that device. Existing attendance history is not deleted and the mobile app is not uninstalled. This page does not approve or re-enable devices; pending-registration reviews remain on the dashboard. Access to this list and its revocation action requires a currently active System Admin role on the server.

## 7. Employees, accounts and assignments

1. Open People > Employees and add the employee’s identity and contact details. The normal creation flow creates an initial employee account; a personal email is required. Review Enabled for use and record status.

2. Open the saved employee and maintain their employment assignment: company, org unit, effective dates, payroll group, supervisor and primary or additional locations as applicable. Avoid missing or ambiguous current assignments.

3. Use the Role tab, where permitted, to assign or maintain access. Role scope and dates do not replace the employment assignment or org-unit manager configuration.

4. Use Face Enrollment and Schedule tabs to complete attendance setup. Add leave entitlements and compensation separately where applicable.

HR administrators with the required permissions can use the account menu on Employees to import or export CSVs. Download the appropriate template, preview and fix errors before confirming. Profile imports skip existing employees; assignment and entitlement imports can replace matching records, while personal-information imports fill empty fields only. Review each import’s on-screen rules and protect exported personal information.

To download one employee's leave entitlements, open the employee and select the **Entitlements** tab, then choose **Download CSV** at the right of the tab bar. The button appears only on that tab. The file uses the same columns and leave units (days, hours or minutes) as the entitlement import, so it can be edited and uploaded back through **Import leave entitlements**.

## 8. Schedule and rest-day setup

### 8.1 Build templates and patterns

1. Navigate to Settings > Company Setup > Work Rules > Schedule Templates and choose New template. Enter code, name, schedule type, required work minutes, grace rules, minimum overtime and effective dates.

2. Configure overnight and overtime settings as appropriate. Add and expand schedule segments to specify work and paid or unpaid breaks, their times, day offsets and allowances. Save an active template after review.

3. Open Rest Day Patterns, create a code and name, set cycle length, and designate each cycle day as workday or rest day. Workdays may reference a template; rest days cannot. Save the active pattern.

### 8.2 Assign or upload schedules

1. In People > Employees, open the employee’s Schedule tab and add the assignment, effective dates, template, rest pattern and attendance mode where applicable. Review whether the assignment must be approved.

2. For bulk changes use Timekeeping > Schedule Uploads. Download template, populate the CSV and choose Check file. Correct all errors, review the preview and choose Submit schedules.

3. Check My uploads for batch status. In HR_ADMIN mode, enter the relevant active org-unit manager in supervisor_employee_code; the system creates batches per manager. If a batch would require multiple approvers, split the upload.

Company Parameters controls whether new direct assignments and upload batches require approval. If enabled, an independent eligible reviewer approves; if disabled, new assignments or uploads are automatically approved. Changing the setting does not approve existing pending items. Schedule credited mode credits scheduled time without punches; Punch required remains the default.

## 9. Leave and holiday setup

1. Under Settings > Company Setup > Work Rules > Leave Management, maintain the company’s active leave types, duration units, effective dates and relevant leave policy settings.

2. Add the appropriate employee leave entitlements through the employee/entitlement workflow, or use the permitted CSV import. Check balances and effective periods.

3. Under Settings > Company Setup > Payroll Setup > Calendar, maintain the applicable holiday calendar and dates. Link the intended calendar to the payroll group and schedule template where appropriate.

Verify holiday classifications, leave units and paid/unpaid treatment with HR before the period is calculated. Calendar and policy changes can affect time and payroll results.

Non-working holidays and rest days are excluded for every leave type; the legacy per-type exclusion settings no longer control this calculation. Older pending applications whose saved duration or daily breakdown differs from the current calculation must be reviewed and refiled before approval. Under Employee Entitlements, HR can open the read-only holiday leave review for potentially affected approved leave. It uses currently published calendars and assignments and cannot reconstruct missing historical data; review each result before any adjustment.

## 10. Payroll groups and cutoffs

### 10.1 Create a payroll group

1. Select the company, then open Payroll > Payroll Groups and add a payroll group.

2. Enter the code, name, pay frequency and rate type. Set standard minutes per day, annual divisor where applicable, rounding minutes and the holiday calendar. Review status and Active, then save.

The annual divisor is used to derive a daily equivalent for monthly-rated salary deductions. Confirm the value and rate basis against the company’s approved policy rather than copying an example.

### 10.2 Create a cutoff

1. Open Payroll > Payroll Cutoffs and select New cutoff. Choose the group; All Groups creates a separate matching cutoff for every active group in the selected company.

2. Enter or review cutoff code, period start, period end, pay date, status and Active. Explicitly choose First cutoff or Second cutoff when half-specific benefits, deductions, loans or statutory timing apply.

3. Set an employee filing deadline and approval deadline after the last cutoff day ends in Philippine time. Approval must be on or after filing; a filing deadline requires an approval deadline. If filing is blank, the approval deadline also applies to filing.

4. Save, review the displayed period and deadlines, and communicate them. Do not fill optional calculation version or export batch ID without an authorized operational reason.

> The exact deadline instant is still allowed; finalization requires the approval deadline to have passed. Finalized attendance and locked payroll close filing and approval windows.

## 11. Compensation and earning rules

1. Open Payroll > Management, select the company and payroll group, then choose Compensation.

2. Select an employee assigned to the group, enter the base rate, three-letter currency and effective dates, then choose Add base rate. Rates use the group’s monthly, daily or hourly basis and must cover the full cutoff; compensation dates must be covered by exactly one assignment.

3. Choose Earning rules. Enter and save the approved multiplier for each applicable component, including regular, overtime, holiday, rest-day and combined holiday/rest-day components.

Day and overtime multipliers represent the full pay rate. Night differential multipliers are premium-only additions: 0.10 represents a 10% differential, not a full rate of 1.10. Missing applicable combined rates can put payroll on HOLD. Have payroll review rates against current law and approved policy.

## 12. Benefits, deductions and loans

1. Define applicable Benefit Types and Deduction Types under Settings > Company Setup > Payroll Setup for the selected payroll group. Review category, tax treatment and other type settings.

2. In Payroll > Management, choose Benefits or Deductions. Set recurring employee entitlements or deductions, effective dates and cutoff timing, and enter any authorized per-cutoff items. Review employee, type and amount before saving.

3. Use Employee loans to maintain loan balances and repayment schedules when applicable. Check the employee, payment amount, start and cutoff timing; review restructure or retire actions carefully.

4. Maintain required tax-year opening balances when prior payroll or benefit information must be carried into the system. Reconcile amounts to approved source records.

For first/second cutoff timing, the cutoff designation must be set explicitly. Never infer the designation from calendar dates alone. Protect compensation and bank information.

## 13. Statutory schedules and company parameters

1. Open Settings > Statutory Setup > Contribution & Tax Schedules and select the company. Review SSS, PhilHealth, Pag-IBIG and withholding tax schedules and the contribution deduction timing.

2. Create or edit draft schedules and brackets with their effective dates and official source reference. Check all brackets, shares, caps, pay frequency and timing against current official issuances and organizational policy before activation.

   - To start a new rate table from an existing one, select any schedule (draft, active or retired) and click Copy to new draft. Accept or change the proposed start date (the day after the original's end date, or today if it has no end date). The copy keeps the program, settings, source reference and every bracket; edit only the rates that changed.
   - When you activate a draft, the currently active schedule for the same program (or the active withholding tax schedule) that overlaps it is automatically ended on the day before the new start date. The confirmation message names the schedule that will be ended and the date. Activation is rejected if an active schedule already starts on or after the new start date, or if the new start date falls on or before the end of a locked payroll cutoff.

3. Open Settings > Statutory Setup > Company Parameters. Review schedule assignment approval, regular-holiday attendance, 13th-month calculation and optional year-end withholding-tax reconciliation.

4. Save only after authorized review. Confirm the activated schedules cover the payroll dates and frequency. Review the selected company before changing any setting.

> Seeded schedules, where present, may be drafts or outdated. Do not assume seeded amounts are legally current. Employer contributions are shown separately and are not deducted from employee net pay.

## 14. Period-end attendance and time totals

1. Before the filing deadline, ask employees to complete punches and submit leave, overtime, rest-day work, official business and correction requests. Resolve missing or duplicate attendance through authorized workflows.

2. Before the approval deadline, have assigned reviewers decide pending items. HR should resolve routing alerts, invalid punches and appropriate schedule or attendance issues.

3. Open Payroll > Payroll Cutoffs for the correct company and group. On the applicable cutoff choose Calculate or Recalculate to create employee attendance/time totals. Open Results to review scheduled and paid time, exceptions, leave, overtime, holidays and rest-day categories.

4. Open Reports > Attendance Detail, select the cutoff, and review the underlying records and cutoff status. The Leave, Overtime & OB column includes leave applications even when separate daily leave records are unavailable; in that case, the displayed daily minutes are prorated estimates. Potential Regular OT and ND OT, on the page and in its CSV, are each rounded down to 15-minute increments; night differential is exact. Make necessary corrections and recalculate time totals before finalization. A cutoff results CSV contains time totals, not monetary payroll.

5. After the approval deadline has passed, an authorized HR user with attendance finalization permission selects Finalize attendance in Attendance Detail. The cutoff must have calculated attendance results. If you calculated the cutoff while Attendance Detail was already open, refresh the page so the result count updates; Finalize attendance stays disabled while the selected cutoff shows 0 attendance results. Confirm the finalization notice.

6. For semi-monthly payroll groups, process the first-half cutoff completely (time totals, attendance finalization and payroll calculation) before the second half, because second-half contributions depend on the first-half calculation.

> Finalized attendance cannot be changed or recalculated through the normal workflow. Payroll calculation uses saved finalized cutoff results; it does not recalculate attendance. Escalate errors after finalization to authorized administrators rather than assuming a payroll unlock alone reopens attendance.

## 15. Gross-to-net payroll calculation and approval

### 15.1 Calculate and review

1. Open Payroll > Management, select the company and payroll group, and choose Payroll calculation. Select the finalized cutoff.

2. Choose Calculate payroll. If a prior run exists and the cutoff is not locked, choose Recalculate payroll after authorized payroll setup corrections.

3. Review each employee’s gross pay, cash benefits, deductions, net pay, status and Calculation details. Reconcile a representative sample against approved time, compensation, rates, contributions and tax.

4. Investigate every HOLD message. Typical causes include missing full-period compensation, applicable earning rules, effective statutory schedules, tax-year opening balances, approved worked minutes or required cutoff designation. Correct the actual cause and recalculate, then verify every result is READY.

Monthly-rated base pay is allocated according to frequency; unpaid scheduled time can reduce it using the configured daily equivalent and standard minutes. Paid leave and approved official business count as covered scheduled time. Approved leave days are always part of the scheduled time, so paid leave cannot offset late, undertime or absences on other days, and unpaid leave is deducted. Work on a non-working special day or regular holiday is paid through its earning rule but never offsets late, undertime or absences on scheduled workdays. Daily and hourly rates use approved time minutes. Calculations depend on the configured rules and the particular employee’s facts.

### 15.2 Independent approval and lock

1. Ensure the approval deadline has passed, attendance is finalized, a current payroll calculation exists, the source time results remain valid, and every employee result is READY.

2. A separate authorized HR administrator, not the person who calculated the current payroll run, reviews the results and selects Approve and lock payroll. Confirm the prompt and the locked status.

3. Retain the approved review and follow the organization’s separate payment and accounting procedures. Do not assume a calculation or lock transfers money.

Approval locks the cutoff against recalculation and editing. An authorized administrator with system.manage may use Unlock for correction when necessary; this is audited. Follow the organization’s controlled correction process and review finalization and downstream effects before making changes.

### 15.3 View and print payslips

Payslips are built from the saved payroll calculation; opening a payslip never recalculates pay.

**HR (payroll.manage):**

1. Open Payroll > Management > Payroll calculation and select the payroll group and cutoff.

2. In the employee breakdown, choose Payslip on the employee’s row. The button appears once net pay has been calculated for that employee.

3. Review the payslip: company and payroll group, cutoff code, period, pay date, employee details (government numbers show only the last four characters), time summary, earnings (basic pay, unpaid-time deduction, overtime and premiums, taxable and non-taxable allowances), deductions (SSS, PhilHealth and Pag-IBIG employee shares, withholding tax, loans with the current remaining balance, other deductions), totals and net pay. Employer contributions and non-cash benefits are shown for information only and are not deducted.

4. Choose Print to print or save as PDF (A4). Only the payslip is printed. A payslip for a cutoff that is not yet approved carries a “DRAFT – not yet approved” watermark.

**Employees (payroll.read_own):**

1. Open Payroll Review with the Employee dashboard role.

2. For an approved (locked) cutoff, choose View payslip under the cutoff, then Print if needed.

Employees can see only their own payslip, and only after HR approves and locks the payroll for that cutoff. Before approval the payslip is not available to the employee. If payroll is unlocked for correction, the employee payslip becomes unavailable again until it is re-approved.

**Mobile app (HR/admin):** Employees can also view their approved payslips in the Magnus Attendance mobile app under Menu > ACCOUNT > Payslips (list of approved cutoffs with pay date and net pay; tap one for the full payslip, which can be shared as text). The same approval rule applies. This is switched off by default: set `MOBILE_PAYSLIP_ENABLED=true` in the server `.env` (next to the other `MOBILE_*` settings) and restart the backend (`docker compose up -d web`; production: `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d web`). Setting it back to `false` and restarting hides the menu item on the next app refresh and blocks payslip requests from the app; web self-service is not affected.

## 16. 13th-month and off-cycle payroll

### 16.1 Calculate 13th-month pay

1. Open Payroll > 13th-Month Calculation and select the company. Ensure eligible current READY payroll results exist.

2. Enter the tax year and the From and To dates of the last cutoff to include, then choose Calculate. Review the employee-level basic earned, 13th-month, exempt and taxable amounts.

The calculation includes eligible regular and paid-leave basic earnings; it excludes benefits, overtime, night differential and reimbursements. It creates or replaces the current calculation run and does not itself post payment.

### 16.2 Prepare and release off-cycle payroll

1. Open Payroll > Off-Cycle Payroll and select the company. Choose Incentive upload (CSV) or 13th-month pay, payroll group, eligible benefit type, proposed release date and optional notes.

2. For incentives, download the template and upload employee_no, amount and notes; review the rows and total. For 13th-month, select an available unpaid calculation. Create draft.

3. Open the run, review lines, tax and net amounts, and recalculate if appropriate. Submit for approval. An authorized reviewer approves or rejects with a reason.

4. After the actual release has occurred and is confirmed according to company controls, enter the actual release date and choose Mark as paid. Paid amounts then count toward year-to-date tax.

> Off-cycle 13th-month requires an active eligible one-time bonus benefit type with limited-exempt tax treatment. Review tax settings and benefit caps with payroll.

## 17. Reports, exports and security

### HR Analytics

Open **Reports > HR Analytics** (the last item), or use the shortcut on the HR Admin dashboard.
Select **HR_ADMIN** dashboard mode first. The menu, open workspace tab and report
are hidden in other modes, even if your account also has an HR_ADMIN role.
Only a current company-wide HR_ADMIN for the signed-in user's assigned company,
or a global HR_ADMIN, may access it. The company is fixed by the user's active
employee assignment; there is no company selector or system-admin bypass.

1. Choose one of the five report cards and the current or a previous month, then
   choose **Generate report**. Reports do not run automatically or change records.
2. Review the company, period, as-of date, reporting basis, KPI cards and charts.
   Expand a chart's exact values when needed. **Refresh saved data** bypasses the
   short 60-second cache; the generated timestamp shows the snapshot's age.
3. Search, sort and page through the detail tables. Export the KPI summary or each
   detail section separately as CSV, or choose **Print / Save PDF**. Exports and
   print include all rows, not only the current screen search/page. Treat them as
   confidential. Import employee numbers as Text in spreadsheet software.
4. Read the report notes. **Incomplete** means missing or inconsistent source
   data, not zero. Correct the source records through the normal authorized
   workflow, then refresh; this page does not edit employee data or calculate pay.

- **Headcount** counts distinct employees with dated ACTIVE assignments and shows
  organization mix, hires, separations and reconstructed month ends. Overlapping
  assignments count once. Historical records are not immutable snapshots; edits
  or disabled assignments can change prior months. Disabled profiles are flagged,
  not assumed separated.
- **Attendance Trends** uses saved work-date records through the as-of date.
  Absence requires an explicit absence record. Duplicate unmerged employee-days
  are flagged, not summed; missing records are not inferred absences.
- **Overtime** separates application hours from saved locked payroll cost.
  Rest-day work can contain a regular rest-day shift and is not pure OT. Costs
  use cutoff payment month, not application work month or actual payment status.
  Currencies are separate; night OT subset hours are not added twice.
- **Payroll Readiness** checks full periods of cutoffs paid in the selected month,
  including employees without saved calculations, missing/held/stale results,
  compensation coverage, time exceptions, attendance finalization and pending
  requests. This is a preflight check, not payroll approval or schedule recalculation.
- **Data Completeness** checks dated assignments/compensation and current saved
  profile fields for missing identifiers, payroll setup and within-company
  duplicate government IDs. It does not validate IDs with government agencies or
  export their values. Current profiles are not historical snapshots.

Attendance and OT application dates with ambiguous concurrent company assignments
are excluded. As-of is the earlier of Philippine today and the selected month end.

### Other reports and security

- Reports > Attendance Detail: inspect detailed records within your authorized scope and, with permission, finalize a cutoff after review.

- Reports > Attendance Summary by Org Unit: review organization totals where authorized. Reports > Payroll Calculation Review: review cutoff results within the permitted scope.

- Reports > Annual Tax Certificates (2316) is available in HR_ADMIN and EMPLOYEE modes. HR_ADMIN can review employees for an employer; EMPLOYEE mode is restricted to the signed-in employee and employers they worked for during the selected tax year. Draft summaries can be printed or saved as PDF only when there are no missing-data warnings. They are not reproductions of the official BIR form or filing advice; verify them against current BIR requirements before use.
- For employees hired during the selected tax year, HR_ADMIN must record the prior employer's name, TIN, address, taxable and non-taxable compensation, and tax withheld, or confirm there was no prior employer, in the report's detail panel. Until then, the draft cannot be printed. The prior-employer section appears on the draft for both modes. Tax-year opening balances (Payroll > Benefits, opening balance form) now also require prior gross compensation and prior employee contributions; balances saved before this change must be re-saved with these amounts before the 2316 draft can be printed. HR_ADMIN can also bulk-import opening balances from a CSV (employee_no, tax_year, taxable_income, tax_withheld, exempt_limited_benefits, gross_compensation, employee_contributions); each row replaces the current balance for that employee and year, and the whole file is rejected if any row is invalid or any employee number is unknown.

- Reports > Monthly Contributions and WTax is HR_ADMIN-only and always uses the signed-in user's latest active employee company assignment. The company cannot be selected; a current company-wide HR_ADMIN role for that company or a global HR_ADMIN role is required. Generate for the payment year/month, optionally filter the company's payroll groups, and choose All programs, SSS, PhilHealth, Pag-IBIG or WTax before printing or exporting CSV. EE and ER are employee and employer shares; ER is not deducted from employee pay. The summary uses saved current READY results from locked payroll cutoffs by pay date, plus withholding tax from PAID off-cycle runs by actual payment date. Missing or inconsistent saved data is marked Incomplete with warnings, not zero. This confidential payment-month summary is not an agency filing form or proof of actual remittance.

- Each monthly agency report includes its matching identifier from current employee personal details: SSS number, PhilHealth number, Pag-IBIG MID number or TIN (WTax). All programs shows all four on screen, in print and in CSV. Missing numbers show **Not recorded** and do not change the contribution amounts. These identifiers are current profile values, not historical snapshots; update them in the employee's personal details when necessary. Import these CSV columns as Text in spreadsheet software to preserve leading zeros.

- Payroll Cutoffs > Results displays employee codes and Download CSV exports them with confidential employee time totals only, not monetary payroll. Employee CSV and other settings downloads are also permission-controlled and may contain sensitive information.

- Tardiness Review is an HR_ADMIN preview; it does not automatically create or issue notices. Notice Templates can be uploaded and reviewed, but template activation alone does not issue a notice.

- System administrators can create a database backup from the account menu. Database downloads are unencrypted and cover the configured database, not uploaded files or other services. Use approved encrypted storage and an independent restore plan.

Use least-privilege access, avoid sharing accounts, verify recipients before distributing reports, and store payroll, employee and biometric information securely under company policy.

## 18. Troubleshooting and operational checklist

- A menu is missing: check the assigned permission, dashboard role, selected company and deployed version. Role preview does not grant access.

- A request has no approver: HR checks the current employee assignment, active org hierarchy, approver setting, exclusions and manager account, then retries routing from the alert. Already assigned pending routes do not automatically change after a manager change.

- No eligible attendance is shown: verify completed punches, schedule/rest-day classification, active cutoff and deadlines, and whether an open application already exists.

- An employee is missing from payroll: check active employment assignment, company, payroll group, effective dates, schedule and cutoff time results.

- Payroll is on HOLD: inspect the employee calculation details and correct the specific missing setup or source data before recalculation. Do not treat HOLD as a payable result.

- Calculate payroll is unavailable: check that attendance results were calculated, reviewed and finalized and that the cutoff is not locked.

- Finalize attendance is unavailable: hover over the button for the reason. Usually the selected cutoff has 0 attendance results (calculate it in Payroll Cutoffs, then refresh Attendance Detail), the attendance deadline has not passed, attendance is already finalized, or your role lacks attendance finalization permission.

- Approval is unavailable: check the deadline, attendance finalization, all READY results, approval permission and independent approver. Payroll cannot be approved by the person who calculated the current run.

- Unexpected result after finalization: stop and escalate. Preserve the audit trail and follow the authorized correction process; do not bypass locks or directly edit database records.

Period-end checklist: company and group confirmed; cutoff and deadlines confirmed; employee filings and approvals completed; routing alerts and exceptions resolved; time totals calculated and reviewed; attendance finalized; payroll calculated and all HOLDs cleared; independent approval obtained; payslips reviewed and released; outputs handled securely.
