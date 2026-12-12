import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import HTTPException

from fastapi import HTTPException
from pydantic import ValidationError

from app.payroll.infrastructure.tax_certificate_report_router import (
    PriorEmployerDeclaration,
    TaxCertificateReportActor,
    require_tax_certificate_report_access,
    save_prior_employer_declaration,
)


class _FakeSession:
    def __init__(self, employee_id):
        self.employee_id = employee_id

    async def scalar(self, *_args, **_kwargs):
        return self.employee_id


class _FakeUnitOfWork:
    def __init__(self, employee_id):
        self.session = _FakeSession(employee_id)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class TaxCertificateReportAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_employee_mode_returns_only_the_authorized_employee_identity(self):
        employee_id = uuid4()
        authorization_use_case = AsyncMock()
        authorization_use_case.execute.return_value = SimpleNamespace(
            role_codes=["EMPLOYEE"],
            permission_codes=["payroll.read_own"],
            employee_id=employee_id,
        )

        actor = await require_tax_certificate_report_access(
            dashboard_role_code="EMPLOYEE",
            claims={"email": "employee@example.com", "sub": str(uuid4())},
            authorization_use_case=authorization_use_case,
        )

        self.assertEqual(actor.employee_id, employee_id)
        self.assertEqual(actor.dashboard_role_code, "EMPLOYEE")

    async def test_employee_mode_resolves_linked_profile_for_former_employee(self):
        employee_id = uuid4()
        authorization_use_case = AsyncMock()
        authorization_use_case.execute.return_value = SimpleNamespace(
            role_codes=["EMPLOYEE"],
            permission_codes=["payroll.read_own"],
            employee_id=None,
        )

        actor = await require_tax_certificate_report_access(
            dashboard_role_code="EMPLOYEE",
            claims={"email": "employee@example.com", "sub": str(uuid4())},
            authorization_use_case=authorization_use_case,
            uow=_FakeUnitOfWork(employee_id),
        )

        self.assertEqual(actor.employee_id, employee_id)

    async def test_employee_mode_requires_own_payroll_permission(self):
        authorization_use_case = AsyncMock()
        authorization_use_case.execute.return_value = SimpleNamespace(
            role_codes=["EMPLOYEE"],
            permission_codes=[],
            employee_id=uuid4(),
        )

        with self.assertRaises(HTTPException) as error:
            await require_tax_certificate_report_access(
                dashboard_role_code="EMPLOYEE",
                claims={"email": "employee@example.com", "sub": str(uuid4())},
                authorization_use_case=authorization_use_case,
            )

        self.assertEqual(error.exception.status_code, 403)

    async def test_other_dashboard_roles_are_rejected(self):
        authorization_use_case = AsyncMock()
        authorization_use_case.execute.return_value = SimpleNamespace(
            role_codes=["SUPERVISOR"],
            permission_codes=["payroll.read_own"],
            employee_id=uuid4(),
        )

        with self.assertRaises(HTTPException) as error:
            await require_tax_certificate_report_access(
                dashboard_role_code="SUPERVISOR",
                claims={"email": "supervisor@example.com", "sub": str(uuid4())},
                authorization_use_case=authorization_use_case,
            )

        self.assertEqual(error.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()


class PriorEmployerDeclarationTests(unittest.IsolatedAsyncioTestCase):
    def test_prior_employer_requires_name_and_tin(self):
        with self.assertRaises(ValidationError):
            PriorEmployerDeclaration(has_prior_employer=True, employer_name="Acme")

    def test_no_prior_employer_clears_details(self):
        declaration = PriorEmployerDeclaration(
            has_prior_employer=False, employer_name="Acme", tax_withheld="100.00"
        )
        self.assertIsNone(declaration.employer_name)
        self.assertEqual(declaration.tax_withheld, 0)

    async def test_employee_mode_cannot_save_declaration(self):
        actor = TaxCertificateReportActor(
            user_id=uuid4(), employee_id=uuid4(), dashboard_role_code="EMPLOYEE"
        )
        with self.assertRaises(HTTPException) as raised:
            await save_prior_employer_declaration(
                payload=PriorEmployerDeclaration(has_prior_employer=False),
                employee_id=actor.employee_id,
                tax_year=2026,
                actor=actor,
                uow=_FakeUnitOfWork(None),
            )
        self.assertEqual(raised.exception.status_code, 403)
