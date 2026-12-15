import unittest
from pathlib import Path

import psycopg2
from sqlalchemy.engine import make_url

from app.core.config import settings


class ManualReturnToWorkTemplateSqlTests(unittest.TestCase):
    def setUp(self):
        url = make_url(settings.DATABASE_URL).set(drivername="postgresql")
        self.connection = psycopg2.connect(url.render_as_string(hide_password=False))
        self.connection.autocommit = True
        self.addCleanup(self.connection.close)
        self.cursor = self.connection.cursor()
        self.addCleanup(self.cursor.close)
        self.cursor.execute(
            "CREATE TEMP TABLE notice_templates (module varchar(40) NOT NULL "
            "CONSTRAINT ck_notice_templates_module CHECK (module = 'TARDINESS'))"
        )
        self.cursor.execute("INSERT INTO pg_temp.notice_templates (module) VALUES ('TARDINESS')")
        script = (Path(__file__).resolve().parents[1] / "sql" / "manual_return_to_work_notice_templates.sql").read_text()
        self.script = script.replace("attendance.notice_templates", "pg_temp.notice_templates").replace(
            "public.alembic_version", "pg_temp.alembic_version",
        )

    def test_preserves_existing_templates_and_allows_new_module(self):
        self.cursor.execute(self.script)
        self.cursor.execute("INSERT INTO pg_temp.notice_templates (module) VALUES ('RETURN_TO_WORK')")
        self.cursor.execute("SELECT module FROM pg_temp.notice_templates ORDER BY module")
        self.assertEqual([row[0] for row in self.cursor.fetchall()], ["RETURN_TO_WORK", "TARDINESS"])
        with self.assertRaises(psycopg2.Error):
            self.cursor.execute(self.script)
        self.cursor.execute("ROLLBACK")

    def test_refuses_a_tracked_database(self):
        self.cursor.execute("CREATE TEMP TABLE alembic_version (version_num varchar(32) NOT NULL)")
        self.cursor.execute("INSERT INTO pg_temp.alembic_version VALUES ('c6f8a0b2d4e6')")
        with self.assertRaises(psycopg2.Error) as raised:
            self.cursor.execute(self.script)
        self.assertIn("Use Alembic", str(raised.exception))
        self.cursor.execute("ROLLBACK")
        self.cursor.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'pg_temp.notice_templates'::regclass AND conname = 'ck_notice_templates_module'"
        )
        self.assertEqual(self.cursor.fetchone()[0], "CHECK (((module)::text = 'TARDINESS'::text))")


class ReturnToWorkComplianceSqlTests(unittest.TestCase):
    def setUp(self):
        url = make_url(settings.DATABASE_URL).set(drivername="postgresql")
        self.connection = psycopg2.connect(url.render_as_string(hide_password=False))
        self.connection.autocommit = True
        self.addCleanup(self.connection.close)
        self.cursor = self.connection.cursor()
        self.addCleanup(self.cursor.close)
        self.cursor.execute("""
            CREATE TEMP TABLE users (id uuid PRIMARY KEY);
            CREATE TEMP TABLE issued_notices (id uuid PRIMARY KEY, module text NOT NULL, received_at timestamptz);
            INSERT INTO pg_temp.users VALUES ('00000000-0000-0000-0000-000000000001');
            INSERT INTO pg_temp.issued_notices VALUES
                ('00000000-0000-0000-0000-000000000002', 'RETURN_TO_WORK', NULL);
        """)
        script = (Path(__file__).resolve().parents[1] / "sql" / "20261215_return_to_work_compliance.sql").read_text()
        self.script = script.replace("attendance.issued_notices", "pg_temp.issued_notices").replace(
            "identity.users", "pg_temp.users",
        )

    def test_is_repeatable_and_requires_acknowledgement_and_hr_identity(self):
        self.cursor.execute(self.script)
        self.cursor.execute(self.script)
        self.cursor.execute("SELECT compliance_confirmed_at, compliance_confirmed_by FROM pg_temp.issued_notices")
        self.assertEqual(self.cursor.fetchone(), (None, None))
        update = (
            "UPDATE pg_temp.issued_notices SET compliance_confirmed_at = now(), "
            "compliance_confirmed_by = '00000000-0000-0000-0000-000000000001'"
        )
        with self.assertRaises(psycopg2.errors.CheckViolation):
            self.cursor.execute(update)
        self.cursor.execute("UPDATE pg_temp.issued_notices SET received_at = now()")
        self.cursor.execute(update)
        self.cursor.execute("SELECT compliance_confirmed_by FROM pg_temp.issued_notices")
        self.assertEqual(str(self.cursor.fetchone()[0]), "00000000-0000-0000-0000-000000000001")
        self.cursor.execute(self.script)


class ManualCreateNoticeTemplatesSqlTests(unittest.TestCase):
    def setUp(self):
        url = make_url(settings.DATABASE_URL).set(drivername="postgresql")
        if url.database != "notice_template_test":
            self.skipTest("Requires a disposable notice_template_test database.")
        self.connection = psycopg2.connect(url.render_as_string(hide_password=False))
        self.connection.autocommit = True
        self.addCleanup(self.connection.close)
        self.cursor = self.connection.cursor()
        self.addCleanup(self.cursor.close)
        self.cursor.execute("CREATE TEMP TABLE users (id uuid PRIMARY KEY)")
        script = (Path(__file__).resolve().parents[1] / "sql" / "manual_create_notice_templates.sql").read_text()
        self.script = (
            script.replace("attendance.notice_templates", "pg_temp.notice_templates")
            .replace("identity.users", "pg_temp.users")
            .replace("public.alembic_version", "pg_temp.alembic_version")
            .replace("to_regnamespace('attendance')", "pg_my_temp_schema()")
        )

    def test_creates_template_storage_with_required_constraints(self):
        self.cursor.execute(self.script)
        self.cursor.execute("INSERT INTO pg_temp.users VALUES ('00000000-0000-0000-0000-000000000001')")
        insert = (
            "INSERT INTO pg_temp.notice_templates (name, module, sanitized_html, is_active, created_by) "
            "VALUES ('Test', %s, 'test', %s, '00000000-0000-0000-0000-000000000001')"
        )
        self.cursor.execute(insert, ("TARDINESS", True))
        self.cursor.execute(insert, ("RETURN_TO_WORK", True))
        self.cursor.execute(insert, ("RETURN_TO_WORK", False))
        for module, active in (("INVALID", False), ("RETURN_TO_WORK", True)):
            with self.subTest(module=module), self.assertRaises(psycopg2.Error):
                self.cursor.execute(insert, (module, active))
        with self.assertRaises(psycopg2.Error):
            self.cursor.execute(self.script)
        self.cursor.execute("ROLLBACK")
        self.cursor.execute("SELECT COUNT(*) FROM pg_temp.notice_templates")
        self.assertEqual(self.cursor.fetchone()[0], 3)

    def test_refuses_a_tracked_database_without_creating_a_table(self):
        self.cursor.execute("CREATE TEMP TABLE alembic_version (version_num varchar(32) NOT NULL)")
        self.cursor.execute("INSERT INTO pg_temp.alembic_version VALUES ('c6f8a0b2d4e6')")
        with self.assertRaises(psycopg2.Error) as raised:
            self.cursor.execute(self.script)
        self.assertIn("Use Alembic", str(raised.exception))
        self.cursor.execute("ROLLBACK")
        self.cursor.execute("SELECT to_regclass('pg_temp.notice_templates')")
        self.assertIsNone(self.cursor.fetchone()[0])

    def test_refuses_missing_users_without_creating_a_table(self):
        self.cursor.execute("DROP TABLE pg_temp.users")
        with self.assertRaises(psycopg2.Error) as raised:
            self.cursor.execute(self.script)
        self.assertIn("users table is missing", str(raised.exception))
        self.cursor.execute("ROLLBACK")
        self.cursor.execute("SELECT to_regclass('pg_temp.notice_templates')")
        self.assertIsNone(self.cursor.fetchone()[0])


class IssuedNoticeAutomationSqlTests(unittest.TestCase):
    def setUp(self):
        url = make_url(settings.DATABASE_URL).set(drivername="postgresql")
        self.connection = psycopg2.connect(url.render_as_string(hide_password=False))
        self.connection.autocommit = True
        self.addCleanup(self.connection.close)
        self.cursor = self.connection.cursor()
        self.addCleanup(self.cursor.close)
        self.cursor.execute("""
            CREATE TEMP TABLE users (id uuid PRIMARY KEY);
            CREATE TEMP TABLE employees (id uuid PRIMARY KEY);
            CREATE TEMP TABLE companies (id uuid PRIMARY KEY);
            CREATE TEMP TABLE notice_templates (id uuid PRIMARY KEY, module varchar(40), is_active boolean);
            CREATE TEMP TABLE tardiness_cases (id uuid PRIMARY KEY);
            CREATE TEMP TABLE attendance_records (
                user_id uuid, work_date date, is_absent boolean, record_status text
            );
            CREATE TEMP TABLE issued_notices (
                id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                case_id uuid NOT NULL,
                issued_by uuid NOT NULL,
                rendered_html text NOT NULL,
                received_at timestamptz,
                due_at timestamptz,
                CONSTRAINT uq_issued_notice_case UNIQUE (case_id)
            );
            INSERT INTO issued_notices (case_id, issued_by, rendered_html, received_at, due_at)
            VALUES (gen_random_uuid(), gen_random_uuid(), '<p>Immutable notice</p>',
                '2026-12-01T08:00:00Z', '2026-12-06T08:00:00Z');
        """)
        script = (Path(__file__).resolve().parents[1] / "sql" / "20261201_issued_notice_automation.sql").read_text()
        self.script = (
            script.replace("attendance.", "pg_temp.")
            .replace("hr.employees", "pg_temp.employees")
            .replace("identity.users", "pg_temp.users")
            .replace("core.companies", "pg_temp.companies")
            .replace("public.alembic_version", "pg_temp.alembic_version")
        )

    def test_upgrades_missing_storage_preserves_receipt_and_is_rerunnable(self):
        self.cursor.execute("SELECT id, rendered_html, received_at, due_at FROM pg_temp.issued_notices")
        before = self.cursor.fetchone()
        self.cursor.execute(self.script)
        self.cursor.execute("SELECT id, rendered_html, received_at, due_at FROM pg_temp.issued_notices")
        self.assertEqual(self.cursor.fetchone(), before)
        self.cursor.execute("SELECT module, absence_alert_id FROM pg_temp.issued_notices")
        self.assertEqual(self.cursor.fetchone(), ("TARDINESS", None))
        self.cursor.execute("""
            INSERT INTO pg_temp.users VALUES (gen_random_uuid());
            INSERT INTO pg_temp.employees VALUES (gen_random_uuid());
            INSERT INTO pg_temp.companies VALUES (gen_random_uuid());
            INSERT INTO pg_temp.absence_streak_alerts
                (employee_id, company_id, first_absence_date, second_absence_date, third_absence_date)
            SELECT e.id, c.id, '2026-12-01', '2026-12-02', '2026-12-03'
            FROM pg_temp.employees e CROSS JOIN pg_temp.companies c;
            INSERT INTO pg_temp.absence_streak_dismissals (alert_id, user_id)
            SELECT a.id, u.id FROM pg_temp.absence_streak_alerts a CROSS JOIN pg_temp.users u;
            INSERT INTO pg_temp.issued_notices (absence_alert_id, module, rendered_html)
            SELECT id, 'RETURN_TO_WORK', '<p>Return to work</p>' FROM pg_temp.absence_streak_alerts;
            ALTER TABLE pg_temp.issued_notices ALTER COLUMN module DROP NOT NULL;
            UPDATE pg_temp.issued_notices SET module = NULL WHERE absence_alert_id IS NOT NULL;
        """)
        self.cursor.execute(self.script)
        self.cursor.execute("SELECT module FROM pg_temp.issued_notices ORDER BY module")
        self.assertEqual([row[0] for row in self.cursor.fetchall()], ["RETURN_TO_WORK", "TARDINESS"])
        self.cursor.execute("SELECT count(*) FROM pg_temp.absence_streak_dismissals")
        self.assertEqual(self.cursor.fetchone()[0], 1)

    def test_refuses_a_tracked_database_without_creating_storage(self):
        self.cursor.execute("CREATE TEMP TABLE alembic_version (version_num varchar(32) NOT NULL)")
        self.cursor.execute("INSERT INTO pg_temp.alembic_version VALUES ('c6f8a0b2d4e6')")
        with self.assertRaises(psycopg2.Error) as raised:
            self.cursor.execute(self.script)
        self.assertIn("Use Alembic", str(raised.exception))
        self.cursor.execute("ROLLBACK")
        self.cursor.execute("SELECT to_regclass('pg_temp.absence_streak_alerts')")
        self.assertIsNone(self.cursor.fetchone()[0])

    def test_creates_a_missing_base_notice_workflow_with_all_api_columns(self):
        self.cursor.execute("""
            DROP TABLE pg_temp.issued_notices;
            DROP TABLE pg_temp.tardiness_cases;
            DROP TABLE pg_temp.notice_templates;
        """)
        self.cursor.execute(self.script)
        from app.attendance.infrastructure.notice_models import NoticeModel

        columns = ", ".join(NoticeModel.__table__.columns.keys())
        self.cursor.execute(f"SELECT {columns} FROM pg_temp.issued_notices")
        self.assertEqual(self.cursor.fetchall(), [])
        self.cursor.execute(self.script)
        self.cursor.execute("SELECT count(*) FROM pg_temp.issued_notices")
        self.assertEqual(self.cursor.fetchone()[0], 0)

    def test_invalid_existing_module_rolls_back_the_whole_upgrade(self):
        self.cursor.execute("ALTER TABLE pg_temp.issued_notices ADD COLUMN module varchar(40)")
        self.cursor.execute("UPDATE pg_temp.issued_notices SET module = 'INVALID'")
        with self.assertRaises(psycopg2.Error):
            self.cursor.execute(self.script)
        self.cursor.execute("ROLLBACK")
        self.cursor.execute("SELECT to_regclass('pg_temp.absence_streak_alerts')")
        self.assertIsNone(self.cursor.fetchone()[0])
        self.cursor.execute(
            "SELECT count(*) FROM pg_attribute WHERE attrelid = 'pg_temp.issued_notices'::regclass "
            "AND attname = 'absence_alert_id' AND NOT attisdropped"
        )
        self.assertEqual(self.cursor.fetchone()[0], 0)
        self.cursor.execute("SELECT module, rendered_html FROM pg_temp.issued_notices")
        self.assertEqual(self.cursor.fetchone(), ("INVALID", "<p>Immutable notice</p>"))
