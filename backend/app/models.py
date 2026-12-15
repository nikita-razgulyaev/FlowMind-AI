from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint,
    BigInteger,
)
from sqlalchemy.types import TypeDecorator

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid4())


class UTCDateTime(TypeDecorator):
    """Всегда хранит и возвращает aware-datetime в UTC (SQLite сам теряет часовой пояс)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


# ───────────────────────── пользователи ─────────────────────────

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(320), nullable=False, unique=True, index=True)
    password_hash = Column(String, nullable=True)          # у локального пользователя пароля нет
    name = Column(String(120), default="")
    role = Column(String(20), default="user", nullable=False)    # user | admin
    is_active = Column(Boolean, default=True, nullable=False)
    email_verified = Column(Boolean, default=False, nullable=False)
    is_local = Column(Boolean, default=False, nullable=False)
    settings = Column(JSON, default=dict)
    created_at = Column(UTCDateTime, default=utcnow)
    last_login_at = Column(UTCDateTime, nullable=True)
    totp_enabled = Column(Boolean, default=False, nullable=False)
    totp_secret = Column(String(512), nullable=True)  # base32 encrypted (Fernet)
    totp_recovery_codes = Column(JSON, nullable=True)  # list of password hashes of one-time codes
    totp_last_step = Column(BigInteger, nullable=True)  # последний принятый 30-секундный интервал: один код — один вход


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(UTCDateTime, nullable=False)
    revoked = Column(Boolean, default=False, nullable=False)
    user_agent = Column(String(255), default="")
    created_at = Column(UTCDateTime, default=utcnow)


class EmailToken(Base):
    __tablename__ = "email_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)               # verify | reset
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(UTCDateTime, nullable=False)
    used_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)


# ───────────────────────── иерархия: Organization / Workspace / Project ─────────────────────────
# Тихая иерархия: при регистрации автоматически создаётся личная Organization + Workspace + Project.
# В UI пока почти не показывается — сложность скрыта, модель данных уже правильная.

class Organization(Base):
    __tablename__ = "organizations"

    id = Column(String(36), primary_key=True, default=new_uuid)
    slug = Column(String(80), nullable=False, unique=True, index=True)
    name = Column(String(180), nullable=False)
    description = Column(Text, default="")
    status = Column(String(20), default="active", nullable=False)  # active | suspended | archived
    settings = Column(JSON, default=dict)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)
    archived_at = Column(UTCDateTime, nullable=True)


class OrganizationMembership(Base):
    __tablename__ = "organization_memberships"
    __table_args__ = (UniqueConstraint("organization_id", "user_id", name="uq_org_membership"),)

    id = Column(String(36), primary_key=True, default=new_uuid)
    organization_id = Column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(30), default="owner", nullable=False)  # owner | admin | developer | editor | operator | viewer | auditor
    status = Column(String(20), default="active", nullable=False)  # invited | active | suspended | left
    invited_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    joined_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Workspace(Base):
    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("organization_id", "slug", name="uq_workspace_slug"),)

    id = Column(String(36), primary_key=True, default=new_uuid)
    organization_id = Column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    slug = Column(String(100), nullable=False)
    description = Column(Text, default="")
    status = Column(String(20), default="active", nullable=False)  # active | archived
    settings = Column(JSON, default=dict)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)
    archived_at = Column(UTCDateTime, nullable=True)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("workspace_id", "slug", name="uq_project_slug"),)

    id = Column(String(36), primary_key=True, default=new_uuid)
    organization_id = Column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    slug = Column(String(100), nullable=False)
    description = Column(Text, default="")
    category = Column(String(80), default="")
    status = Column(String(20), default="active", nullable=False)  # active | archived
    settings = Column(JSON, default=dict)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)
    archived_at = Column(UTCDateTime, nullable=True)


# ───────────────────────── тарифы и оплата ─────────────────────────

class Plan(Base):
    __tablename__ = "plans"

    id = Column(Integer, primary_key=True)
    code = Column(String(30), nullable=False, unique=True, index=True)   # free | pro | business | local
    name = Column(String(60), nullable=False)
    description = Column(String(255), default="")
    price_month = Column(Integer, default=0, nullable=False)             # в копейках
    price_year = Column(Integer, default=0, nullable=False)              # в копейках, за весь год
    currency = Column(String(3), default="RUB", nullable=False)
    # None = без ограничений
    max_ai_workflows = Column(Integer, nullable=True)
    max_regular_workflows = Column(Integer, nullable=True)
    ai_runs_month = Column(Integer, nullable=True)
    regular_runs_month = Column(Integer, nullable=True)
    telegram_triggers = Column(Integer, nullable=True)
    history_days = Column(Integer, nullable=True)
    ai_chat_messages_month = Column(Integer, nullable=True)
    features = Column(JSON, default=list)                                 # строки для карточки тарифа
    sort_order = Column(Integer, default=0)
    is_public = Column(Boolean, default=True, nullable=False)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    plan_code = Column(String(30), default="free", nullable=False)
    period = Column(String(10), nullable=True)                            # month | year | None (free)
    status = Column(String(20), default="active", nullable=False)         # active | past_due
    current_period_start = Column(UTCDateTime, nullable=True)
    current_period_end = Column(UTCDateTime, nullable=True)
    amount_paid = Column(Integer, default=0)                              # стоимость оплаченного периода (копейки)
    cancel_at_period_end = Column(Boolean, default=False, nullable=False)
    pending_plan_code = Column(String(30), nullable=True)
    pending_period = Column(String(10), nullable=True)
    provider = Column(String(20), nullable=True)
    payment_method_id = Column(String(120), nullable=True)
    payment_method_label = Column(String(80), nullable=True)
    renewal_attempts = Column(Integer, default=0)
    next_retry_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=True, index=True)
    provider = Column(String(20), nullable=False)
    provider_payment_id = Column(String(120), nullable=True, index=True)
    plan_code = Column(String(30), nullable=False)
    period = Column(String(10), nullable=False)
    kind = Column(String(20), default="initial")                          # initial | upgrade | renewal
    amount = Column(Integer, nullable=False)                              # копейки — сколько реально списано
    plan_price = Column(Integer, nullable=False)                          # копейки — полная цена периода
    currency = Column(String(3), default="RUB")
    status = Column(String(20), default="pending", nullable=False)        # pending | requires_action | succeeded | failed | canceled | refunded | partially_refunded
    failure_reason = Column(String(255), nullable=True)
    idempotency_key = Column(String(64), nullable=False)
    confirmation_url = Column(String(512), nullable=True)
    meta = Column(JSON, default=dict)
    created_at = Column(UTCDateTime, default=utcnow)
    paid_at = Column(UTCDateTime, nullable=True)
    refunded_amount = Column(Integer, default=0, nullable=False)          # копейки, уже возвращено
    refunded_at = Column(UTCDateTime, nullable=True)


class UsageCounter(Base):
    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("user_id", "period", "kind", name="uq_usage"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    period = Column(String(10), nullable=False)                           # YYYY-MM
    kind = Column(String(20), nullable=False)                             # ai_run | regular_run | ai_chat
    count = Column(Integer, default=0, nullable=False)


class GlobalCounter(Base):
    __tablename__ = "global_counters"
    __table_args__ = (UniqueConstraint("key", "period", name="uq_global_counter"),)

    id = Column(Integer, primary_key=True)
    key = Column(String(40), nullable=False)
    period = Column(String(10), nullable=False)                           # YYYY-MM-DD
    count = Column(Integer, default=0, nullable=False)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String(60), primary_key=True)
    value = Column(JSON, nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True)
    admin_id = Column(Integer, nullable=True)
    admin_email = Column(String(320), default="")
    action = Column(String(60), nullable=False)
    target = Column(String(120), default="")
    details = Column(JSON, default=dict)
    created_at = Column(UTCDateTime, default=utcnow, index=True)


# ───────────────────────── обратная связь ─────────────────────────

class Feedback(Base):
    """Обращение с формы обратной связи. Подозрительные (спам-ловушка и т.п.) сохраняются со статусом spam — ничего не теряется."""
    __tablename__ = "feedback"

    id = Column(Integer, primary_key=True)
    created_at = Column(UTCDateTime, default=utcnow, index=True)
    client_id = Column(String(64), nullable=True, unique=True, index=True)     # ключ повторной отправки: защита от дублей
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(120), default="")
    email = Column(String(320), default="")
    plan = Column(String(20), default="")                                     # тариф пользователя на момент обращения
    type = Column(String(20), nullable=False, default="other")                # question | bug | idea | payment | other
    message = Column(Text, nullable=False)
    page = Column(String(200), default="")                                    # путь страницы без query и #hash
    user_agent = Column(String(300), default="")
    status = Column(String(20), nullable=False, default="new", index=True)    # new | in_progress | done | spam
    spam_reason = Column(String(40), default="")                              # honeypot | too_fast | links
    admin_note = Column(Text, default="")
    forward_status = Column(String(20), default="off")                        # off | pending | sent | failed (копия в Formspree)
    reply_text = Column(Text, default="")                                     # текст ответа администратора
    replied_at = Column(UTCDateTime, nullable=True)
    replied_by = Column(Integer, nullable=True)                               # admin user_id


# ───────────────────────── воркфлоу и версии ─────────────────────────
# Workflow — логическая сущность. Граф хранится в WorkflowVersion (draft / published).
# Для обратной совместимости nodes/edges пока дублируются в Workflow (будут убраны позже).

class Workflow(Base):
    __tablename__ = "workflows"

    id = Column(Integer, primary_key=True, index=True)
    # Обратная совместимость: user_id остаётся, но основным владельцем становится project
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_id = Column(String(36), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    name = Column(String, nullable=False)
    description = Column(String, default="")
    # Устаревшие поля (Stage 1): дублируют активную/черновую версию для совместимости API
    nodes = Column(JSON, default=list)
    edges = Column(JSON, default=list)
    is_active = Column(Boolean, default=False)
    is_ai = Column(Boolean, default=False, nullable=False)
    has_telegram_trigger = Column(Boolean, default=False, nullable=False)
    activated_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)

    # Указатели на версии
    draft_version_id = Column(String(36), nullable=True)          # текущий черновик
    published_version_id = Column(String(36), nullable=True)      # активная опубликованная версия

    # --- ветки, доступ по ссылке и совместная работа ---
    current_branch_id = Column(String(36), nullable=True)      # ветка, чья рабочая копия сейчас открыта в редакторе
    public_id = Column(String(16), unique=True, index=True, nullable=True)   # неизменяемый короткий идентификатор, как у репозитория на GitHub
    visibility = Column(String(10), nullable=False, default="private", server_default="private")   # private | link | public
    share_token_hash = Column(String(64), nullable=True)       # sha256 ключа ссылки; ключ можно обновить, id остаётся
    share_token_enc = Column(Text, nullable=True)              # тот же ключ в зашифрованном виде, чтобы владелец мог снова скопировать ссылку
    forked_from = Column(String(16), nullable=True)            # public_id исходного сценария, если это копия

class WorkflowVersion(Base):
    """Неизменяемая (published) или редактируемая (draft) версия графа Workflow."""
    __tablename__ = "workflow_versions"

    id = Column(String(36), primary_key=True, default=new_uuid)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False, default=1)
    status = Column(String(20), default="draft", nullable=False)  # draft | published | archived
    name = Column(String, default="")                             # опциональное имя версии
    description = Column(Text, default="")
    nodes = Column(JSON, default=list)
    edges = Column(JSON, default=list)
    definition = Column(JSON, default=dict)                       # полный снимок (для будущего compiler)
    plan_hash = Column(String(64), nullable=True)                 # хэш исполняемого плана
    is_ai = Column(Boolean, default=False, nullable=False)
    has_telegram_trigger = Column(Boolean, default=False, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    published_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("workflow_id", "version_number", name="uq_workflow_version_num"),
        Index("ix_workflow_versions_status", "workflow_id", "status"),
    )


# ───────────────────────── исполнение (Execution Plane) ─────────────────────────

    message = Column(Text, nullable=True)                       # сообщение коммита
    parent_version_id = Column(String(36), nullable=True)       # предыдущий коммит в истории
    branch_id = Column(String(36), nullable=True)               # ветка, в которой коммит создан

class Execution(Base):
    __tablename__ = "executions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    workflow_id = Column(Integer, nullable=False, index=True)
    workflow_version_id = Column(String(36), ForeignKey("workflow_versions.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_id = Column(String(36), nullable=True, index=True)
    project_id = Column(String(36), nullable=True, index=True)

    status = Column(String(30), default="pending")  # pending | queued | running | waiting | paused | completed | failed | cancelled | compensating | partially_completed
    source = Column(String(20), default="manual")   # manual | telegram | webhook | schedule | event
    is_ai = Column(Boolean, default=False, nullable=False)
    trigger_data = Column(JSON, nullable=True)
    result = Column(JSON, nullable=True)
    logs = Column(JSON, default=list)               # для обратной совместимости; детализация в NodeExecution
    correlation_id = Column(String(64), nullable=True, index=True)
    parent_execution_id = Column(Integer, nullable=True)  # для subworkflow / replay
    cancel_requested_at = Column(UTCDateTime, nullable=True)
    started_at = Column(UTCDateTime, default=utcnow, index=True)
    finished_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    worker_id = Column(String(120), nullable=True, index=True)
    heartbeat_at = Column(UTCDateTime, nullable=True)


class NodeExecution(Base):
    """Логическое исполнение одного узла внутри Execution."""
    __tablename__ = "node_executions"

    id = Column(String(36), primary_key=True, default=new_uuid)
    execution_id = Column(Integer, ForeignKey("executions.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id = Column(String(120), nullable=False)                 # id узла в графе
    iteration_path = Column(String(255), default="")              # путь итераций Loop
    branch_id = Column(String(64), nullable=True)
    status = Column(String(30), default="pending")                # pending | ready | running | waiting | completed | failed | skipped | cancelled
    input_data = Column(JSON, nullable=True)
    output_data = Column(JSON, nullable=True)
    attempt_count = Column(Integer, default=0, nullable=False)
    error_code = Column(String(80), nullable=True)
    error_details = Column(JSON, nullable=True)
    started_at = Column(UTCDateTime, nullable=True)
    finished_at = Column(UTCDateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)

    __table_args__ = (
        Index("ix_node_exec_execution_node", "execution_id", "node_id"),
    )


class NodeExecutionAttempt(Base):
    """Отдельная техническая попытка исполнения узла."""
    __tablename__ = "node_execution_attempts"

    id = Column(String(36), primary_key=True, default=new_uuid)
    node_execution_id = Column(String(36), ForeignKey("node_executions.id", ondelete="CASCADE"), nullable=False, index=True)
    attempt_number = Column(Integer, nullable=False, default=1)
    status = Column(String(30), default="running")                # running | completed | failed | timed_out | cancelled
    worker_id = Column(String(80), nullable=True)
    lease_id = Column(String(64), nullable=True)
    input_data = Column(JSON, nullable=True)
    output_data = Column(JSON, nullable=True)
    error_code = Column(String(80), nullable=True)
    error_details = Column(JSON, nullable=True)
    started_at = Column(UTCDateTime, default=utcnow)
    finished_at = Column(UTCDateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    resource_usage = Column(JSON, nullable=True)


class OutboxEvent(Base):
    """Transactional outbox — надёжная публикация событий после фиксации транзакции."""
    __tablename__ = "outbox_events"

    id = Column(String(36), primary_key=True, default=new_uuid)
    aggregate_type = Column(String(60), nullable=False)           # execution | node_execution | workflow ...
    aggregate_id = Column(String(64), nullable=False)
    event_type = Column(String(80), nullable=False)
    payload = Column(JSON, default=dict)
    status = Column(String(20), default="pending", nullable=False)  # pending | published | failed
    attempts = Column(Integer, default=0, nullable=False)
    available_at = Column(UTCDateTime, default=utcnow, index=True)
    published_at = Column(UTCDateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)

    __table_args__ = (
        Index("ix_outbox_pending", "status", "available_at"),
    )


class Connection(Base):
    __tablename__ = "connections"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    organization_id = Column(String(36), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    category = Column(String, nullable=False)   # "ai_api" | "tool"
    provider = Column(String, nullable=False)   # huggingface | openai_compatible | telegram_bot | google_sheets | google_calendar
    name = Column(String, nullable=False)
    config = Column(JSON, default=dict)          # секреты хранятся зашифрованными (см. security.py)
    created_at = Column(UTCDateTime, default=utcnow)


class TelegramUpdate(Base):
    __tablename__ = "telegram_updates"
    __table_args__ = (UniqueConstraint("bot_id", "update_id", name="uq_tg_update"),)

    id = Column(Integer, primary_key=True)
    bot_id = Column(String(40), nullable=False)
    update_id = Column(Integer, nullable=False)
    created_at = Column(UTCDateTime, default=utcnow)


# ───────────────────────── Variables (Stage 3) ─────────────────────────
# Scope: organization | workspace | project. Resolve order: project → workspace → org.
# Secrets never go into Workflow graph; only references / non-secret values.

class Variable(Base):
    """Scoped key-value for Organization / Workspace / Project."""
    __tablename__ = "variables"

    id = Column(String(36), primary_key=True, default=new_uuid)
    organization_id = Column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True)
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    scope = Column(String(20), nullable=False)  # organization | workspace | project
    key = Column(String(120), nullable=False)
    value = Column(JSON, nullable=True)         # non-secret payload
    is_secret = Column(Boolean, default=False, nullable=False)
    description = Column(Text, default="")
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("organization_id", "workspace_id", "project_id", "key", name="uq_variable_scope_key"),
        Index("ix_variables_scope_key", "scope", "key"),
    )


# ───────────────────────── Testing Engine (Stage 3/4) ─────────────────────────

class WorkflowTestCase(Base):
    """Тестовый сценарий для Workflow: input + mocks + expected assertions."""
    __tablename__ = "workflow_test_cases"

    id = Column(String(36), primary_key=True, default=new_uuid)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False, default="Test case")
    description = Column(Text, default="")
    # { "input": ..., "context": {...} }
    trigger_data = Column(JSON, default=dict)
    # [{ "node_id": "...", "match": {"url_contains": "..."}, "response": {"status": 200, "body": {...}} }]
    mocks = Column(JSON, default=list)
    # [{ "node_id": "...", "path": "json.id", "equals": 1 }, { "type": "status", "equals": "success" }]
    assertions = Column(JSON, default=list)
    last_result = Column(JSON, nullable=True)
    last_run_at = Column(UTCDateTime, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)


class WorkflowSchedule(Base):
    """Durable schedules — переживают рестарт (runtime §2)."""
    __tablename__ = "workflow_schedules"

    id = Column(String(36), primary_key=True, default=new_uuid)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    cron = Column(String(120), nullable=True)          # "0 9 * * *" or null
    interval_seconds = Column(Integer, nullable=True)  # alternative to cron
    timezone = Column(String(64), default="UTC")
    enabled = Column(Boolean, default=True, nullable=False)
    next_run_at = Column(UTCDateTime, nullable=True, index=True)
    last_run_at = Column(UTCDateTime, nullable=True)
    last_execution_id = Column(Integer, nullable=True)
    config = Column(JSON, default=dict)  # payload for trigger_data
    created_at = Column(UTCDateTime, default=utcnow)
    updated_at = Column(UTCDateTime, default=utcnow, onupdate=utcnow)


class WorkerHeartbeat(Base):
    """Регистрация hybrid workers."""
    __tablename__ = "worker_heartbeats"

    worker_id = Column(String(120), primary_key=True)
    last_seen_at = Column(UTCDateTime, default=utcnow, nullable=False)
    meta = Column(JSON, default=dict)


class WorkflowBranch(Base):
    """Ветка сценария: имя, последний коммит и собственная рабочая копия (черновик)."""
    __tablename__ = "workflow_branches"
    __table_args__ = (UniqueConstraint("workflow_id", "name", name="uq_workflow_branch_name"),)

    id = Column(String(36), primary_key=True, default=new_uuid)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(60), nullable=False)
    head_version_id = Column(String(36), nullable=True)
    draft_version_id = Column(String(36), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)


class WorkflowCollaborator(Base):
    """Участник сценария: editor правит рабочую копию, viewer только смотрит."""
    __tablename__ = "workflow_collaborators"
    __table_args__ = (UniqueConstraint("workflow_id", "user_id", name="uq_workflow_collaborator"),)

    id = Column(Integer, primary_key=True)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(16), nullable=False, default="editor")
    added_by = Column(Integer, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow)


class WorkflowAccessRequest(Base):
    """Запрос доступа на редактирование: зритель просит, владелец решает."""
    __tablename__ = "workflow_access_requests"

    id = Column(Integer, primary_key=True)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    message = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, default="pending")      # pending | approved | denied
    created_at = Column(UTCDateTime, default=utcnow)
    decided_at = Column(UTCDateTime, nullable=True)
    decided_by = Column(Integer, nullable=True)


class Notification(Base):
    """Уведомление пользователю внутри приложения (колокольчик). Письмо — отдельно и по желанию."""
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_unread", "user_id", "read_at", "created_at"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(40), nullable=False)               # access_request | access_approved | access_denied | added_collaborator
    title = Column(String(200), nullable=False)
    body = Column(Text, nullable=True)
    link = Column(String(300), nullable=True)                # путь внутри приложения
    data = Column(JSON, nullable=True)                       # workflow_id, request_id… для кнопок «Разрешить / Отклонить»
    read_at = Column(UTCDateTime, nullable=True)
    emailed_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utcnow, index=True)
