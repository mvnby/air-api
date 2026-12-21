import ipaddress
from urllib.parse import urlsplit

from dotenv import load_dotenv
from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.runtime_controls import (
    RuntimeControlDecision,
    resolve_single_active_control,
)
from core.integration_credential_keyring import (
    IntegrationCredentialKeyring,
    InvalidIntegrationCredentialKeyring,
    build_integration_credential_keyring,
)
from core.storefront_signing_keyring import (
    InvalidStorefrontSigningKeyring,
    StorefrontSigningKeyring,
    build_storefront_signing_keyring,
    canonical_public_site_hostname,
)

load_dotenv()


def _redact_settings_validation_error(error: ValidationError) -> ValidationError:
    line_errors = error.errors(include_url=False)
    for line_error in line_errors:
        line_error["input"] = "[redacted]"
    return ValidationError.from_exception_data(
        error.title,
        line_errors,
        hide_input=True,
    )


class Settings(BaseSettings):
    # Override to false to pause fractional service writes without disabling
    # whole-ruble writes or cent-aware reads.
    EXACT_SERVICE_MONEY_WRITES_ENABLED: bool = True
    # Bot Settings
    BOT_TOKEN: str = ""
    BOT_ACCESS_BACKEND: str = "database"
    BOT_API_TOKEN: str = ""
    BOT_API_BASE_URL: str = "http://app:8000/api/internal/bot/v1"
    BOT_API_TIMEOUT_SECONDS: float = 5.0
    MANAGER_BASE_URL: str = "https://api.mvn.by/manager"
    CONNECTOR_PUBLIC_BASE_URL: str = "https://api.mvn.by"
    CONNECTOR_ENABLED: bool = True
    # Exact ChatGPT file delivery hosts verified by the client pilot. Empty
    # disables the exact-host path; arbitrary CDN suffixes/wildcards are forbidden.
    CONNECTOR_CHATGPT_FILE_HOSTS: list[str] = []
    # Separately reviewed opt-in for the native OpenAI regional file-storage
    # namespace. Exact operator hosts remain available for other verified paths.
    CONNECTOR_OPENAI_REGIONAL_FILES_ENABLED: bool = False
    CONNECTOR_REDIRECT_URIS: list[str] = [
        "https://chatgpt.com/connector_platform_oauth_redirect"
    ]
    BOT_TASK_TIMEZONE: str = "Europe/Minsk"
    BOT_VOICE_TRANSCRIPTION_ENABLED: bool = False
    # Personal recordings have their own opt-in and credential; bot enablement
    # never starts this source. Limits are fixed in the call contract.
    CALL_RECORDINGS_ENABLED: bool = False
    # Private pilot access is independent of pipeline enablement and staff role.
    # Empty means nobody can read, connect or process personal recordings.
    CALL_RECORDINGS_PILOT_STAFF_IDS: list[int] = []

    @field_validator("CALL_RECORDINGS_PILOT_STAFF_IDS")
    @classmethod
    def _validate_call_recordings_pilot_staff_ids(cls, value: list[int]) -> list[int]:
        if any(staff_id <= 0 for staff_id in value):
            raise ValueError("Call recording pilot staff IDs must be positive")
        return sorted(set(value))

    CALL_RECORDINGS_TRANSCRIPTION_API_URL: str = "https://api.groq.com/openai/v1/audio/transcriptions"
    CALL_RECORDINGS_TRANSCRIPTION_API_KEY: str = ""
    CALL_RECORDINGS_TRANSCRIPTION_MODEL: str = "whisper-large-v3-turbo"
    CALL_RECORDINGS_GOOGLE_CREDENTIALS_FILE: str = ""
    CALL_RECORDINGS_GOOGLE_PROJECT_ID: str = ""
    CALL_RECORDINGS_GOOGLE_BUCKET: str = ""
    CALL_RECORDINGS_GOOGLE_LOCATION: str = "eu"
    CALL_RECORDINGS_GOOGLE_MODEL: str = "chirp_3"
    CALL_RECORDINGS_OPENAI_API_KEY: str = Field(default="", repr=False, exclude=True)
    CALL_RECORDINGS_OPENAI_CONNECTION_ID: int = 0
    CALL_RECORDINGS_OPENAI_VALID_UNTIL: str = ""
    CALL_RECORDINGS_SONIOX_API_KEY: str = ""
    CALL_RECORDINGS_SONIOX_MODEL: str = "stt-async-v5"
    CALL_RECORDINGS_SONIOX_API_BASE_URL: str = "https://api.soniox.com"
    CALL_RECORDINGS_OAUTH_REDIRECT_URI: str = ""
    BOT_VOICE_TRANSCRIPTION_API_URL: str = (
        "https://api.groq.com/openai/v1/audio/transcriptions"
    )
    BOT_VOICE_TRANSCRIPTION_API_KEY: str = ""
    BOT_VOICE_TRANSCRIPTION_MODEL: str = "whisper-large-v3-turbo"
    BOT_VOICE_TRANSCRIPTION_TIMEOUT_SECONDS: float = 30.0
    ADMIN_IDS: str = ""
    ADMIN_ID: int = 0
    SECRET_KEY: str
    ENVIRONMENT: str = "local"
    APP_ROLE: str = "primary"
    # Keep synchronized with Cloudflare's published origin ranges:
    # https://www.cloudflare.com/ips/
    PROXY_TRUSTED_HOSTS: str = (
        "127.0.0.1,::1,172.16.0.0/12,"
        "173.245.48.0/20,103.21.244.0/22,103.22.200.0/22,103.31.4.0/22,"
        "141.101.64.0/18,108.162.192.0/18,190.93.240.0/20,188.114.96.0/20,"
        "197.234.240.0/22,198.41.128.0/17,162.158.0.0/15,104.16.0.0/13,"
        "104.24.0.0/14,172.64.0.0/13,131.0.72.0/22,2400:cb00::/32,"
        "2606:4700::/32,2803:f800::/32,2405:b500::/32,2405:8100::/32,"
        "2a06:98c0::/29,2c0f:f248::/32"
    )

    @field_validator("PROXY_TRUSTED_HOSTS")
    @classmethod
    def _validate_proxy_trusted_hosts(cls, value: str) -> str:
        hosts = [item.strip() for item in str(value or "").split(",") if item.strip()]
        if not hosts:
            raise ValueError(
                "PROXY_TRUSTED_HOSTS must contain at least one host or network"
            )
        if "*" in hosts:
            raise ValueError("PROXY_TRUSTED_HOSTS must not trust every source")
        canonical_hosts: list[str] = []
        for host in hosts:
            try:
                if "/" in host:
                    network = ipaddress.ip_network(host, strict=False)
                    if network.prefixlen == 0:
                        raise ValueError("trust-all network is not allowed")
                    canonical_hosts.append(network.with_prefixlen)
                else:
                    canonical_hosts.append(ipaddress.ip_address(host).compressed)
            except ValueError as exc:
                raise ValueError(
                    "PROXY_TRUSTED_HOSTS accepts only IP addresses and networks"
                ) from exc
        return ",".join(canonical_hosts)

    @property
    def proxy_trusted_hosts(self) -> list[str]:
        return [item for item in self.PROXY_TRUSTED_HOSTS.split(",") if item]

    # CORS Settings
    @property
    def CORS_ORIGINS(self) -> list[str]:
        if self.ENVIRONMENT == "production":
            return [
                "https://mvn.by",
                "https://dev.mvn.by",
            ]
        return [
            "https://mvn.by",
            "https://dev.mvn.by",
            "http://localhost:4321",
            "http://localhost:3000",
        ]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    # HTTP Basic Auth
    ADMIN_USERNAME: str
    ADMIN_PASSWORD: str

    @property
    def admin_list(self) -> list[int]:
        ids = []
        seen = set()
        if self.ADMIN_IDS:
            for raw_id in self.ADMIN_IDS.split(","):
                value = raw_id.strip()
                if not value:
                    continue
                admin_id = int(value)
                if admin_id in seen:
                    continue
                seen.add(admin_id)
                ids.append(admin_id)
        if self.ADMIN_ID and int(self.ADMIN_ID) not in seen:
            ids.append(int(self.ADMIN_ID))
        return ids

    def is_admin_user(self, user_id: int | None) -> bool:
        return user_id is not None and int(user_id) in self.admin_list

    # Database Settings
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "air_conditioners"

    # DATABASE_URL can be set directly or will be constructed from POSTGRES_* vars
    DATABASE_URL: str = ""

    def __init__(self, **kwargs):
        redacted_error: ValidationError | None = None
        try:
            super().__init__(**kwargs)
        except ValidationError as error:
            redacted_error = _redact_settings_validation_error(error)
        if redacted_error is not None:
            raise redacted_error from None
        # If DATABASE_URL not provided, construct it from POSTGRES_* settings
        if not self.DATABASE_URL:
            self.DATABASE_URL = f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

    # Static Files
    STATIC_DIR: str = "static"
    UPLOAD_DIR: str = "static/uploads"
    PUBLIC_SITE_URL: str = "https://mvn.by"
    # Host-scoped runtime keyring for trusted storefront SSR/proxy services.
    # The JSON is secret-bearing and deliberately excluded from repr. The four
    # historical pair fields remain only for a bounded canonical-host migration.
    STOREFRONT_CONTEXT_SIGNING_KEYRING_JSON: str = Field(
        default="",
        repr=False,
        exclude=True,
    )
    STOREFRONT_CONTEXT_SIGNING_KEY_ID: str = ""
    STOREFRONT_CONTEXT_SIGNING_SECRET: str = Field(
        default="",
        repr=False,
        exclude=True,
    )
    STOREFRONT_CONTEXT_PREVIOUS_SIGNING_KEY_ID: str = ""
    STOREFRONT_CONTEXT_PREVIOUS_SIGNING_SECRET: str = Field(
        default="",
        repr=False,
        exclude=True,
    )
    STOREFRONT_CONTEXT_LEGACY_ALLOWED_HOSTS: str = ""
    STOREFRONT_CONTEXT_MAX_AGE_SECONDS: int = 300
    STOREFRONT_CONTEXT_MAX_BODY_BYTES: int = 20 * 1024 * 1024
    STOREFRONT_CONTEXT_REQUIRE_SIGNED_REQUESTS: bool = False
    # Emergency rollback compatibility for the historical seven-field v1
    # envelope. It is accepted for GET/HEAD/OPTIONS only and stays off by
    # default; all writes require the eight-field v2 envelope.
    STOREFRONT_CONTEXT_ALLOW_LEGACY_V1_READS: bool = False
    # Comma-separated upstream API host allowlist. Blank keeps the safe
    # environment-specific defaults used by production and local smoke tests.
    STOREFRONT_CONTEXT_API_HOSTS: str = ""

    @property
    def storefront_context_api_hosts(self) -> tuple[str, ...]:
        configured = tuple(
            item.strip()
            for item in self.STOREFRONT_CONTEXT_API_HOSTS.split(",")
            if item.strip()
        )
        if configured:
            return configured
        if self.ENVIRONMENT == "production":
            return ("api.mvn.by", "localhost", "127.0.0.1")
        return (
            "api.mvn.by",
            "localhost",
            "127.0.0.1",
            "testserver",
            "test",
            "app",
        )

    @field_validator("STOREFRONT_CONTEXT_MAX_AGE_SECONDS")
    @classmethod
    def _validate_storefront_context_max_age(cls, value: int) -> int:
        normalized = int(value)
        if normalized < 30 or normalized > 900:
            raise ValueError(
                "STOREFRONT_CONTEXT_MAX_AGE_SECONDS must be between 30 and 900"
            )
        return normalized

    @field_validator("STOREFRONT_CONTEXT_MAX_BODY_BYTES")
    @classmethod
    def _validate_storefront_context_max_body_bytes(cls, value: int) -> int:
        normalized = int(value)
        if normalized < 1024 or normalized > 64 * 1024 * 1024:
            raise ValueError(
                "STOREFRONT_CONTEXT_MAX_BODY_BYTES must be between 1 KiB and 64 MiB"
            )
        return normalized

    @model_validator(mode="after")
    def _validate_storefront_context_keyring(self):
        try:
            keyring = self.storefront_context_signing_keyring
        except InvalidStorefrontSigningKeyring as exc:
            raise ValueError(f"Storefront signing keyring is invalid: {exc}") from None
        if self.STOREFRONT_CONTEXT_REQUIRE_SIGNED_REQUESTS:
            if not keyring.enabled:
                raise ValueError(
                    "Signed storefront requests cannot be required without a signing keyring"
                )
            try:
                canonical_hostname = canonical_public_site_hostname(
                    self.PUBLIC_SITE_URL
                )
            except InvalidStorefrontSigningKeyring as exc:
                raise ValueError(
                    f"Signed storefront requests require a valid PUBLIC_SITE_URL: {exc}"
                ) from None
            if not keyring.has_primary_for(canonical_hostname):
                raise ValueError(
                    "Signed storefront requests require a primary key for the "
                    "canonical PUBLIC_SITE_URL host"
                )
        if self.STOREFRONT_CONTEXT_ALLOW_LEGACY_V1_READS and not any(
            key.legacy_v1_read_compatible for key in keyring.keys
        ):
            raise ValueError(
                "Legacy storefront v1 reads require a canonical legacy signing key"
            )
        return self

    @property
    def storefront_context_signing_keyring(self) -> StorefrontSigningKeyring:
        return build_storefront_signing_keyring(
            raw_json=self.STOREFRONT_CONTEXT_SIGNING_KEYRING_JSON,
            legacy_primary_key_id=self.STOREFRONT_CONTEXT_SIGNING_KEY_ID,
            legacy_primary_secret=self.STOREFRONT_CONTEXT_SIGNING_SECRET,
            legacy_previous_key_id=(self.STOREFRONT_CONTEXT_PREVIOUS_SIGNING_KEY_ID),
            legacy_previous_secret=(self.STOREFRONT_CONTEXT_PREVIOUS_SIGNING_SECRET),
            legacy_allowed_hosts=(self.STOREFRONT_CONTEXT_LEGACY_ALLOWED_HOSTS),
            public_site_url=self.PUBLIC_SITE_URL,
        )

    # Product media storage. Default stays local so CI/deploy do not require
    # R2/S3 secrets unless PRODUCT_MEDIA_STORAGE_PROVIDER is changed.
    PRODUCT_MEDIA_STORAGE_PROVIDER: str = "local"
    PRODUCT_MEDIA_LOCAL_VARIANT_DIR: str = "media/products/variants"
    PRODUCT_MEDIA_LOCAL_VARIANT_PUBLIC_PREFIX: str = "/media/products/variants"
    PRODUCT_MEDIA_S3_BUCKET: str = ""
    PRODUCT_MEDIA_S3_ENDPOINT_URL: str = ""
    PRODUCT_MEDIA_S3_REGION: str = "auto"
    PRODUCT_MEDIA_S3_ACCESS_KEY_ID: str = ""
    PRODUCT_MEDIA_S3_SECRET_ACCESS_KEY: str = ""
    PRODUCT_MEDIA_S3_PUBLIC_BASE_URL: str = ""
    PRODUCT_MEDIA_S3_KEY_PREFIX: str = "products/variants"
    PRODUCT_MEDIA_S3_CACHE_CONTROL: str = "public, max-age=31536000, immutable"

    # Generic media storage for articles, media library, order attachments and
    # other non-product files. S3/R2 settings fall back to PRODUCT_MEDIA_S3_*
    # inside the storage adapter when these values are left empty.
    MEDIA_STORAGE_PROVIDER: str = "local"
    MEDIA_LOCAL_DIR: str = "media"
    MEDIA_LOCAL_PUBLIC_PREFIX: str = "/media"
    MEDIA_S3_BUCKET: str = ""
    MEDIA_S3_ENDPOINT_URL: str = ""
    MEDIA_S3_REGION: str = "auto"
    MEDIA_S3_ACCESS_KEY_ID: str = ""
    MEDIA_S3_SECRET_ACCESS_KEY: str = ""
    MEDIA_S3_PUBLIC_BASE_URL: str = ""
    MEDIA_S3_KEY_PREFIX: str = ""
    MEDIA_S3_CACHE_CONTROL: str = "public, max-age=31536000, immutable"

    # Customer, installation and warranty evidence is private. In production
    # use a dedicated non-public bucket; never expose a public base URL.
    SERVICE_ATTACHMENT_STORAGE_PROVIDER: str = "local"
    SERVICE_ATTACHMENT_LOCAL_DIR: str = "private_media/service-attachments"
    SERVICE_ATTACHMENT_S3_BUCKET: str = ""
    SERVICE_ATTACHMENT_S3_ENDPOINT_URL: str = ""
    SERVICE_ATTACHMENT_S3_REGION: str = "auto"
    SERVICE_ATTACHMENT_S3_ACCESS_KEY_ID: str = ""
    SERVICE_ATTACHMENT_S3_SECRET_ACCESS_KEY: str = ""
    SERVICE_ATTACHMENT_S3_KEY_PREFIX: str = "service-attachments"
    SERVICE_ATTACHMENT_ACCESS_TTL_SECONDS: int = 300
    SERVICE_ATTACHMENT_MAX_SIZE_BYTES: int = 25 * 1024 * 1024

    # Native CRM documents use an explicit DOCX-to-PDF adapter. Empty keeps
    # Google/legacy documents operational while native issuing reports a clear
    # unavailable state instead of silently emitting DOCX without PDF.
    DOCUMENT_PDF_CONVERTER_URL: str = ""
    DOCUMENT_PDF_CONVERTER_TIMEOUT_SECONDS: float = 30.0

    # External order uploads require a local ClamAV daemon in production.
    EXTERNAL_DOCUMENT_CLAMD_UNIX_SOCKET: str = ""

    @model_validator(mode="after")
    def _validate_private_attachment_storage(self):
        if not self.is_production:
            return self
        provider = str(self.SERVICE_ATTACHMENT_STORAGE_PROVIDER or "").strip().lower()
        if provider != "r2":
            raise ValueError(
                "Production service attachments require SERVICE_ATTACHMENT_STORAGE_PROVIDER=r2 "
                "and a dedicated private bucket"
            )
        required = {
            "SERVICE_ATTACHMENT_S3_BUCKET": self.SERVICE_ATTACHMENT_S3_BUCKET,
            "SERVICE_ATTACHMENT_S3_ENDPOINT_URL": self.SERVICE_ATTACHMENT_S3_ENDPOINT_URL,
            "SERVICE_ATTACHMENT_S3_ACCESS_KEY_ID": self.SERVICE_ATTACHMENT_S3_ACCESS_KEY_ID,
            "SERVICE_ATTACHMENT_S3_SECRET_ACCESS_KEY": self.SERVICE_ATTACHMENT_S3_SECRET_ACCESS_KEY,
        }
        missing = [
            name for name, value in required.items() if not str(value or "").strip()
        ]
        if missing:
            raise ValueError(
                "Production private attachment storage is missing: "
                + ", ".join(missing)
            )

        endpoint = self.SERVICE_ATTACHMENT_S3_ENDPOINT_URL.strip()
        try:
            parsed_endpoint = urlsplit(endpoint)
            parsed_endpoint.port
        except ValueError:
            parsed_endpoint = None
        if (
            parsed_endpoint is None
            or parsed_endpoint.scheme.lower() != "https"
            or not parsed_endpoint.hostname
            or parsed_endpoint.username is not None
            or parsed_endpoint.password is not None
            or parsed_endpoint.query
            or parsed_endpoint.fragment
            or any(char.isspace() for char in endpoint)
        ):
            raise ValueError(
                "Production private attachment storage endpoint must be a credential-free HTTPS URL"
            )

        private_bucket = self.SERVICE_ATTACHMENT_S3_BUCKET.strip().casefold()
        shared_bucket_settings = [
            name
            for name, value in (
                ("MEDIA_S3_BUCKET", self.MEDIA_S3_BUCKET),
                ("PRODUCT_MEDIA_S3_BUCKET", self.PRODUCT_MEDIA_S3_BUCKET),
            )
            if str(value or "").strip().casefold() == private_bucket
        ]
        if shared_bucket_settings:
            raise ValueError(
                "Production private attachment bucket must differ from: "
                + ", ".join(shared_bucket_settings)
            )
        return self

    PRODUCT_MEDIA_ORIGINAL_SOURCE_PROVIDER: str = "local"
    PRODUCT_MEDIA_LOCAL_ORIGINAL_DIR: str = "media/products/shared"
    PRODUCT_MEDIA_LOCAL_ORIGINAL_PUBLIC_PREFIX: str = "/media/products/shared"
    PRODUCT_MEDIA_ORIGINAL_S3_KEY_PREFIX: str = "products/shared"
    MEDIA_WORKER_TOKEN: str = ""

    # Logging
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = "logs/app.log"

    # Automation
    SCHEDULER_INTERVAL: int = 6  # hours
    SCHEDULER_ENABLED: bool | None = None
    BOT_ENABLED: bool | None = None
    BOT_DROP_PENDING_UPDATES: bool = False
    API_READY_ENABLED: bool | None = None
    DB_BOOTSTRAP_ENABLED: bool | None = None
    READINESS_REQUIRE_WRITABLE_DB: bool = True
    RUNTIME_DB_LOCKS_ENABLED: bool = True
    RUNTIME_LOCK_RETRY_SECONDS: int = 15

    @field_validator("BOT_ACCESS_BACKEND", mode="before")
    @classmethod
    def _validate_bot_access_backend(cls, value: object) -> str:
        normalized = str(value or "").strip().lower()
        if normalized not in {"database", "api"}:
            raise ValueError("BOT_ACCESS_BACKEND must be database or api")
        return normalized

    @model_validator(mode="after")
    def _validate_bot_api_runtime(self):
        if self.BOT_ACCESS_BACKEND != "api":
            return self
        if not self.BOT_API_TOKEN.strip():
            raise ValueError("BOT_API_TOKEN is required when BOT_ACCESS_BACKEND=api")

        parsed = urlsplit(self.BOT_API_BASE_URL.strip())
        if self.ENVIRONMENT == "production":
            if parsed.scheme != "https":
                raise ValueError("production Bot API access requires an HTTPS base URL")
            if parsed.hostname in {"app", "app-blue", "app-green"}:
                raise ValueError(
                    "production Bot API access requires a stable host across blue-green slots"
                )
        return self

    # Durable communications runtime. The process is deliberately inert unless
    # this immutable deployment gate is explicitly enabled. A second, database-
    # backed off/canary/all control is evaluated by the runtime after it proves
    # primary ownership.
    COMMUNICATIONS_WORKER_ENABLED: bool = False
    # Full website-event delivery requires a second immutable rollout key.
    # Canary mode remains available while this is false.
    COMMUNICATIONS_WORKER_ALLOW_ALL_MODE: bool = False
    COMMUNICATIONS_WORKER_POLL_SECONDS: float = 1.0
    COMMUNICATIONS_WORKER_HEARTBEAT_SECONDS: float = 10.0
    COMMUNICATIONS_WORKER_LOCK_RETRY_SECONDS: float = 2.0
    COMMUNICATIONS_WORKER_LOCK_CHECK_SECONDS: float = 3.0
    COMMUNICATIONS_WORKER_DB_PROBE_TIMEOUT_SECONDS: float = 5.0
    COMMUNICATIONS_WORKER_FENCING_SECONDS: float = 60.0
    COMMUNICATIONS_WORKER_SHUTDOWN_SECONDS: float = 15.0
    COMMUNICATIONS_WORKER_PROVIDER_TIMEOUT_SECONDS: float = 10.0
    COMMUNICATIONS_WORKER_PROVIDER_CLOSE_SECONDS: float = 5.0
    COMMUNICATIONS_WORKER_LEASE_SECONDS: int = 90
    TELEGRAM_TENDER_TOPIC_IDS: dict[int, int] = Field(default_factory=dict)

    @field_validator("TELEGRAM_TENDER_TOPIC_IDS")
    @classmethod
    def _validate_telegram_tender_topics(cls, value: dict[int, int]) -> dict[int, int]:
        if any(chat <= 0 or topic <= 0 for chat, topic in value.items()):
            raise ValueError("Telegram tender topics require positive private chat and topic IDs")
        return value

    # Dedicated durable catalog cache invalidation consumer. It is separate
    # from the communications dispatcher and remains inert until enabled on
    # the single-active scheduler runtime.
    CATALOG_INVALIDATION_WORKER_ENABLED: bool = False
    # Explicit activation: only future canonical MVN mutations are enqueued.
    INDEXNOW_ENABLED: bool = False
    CATALOG_INVALIDATION_WORKER_POLL_SECONDS: float = 2.0
    CATALOG_INVALIDATION_WORKER_LEASE_SECONDS: int = 120
    CATALOG_INVALIDATION_WORKER_RECOVERY_LIMIT: int = 100

    @field_validator("CATALOG_INVALIDATION_WORKER_POLL_SECONDS")
    @classmethod
    def _validate_catalog_invalidation_poll_seconds(cls, value: float) -> float:
        normalized = float(value)
        if normalized < 0.1 or normalized > 300:
            raise ValueError(
                "CATALOG_INVALIDATION_WORKER_POLL_SECONDS must be between 0.1 and 300"
            )
        return normalized

    @field_validator("CATALOG_INVALIDATION_WORKER_LEASE_SECONDS")
    @classmethod
    def _validate_catalog_invalidation_lease_seconds(cls, value: int) -> int:
        normalized = int(value)
        if normalized < 30 or normalized > 3600:
            raise ValueError(
                "CATALOG_INVALIDATION_WORKER_LEASE_SECONDS must be between 30 and 3600"
            )
        return normalized

    @field_validator("CATALOG_INVALIDATION_WORKER_RECOVERY_LIMIT")
    @classmethod
    def _validate_catalog_invalidation_recovery_limit(cls, value: int) -> int:
        normalized = int(value)
        if normalized < 1 or normalized > 1000:
            raise ValueError(
                "CATALOG_INVALIDATION_WORKER_RECOVERY_LIMIT must be between 1 and 1000"
            )
        return normalized

    @field_validator(
        "SCHEDULER_ENABLED",
        "BOT_ENABLED",
        "API_READY_ENABLED",
        "DB_BOOTSTRAP_ENABLED",
        mode="before",
    )
    @classmethod
    def _blank_runtime_switch_is_unset(cls, value: object) -> object | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def scheduler_control_decision(self) -> RuntimeControlDecision:
        return resolve_single_active_control(
            app_role=self.APP_ROLE,
            explicit_enabled=self.SCHEDULER_ENABLED,
            env_var_name="SCHEDULER_ENABLED",
            process_label="scheduler loops",
        )

    @property
    def bot_control_decision(self) -> RuntimeControlDecision:
        return resolve_single_active_control(
            app_role=self.APP_ROLE,
            explicit_enabled=self.BOT_ENABLED,
            env_var_name="BOT_ENABLED",
            process_label="Telegram bot polling",
        )

    @property
    def api_ready_control_decision(self) -> RuntimeControlDecision:
        return resolve_single_active_control(
            app_role=self.APP_ROLE,
            explicit_enabled=self.API_READY_ENABLED,
            env_var_name="API_READY_ENABLED",
            process_label="public API traffic",
        )

    @property
    def db_bootstrap_control_decision(self) -> RuntimeControlDecision:
        return resolve_single_active_control(
            app_role=self.APP_ROLE,
            explicit_enabled=self.DB_BOOTSTRAP_ENABLED,
            env_var_name="DB_BOOTSTRAP_ENABLED",
            process_label="database bootstrap",
        )

    # Monitoring
    SENTRY_DSN: str = ""
    SENTRY_TRACES_SAMPLE_RATE: float = 0.1
    SENTRY_PROFILES_SAMPLE_RATE: float = 0.0

    @field_validator("SENTRY_TRACES_SAMPLE_RATE", "SENTRY_PROFILES_SAMPLE_RATE")
    @classmethod
    def _validate_sentry_sample_rate(cls, value: float) -> float:
        normalized = float(value)
        if normalized < 0 or normalized > 1:
            raise ValueError("Sentry sample rates must be between 0 and 1")
        return normalized

    # AI integrations
    # Transitional source only, until the system owner imports it into Manager.
    # A persisted connection (including disabled/empty) permanently takes priority.
    DEEPSEEK_TOKEN: str = ""
    DEEPSEEK_MODEL: str = "deepseek-v4-flash"
    CONTRACT_REVIEW_MODEL: str = "deepseek-v4-pro"
    DEEPSEEK_API_URL: str = "https://api.deepseek.com/chat/completions"
    GOOGLE_VISION_CREDENTIALS_FILE: str = ""
    GOOGLE_VISION_PROJECT_ID: str = ""

    # Dashboard analytics. The OAuth token is environment-only and must never
    # be persisted in tenant/storefront records. Every storefront, including
    # the canonical system storefront, must have an exact fail-closed mapping
    # in the form {"tenant_id:storefront_id": counter_id}.
    DASHBOARD_METRIKA_OAUTH_TOKEN: str = ""
    DASHBOARD_METRIKA_STOREFRONT_COUNTERS_JSON: str = "{}"
    DASHBOARD_METRIKA_TIMEOUT_SECONDS: float = Field(default=5.0, ge=0.1, le=15.0)
    DASHBOARD_METRIKA_CACHE_TTL_SECONDS: int = Field(default=300, ge=5, le=3600)
    ANALYTICS_PROVIDER_TIMEOUT_SECONDS: float = Field(default=8.0, ge=0.1, le=30.0)
    ANALYTICS_PROVIDER_CACHE_TTL_SECONDS: int = Field(default=900, ge=30, le=86400)
    GOOGLE_OAUTH_REDIRECT_URI: str = ""
    GOOGLE_DOCUMENT_DRIVE_OAUTH_REDIRECT_URI: str = ""
    GOOGLE_ADS_DEVELOPER_TOKEN: str = Field(default="", repr=False, exclude=True)
    # Shared encryption boundary for persisted analytics and document-drive
    # credentials. During the bounded rollout, write_mode=legacy keeps old
    # runtimes compatible while every new runtime can read both historical
    # node keys. The secret-bearing JSON is always excluded from repr/dumps.
    INTEGRATION_CREDENTIAL_KEYRING_JSON: str = Field(
        default="",
        repr=False,
        exclude=True,
    )

    @field_validator("INTEGRATION_CREDENTIAL_KEYRING_JSON")
    @classmethod
    def _validate_integration_credential_keyring(cls, value: str) -> str:
        try:
            build_integration_credential_keyring(str(value or ""))
        except InvalidIntegrationCredentialKeyring as exc:
            raise ValueError(f"Integration credential keyring is invalid: {exc}") from None
        return str(value or "")

    @property
    def integration_credential_keyring(self) -> IntegrationCredentialKeyring:
        return build_integration_credential_keyring(
            self.INTEGRATION_CREDENTIAL_KEYRING_JSON
        )

    # GitHub Actions (for Turbo Rebuilds)
    GITHUB_TOKEN: str = ""
    GITHUB_OWNER: str = "mvnby"
    GITHUB_REPO: str = "air-api"
    WEB_REBUILD_GITHUB_OWNER: str = "mvnby"
    WEB_REBUILD_GITHUB_REPO: str = "mvn-web"
    WEB_REBUILD_GITHUB_REF: str = "main"
    WEB_REBUILD_CALLBACK_TOKEN: str = ""

    # Destructive restore is intentionally disabled by default. Enabling this
    # switch is only one part of the restore runbook: traffic must also be
    # drained and a single active control-plane process must be guaranteed.
    BACKUP_RESTORE_ENABLED: bool = False

    # Mail integration (Yandex Mail by default)
    MAIL_IMAP_HOST: str = "imap.yandex.ru"
    MAIL_IMAP_PORT: int = 993
    MAIL_IMAP_TIMEOUT_SECONDS: int = 12
    MAIL_IMAP_USE_SSL: bool = True
    MAIL_IMAP_USERNAME: str = ""
    MAIL_IMAP_PASSWORD: str = ""
    MAIL_IMAP_BANK_FOLDER: str = "INBOX"
    MAIL_IMAP_PROCESSED_FOLDER: str = ""
    MAIL_IMAP_AUTO_IMPORT_ENABLED: bool = True
    MAIL_IMAP_IMPORT_INTERVAL_MINUTES: int = 20
    MAIL_IMAP_LEAD_FOLDER: str = "INBOX"
    MAIL_IMAP_LEAD_PROCESSED_FOLDER: str = ""
    MAIL_IMAP_LEAD_AUTO_IMPORT_ENABLED: bool = False
    MAIL_IMAP_LEAD_IMPORT_INTERVAL_MINUTES: int = 20
    MAIL_IMAP_LEAD_INITIAL_LOOKBACK_DAYS: int = 5
    MAIL_IMAP_LEAD_KEYWORDS: str = ""

    # Belzakupki opportunities are polled only by the active primary scheduler.
    # The target scope is deliberately opt-in rather than inferred from a request.
    BELZAKUPKI_LEAD_PUSH_ENABLED: bool = False
    BELZAKUPKI_LEAD_PUSH_API_KEY: str = Field(default="", repr=False, exclude=True)
    BELZAKUPKI_IMPORT_ENABLED: bool = False
    BELZAKUPKI_TENDER_MARKET_ENABLED: bool = False
    BELZAKUPKI_API_BASE_URL: str = ""
    BELZAKUPKI_CONNECT_IP: str = ""
    BELZAKUPKI_CA_DER_BASE64: str = ""
    BELZAKUPKI_INTEGRATION_KEY: str = Field(default="", repr=False, exclude=True)
    BELZAKUPKI_IMPORT_TENANT_SLUG: str = ""
    BELZAKUPKI_IMPORT_STOREFRONT_SLUG: str = ""
    BELZAKUPKI_IMPORT_INTERVAL_MINUTES: int = Field(default=5, ge=1, le=1440)
    BELZAKUPKI_IMPORT_PAGE_SIZE: int = Field(default=100, ge=1, le=100)
    BELZAKUPKI_IMPORT_INCLUDE_RULES_ONLY: bool = False
    BELZAKUPKI_IMPORT_TIMEOUT_SECONDS: float = Field(default=10.0, ge=0.1, le=60.0)
    OPENAI_API_KEY: str = Field(default="", repr=False, exclude=True)
    TENDER_OPENAI_MODEL: str = "gpt-5.4-mini"
    MAIL_SMTP_HOST: str = "smtp.yandex.ru"
    MAIL_SMTP_PORT: int = 465
    MAIL_SMTP_USE_SSL: bool = True
    MAIL_SMTP_USERNAME: str = ""
    MAIL_SMTP_PASSWORD: str = ""
    MAIL_FROM_EMAIL: str = ""
    MAIL_FROM_NAME: str = "Мастер Воздуха"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )


settings = Settings()
