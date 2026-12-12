from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # App & JWT Auth
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    DEBUG: bool = True
    REQUEST_LOGGING_ENABLED: bool = False
    REQUEST_LOG_DIRECTORY: str = "logs"
    ELASTICSEARCH_URL: str | None = None

    # Database Settings
    DB_NAME: str = "TimeKeepingDB"
    DB_USER: str = "postgres"
    DB_PASSWORD: str
    DB_HOST: str = "postgres_db"
    DB_PORT: int = 5432
    DATABASE_URL: str

    # Redis & Cache Settings
    REDIS_HOST: str = "redis"
    SUMMARY_CACHE_TTL: int = 120
    DASHBOARD_CACHE_REDIS_URL: str | None = None
    DASHBOARD_CACHE_TTL: int = 900
    CELERY_BEAT_CRON_MINUTE: str = "*/5"
    ABSENCE_STREAK_ALERTS_ENABLED: bool = True
    ABSENCE_STREAK_PUSH_ENABLED: bool = False
    EXPO_PUSH_ACCESS_TOKEN: str | None = None
    AUTOMATIC_NOTICES_ENABLED: bool = True
    NOTICE_SIGNATORY_NAME: str = "Human Resources Department"
    NOTICE_SIGNATORY_TITLE: str = "Authorized HR Signatory"
    NOTICE_SIGNATORY_CONTACT: str = "Human Resources Department"
    NOTICE_SIGNATURE_PNG_BASE64: str = ""

    # SMTP Settings
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str
    SMTP_PASS: str
    SMTP_FROM: str

    # Attendance clock-in policy
    ATTENDANCE_GEOFENCE_ENFORCE_DESKTOP: bool = True
    ATTENDANCE_KIOSK_ENABLED: bool = False
    ATTENDANCE_KIOSK_ALLOWED_IPS: str = ""
    ATTENDANCE_KIOSK_REQUIRED_ROLES: str = "admin"

    # Optional app update notices; set version and HTTPS URL together.
    MOBILE_ANDROID_LATEST_VERSION: str = ""
    MOBILE_ANDROID_UPDATE_URL: str = ""
    MOBILE_ANDROID_RELEASE_NOTES: str = ""
    MOBILE_IOS_LATEST_VERSION: str = ""
    MOBILE_IOS_UPDATE_URL: str = ""
    MOBILE_IOS_RELEASE_NOTES: str = ""
    # Shows payslips in the native mobile app; read at startup, so restart the backend after changing.
    MOBILE_PAYSLIP_ENABLED: bool = False

    # Face recognition: maximum embedding distance accepted as the same person (lower is stricter)
    FACE_MATCH_THRESHOLD: float = 0.5
    # A face punch is rejected when another employee is within this distance of the best match.
    FACE_MATCH_MARGIN: float = 0.05
    # Enrollment duplicate-identity flag: a capture at or below this distance from another employee's
    # sample needs HR approval. Separate from (and stricter than) FACE_MATCH_THRESHOLD so genuinely
    # different people are not blocked; attendance acceptance is unaffected by this setting.
    FACE_ENROLLMENT_CONFLICT_THRESHOLD: float = 0.30

    # Login lockout (identity.users.failed_login_count / locked_until)
    AUTH_MAX_FAILED_LOGIN_ATTEMPTS: int = 5
    AUTH_LOCKOUT_MINUTES: int = 15

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()