-- For existing untracked databases only. Mirrors Alembic revision b2d4f6a8c0e1.
-- Back up first and run with psql -v ON_ERROR_STOP=1.
BEGIN;
SET LOCAL lock_timeout = '10s';

DO $$
DECLARE tracked boolean;
BEGIN
    IF to_regclass('public.alembic_version') IS NOT NULL THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.alembic_version)' INTO tracked;
        IF tracked THEN
            RAISE EXCEPTION 'Use Alembic for this tracked database, not the manual script.';
        END IF;
    END IF;
    IF to_regclass('identity.devices') IS NULL OR to_regclass('identity.users') IS NULL
       OR to_regclass('hr.employees') IS NULL THEN
        RAISE EXCEPTION 'A required identity or employee table is missing.';
    END IF;
    IF to_regclass('identity.device_review_decisions') IS NOT NULL THEN
        RAISE EXCEPTION 'Device review decision table already exists; review the schema first.';
    END IF;
END $$;

CREATE TABLE identity.device_review_decisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pending_device_id uuid NOT NULL REFERENCES identity.devices(id),
    reviewed_device_id uuid NOT NULL REFERENCES identity.devices(id),
    employee_id uuid NOT NULL REFERENCES hr.employees(id),
    actor_id uuid NOT NULL REFERENCES identity.users(id),
    decision varchar(10) NOT NULL,
    reason text,
    decided_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_device_review_decision CHECK (decision IN ('RETAIN', 'REVOKE')),
    CONSTRAINT ck_device_review_reason CHECK (
        (decision = 'RETAIN' AND reason IS NULL) OR
        (decision = 'REVOKE' AND reason IS NOT NULL AND length(trim(reason)) > 0)
    )
);
CREATE INDEX ix_device_review_decisions_pending
    ON identity.device_review_decisions (pending_device_id, decided_at);
COMMIT;
