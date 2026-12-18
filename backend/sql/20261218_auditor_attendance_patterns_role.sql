BEGIN;

INSERT INTO identity.roles (
    role_code, role_name, description, scope_type, is_system_role, is_active
)
VALUES (
    'AUDITOR',
    'Auditor',
    'Read-only attendance pattern review within authorized employment companies.',
    'COMPANY',
    false,
    true
)
ON CONFLICT (role_code) DO NOTHING;

COMMIT;
