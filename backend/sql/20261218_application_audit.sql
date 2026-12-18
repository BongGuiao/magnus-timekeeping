-- migration:statement
BEGIN;
-- migration:statement
CREATE TABLE IF NOT EXISTS core.application_audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    resource_type varchar(50) NOT NULL,
    resource_id uuid NOT NULL,
    company_id uuid,
    employee_id uuid,
    employee_code text,
    employee_name text,
    actor_id uuid,
    actor_code text,
    actor_name text,
    action varchar(30) NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    before_values jsonb NOT NULL DEFAULT '{}',
    after_values jsonb NOT NULL DEFAULT '{}',
    changed_fields text[] NOT NULL DEFAULT '{}'
);
-- migration:statement
CREATE INDEX IF NOT EXISTS ix_application_audit_company_resource
ON core.application_audit_events (company_id, resource_type, resource_id, occurred_at DESC, id DESC);
-- migration:statement
CREATE INDEX IF NOT EXISTS ix_application_audit_company_action_time
ON core.application_audit_events (company_id, action, occurred_at);
-- migration:statement
CREATE OR REPLACE FUNCTION core.application_audit_company(
    subject uuid, first_day date, last_day date
) RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT CASE WHEN count(DISTINCT company_id) = 1 AND bool_or(
        effective_from <= first_day
        AND (effective_to IS NULL OR effective_to >= last_day)
        AND (separation_date IS NULL OR separation_date >= last_day)
    ) THEN (array_agg(DISTINCT company_id))[1] END
    FROM hr.employment_assignments
    WHERE employee_id = subject AND is_active
      AND effective_from <= last_day
      AND (effective_to IS NULL OR effective_to >= first_day)
      AND (separation_date IS NULL OR separation_date >= first_day)
$$;
-- migration:statement
CREATE OR REPLACE FUNCTION core.capture_application_audit()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    previous jsonb := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) ELSE '{}'::jsonb END;
    current_values jsonb := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) ELSE to_jsonb(OLD) END;
    old_snapshot jsonb;
    new_snapshot jsonb;
    fields text[] := string_to_array(TG_ARGV[3], ',');
    changed text[];
    old_status text := previous ->> TG_ARGV[4];
    new_status text := current_values ->> TG_ARGV[4];
    subject uuid;
    company uuid;
    old_company uuid;
    old_subject uuid;
    old_first_day date;
    old_last_day date;
    first_day date;
    last_day date;
    actor uuid := nullif(current_setting('magnus.audit_actor', true), '')::uuid;
    actor_code text;
    actor_name text;
    employee_code text;
    employee_name text;
    event_action text;
    return_reason text;
BEGIN
    SELECT coalesce(jsonb_object_agg(key, value), '{}'::jsonb) INTO old_snapshot
    FROM jsonb_each(previous) WHERE key = ANY(fields);
    SELECT coalesce(jsonb_object_agg(key, value), '{}'::jsonb) INTO new_snapshot
    FROM jsonb_each(current_values) WHERE key = ANY(fields);
    SELECT coalesce(array_agg(field ORDER BY field), '{}'::text[]) INTO changed
    FROM unnest(fields) field
    WHERE old_snapshot -> field IS DISTINCT FROM new_snapshot -> field;
    IF TG_OP = 'UPDATE' AND cardinality(changed) = 0 THEN RETURN NEW; END IF;
    IF TG_ARGV[0] = 'invalid_attendance'
       AND coalesce(old_status, '') <> 'INVALID' AND coalesce(new_status, '') <> 'INVALID'
    THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;

    IF TG_ARGV[1] = 'user_id' THEN
        SELECT employee_id INTO subject FROM identity.users WHERE id = (current_values ->> 'user_id')::uuid;
    ELSE
        subject := (current_values ->> TG_ARGV[1])::uuid;
    END IF;
    IF TG_ARGV[2] = 'start_at' THEN
        first_day := ((current_values ->> 'start_at')::timestamptz AT TIME ZONE 'Asia/Manila')::date;
        last_day := (((current_values ->> 'end_at')::timestamptz - interval '1 microsecond') AT TIME ZONE 'Asia/Manila')::date;
    ELSIF TG_ARGV[2] = 'requested_start_at' THEN
        first_day := (current_values ->> 'attendance_date')::date;
        last_day := first_day;
    ELSIF TG_ARGV[2] = 'submitted_at' THEN
        first_day := ((current_values ->> 'submitted_at')::timestamptz AT TIME ZONE 'Asia/Manila')::date;
        last_day := first_day;
    ELSE
        first_day := (current_values ->> TG_ARGV[2])::date;
        last_day := first_day;
    END IF;
    company := core.application_audit_company(subject, first_day, last_day);
    -- Uploads may contain employees from several companies; their full batch is withheld.
    IF TG_ARGV[0] = 'schedule_upload_batch' THEN
        SELECT CASE WHEN count(*) > 0 AND count(company_id) = count(*)
                    AND count(DISTINCT company_id) = 1
               THEN (array_agg(DISTINCT company_id))[1] END INTO company
        FROM schedule.schedule_upload_batch_rows WHERE batch_id = (current_values ->> 'id')::uuid;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF TG_ARGV[0] = 'schedule_upload_batch' THEN
            SELECT company_id INTO old_company FROM core.application_audit_events
            WHERE resource_type = TG_ARGV[0] AND resource_id = (current_values ->> 'id')::uuid
            ORDER BY id DESC LIMIT 1;
        ELSE
            IF TG_ARGV[1] = 'user_id' THEN
                SELECT employee_id INTO old_subject FROM identity.users WHERE id = (previous ->> 'user_id')::uuid;
            ELSE
                old_subject := (previous ->> TG_ARGV[1])::uuid;
            END IF;
            IF TG_ARGV[2] = 'start_at' THEN
                old_first_day := ((previous ->> 'start_at')::timestamptz AT TIME ZONE 'Asia/Manila')::date;
                old_last_day := (((previous ->> 'end_at')::timestamptz - interval '1 microsecond') AT TIME ZONE 'Asia/Manila')::date;
            ELSIF TG_ARGV[2] = 'requested_start_at' THEN
                old_first_day := (previous ->> 'attendance_date')::date;
                old_last_day := old_first_day;
            ELSE
                old_first_day := (previous ->> TG_ARGV[2])::date;
                old_last_day := old_first_day;
            END IF;
            old_company := core.application_audit_company(old_subject, old_first_day, old_last_day);
        END IF;
        IF old_company IS DISTINCT FROM company THEN old_snapshot := '{}'::jsonb; END IF;
    END IF;
    SELECT employee_no, coalesce(nullif(preferred_name, ''), concat_ws(' ', first_name, middle_name, last_name, suffix))
    INTO employee_code, employee_name FROM hr.employees WHERE id = subject;
    SELECT e.employee_no,
           coalesce(nullif(e.preferred_name, ''), nullif(concat_ws(' ', e.first_name, e.middle_name, e.last_name, e.suffix), ''), u.username)
    INTO actor_code, actor_name
    FROM identity.users u LEFT JOIN hr.employees e ON e.id = u.employee_id WHERE u.id = actor;

    event_action := CASE
        WHEN TG_OP = 'DELETE' THEN 'DELETED'
        WHEN TG_OP = 'INSERT' AND new_status IN ('PENDING', 'PENDING_APPROVAL', 'INVALID') THEN 'SUBMITTED'
        WHEN TG_OP = 'INSERT' THEN 'CREATED'
        WHEN previous ->> 'is_active' = 'true' AND current_values ->> 'is_active' = 'false' THEN 'ARCHIVED'
        WHEN old_status IS DISTINCT FROM new_status AND new_status IN ('APPROVED', 'REJECTED', 'CANCELLED') THEN new_status
        WHEN old_status = 'APPROVED' AND new_status IN ('PENDING', 'PENDING_APPROVAL') THEN 'RETURNED'
        WHEN old_status IS DISTINCT FROM new_status AND new_status IN ('PENDING', 'PENDING_APPROVAL', 'INVALID') THEN 'SUBMITTED'
        WHEN TG_ARGV[0] = 'invalid_attendance' AND old_status = 'INVALID' AND new_status = 'VALID' THEN 'APPROVED'
        ELSE 'EDITED'
    END;
    IF event_action = 'RETURNED' AND TG_ARGV[0] = 'overtime_application' THEN
        SELECT reason INTO return_reason FROM attendance.overtime_approval_returns
        WHERE application_id = (current_values ->> 'id')::uuid
          AND returned_at >= transaction_timestamp()
        ORDER BY returned_at DESC, id DESC LIMIT 1;
        new_snapshot := new_snapshot || jsonb_build_object('return_reason', return_reason);
    END IF;
    IF event_action = 'RETURNED' AND TG_ARGV[0] = 'leave_application' THEN
        SELECT remarks INTO return_reason FROM leave_mgmt.leave_ledger
        WHERE reference_type = 'LEAVE_APPLICATION'
          AND reference_id = (current_values ->> 'id')::uuid
          AND transaction_type = 'LEAVE_REVERSAL' AND posted_at >= transaction_timestamp()
        ORDER BY posted_at DESC, id DESC LIMIT 1;
        new_snapshot := new_snapshot || jsonb_build_object('return_reason', return_reason);
    END IF;
    IF TG_OP = 'DELETE' THEN new_snapshot := '{}'::jsonb; END IF;
    INSERT INTO core.application_audit_events (
        resource_type, resource_id, company_id, employee_id, employee_code, employee_name,
        actor_id, actor_code, actor_name, action, before_values, after_values, changed_fields
    ) VALUES (
        TG_ARGV[0], (current_values ->> 'id')::uuid, company, subject, employee_code, employee_name,
        actor, actor_code, actor_name, event_action, old_snapshot, new_snapshot, changed
    );
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END
$$;
-- migration:statement
DO $$
DECLARE
    item record;
BEGIN
    FOR item IN SELECT * FROM (VALUES
      ('attendance.overtime_applications', 'overtime_application', 'employee_id', 'requested_start_at', 'status',
       'application_no,employee_id,attendance_date,requested_start_at,requested_end_at,requested_minutes,supervisor_approved_minutes,final_payable_minutes,overtime_type,reason,rejection_reason,work_accomplished,status,created_at,created_by,approved_by_id,is_active,official_business_request_id'),
      ('attendance.official_business_requests', 'official_business_request', 'employee_id', 'start_at', 'status',
       'request_no,employee_id,start_at,end_at,destination,purpose,client_name,jo_reference,requested_minutes,approved_minutes,rejection_reason,status,created_at,created_by,is_active'),
      ('leave_mgmt.leave_applications', 'leave_application', 'employee_id', 'start_at', 'status',
       'application_no,employee_id,start_at,end_at,leave_type_id,duration_type,requested_minutes,paid_minutes,unpaid_minutes,reason,rejection_reason,status,submitted_at,approved_at,approved_by_id,cancelled_at,created_at,created_by,is_active'),
      ('attendance.correction_requests', 'attendance_correction', 'employee_id', 'work_date', 'status',
       'employee_id,user_id,work_date,original_clock_in_at,original_clock_out_at,requested_clock_in_at,requested_clock_out_at,reason,supporting_reference,status,created_at,reviewed_at,reviewed_by,review_notes'),
      ('schedule.emergency_schedule_requests', 'emergency_schedule_request', 'employee_id', 'work_date', 'status',
       'employee_id,work_date,schedule_template_id,reason,status,requested_at,requested_by,reviewed_at,reviewed_by,review_remarks'),
      ('attendance.early_out_incentive_applications', 'early_out_incentive', 'employee_id', 'work_date', 'status',
       'application_no,employee_id,work_date,late_minutes,undertime_minutes,approved_minutes,job_order_reference,accomplishment_remarks,rejection_reason,status,approved_at,approved_by_id,created_at,created_by,is_active'),
      ('schedule.schedule_upload_batches', 'schedule_upload_batch', 'supervisor_employee_id', 'submitted_at', 'status',
       'batch_no,supervisor_employee_id,file_name,row_count,status,submitted_at,uploaded_by,reviewed_at,reviewed_by,review_remarks'),
      ('attendance.attendance_records', 'invalid_attendance', 'user_id', 'work_date', 'record_status',
       'user_id,work_date,clock_in_at,clock_out_at,corrected_clock_in_at,corrected_clock_out_at,correction_reason,record_status,approved_at,approved_by_id,created_at')
    ) AS source(table_name, resource, employee_field, work_field, status_field, fields)
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS capture_application_audit ON %s', item.table_name);
        EXECUTE format(
            'CREATE TRIGGER capture_application_audit AFTER INSERT OR UPDATE OR DELETE ON %s '
            'FOR EACH ROW EXECUTE FUNCTION core.capture_application_audit(%L,%L,%L,%L,%L)',
            item.table_name, item.resource, item.employee_field, item.work_field, item.fields, item.status_field
        );
    END LOOP;
END
$$;
-- migration:statement
CREATE OR REPLACE FUNCTION core.reject_application_audit_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Application audit history is append-only.';
END
$$;
-- migration:statement
DROP TRIGGER IF EXISTS application_audit_immutable ON core.application_audit_events;
-- migration:statement
CREATE TRIGGER application_audit_immutable
BEFORE UPDATE OR DELETE OR TRUNCATE ON core.application_audit_events
FOR EACH STATEMENT EXECUTE FUNCTION core.reject_application_audit_mutation();
-- migration:statement
COMMIT;
