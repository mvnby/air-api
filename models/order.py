from datetime import date as DateValue
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlmodel import Field, Relationship, SQLModel

from .common import (
    DocumentRoleType,
    EquipmentStatus,
    LeadSource,
    OrderStageStatus,
    OrderStatus,
    PaymentCurrency,
    PaymentType,
)
from .service_catalog import (
    Service,
    ServiceEstimate,
    ServiceEstimateItem,
    ServiceTariff,
    ServiceTariffRule,
)


class Installer(SQLModel, table=True):
    __tablename__ = "installers"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    is_active: bool = Field(default=True)
    default_rate: Optional[float] = Field(default=None)

    telegram_id: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, unique=True, nullable=True)
    )


class OrderInstaller(SQLModel, table=True):
    __tablename__ = "order_installers"

    order_id: int = Field(foreign_key="order.id", primary_key=True)
    installer_id: int = Field(foreign_key="installers.id", primary_key=True)

    role: str = Field(default="main")
    agreed_pay: float = Field(default=0.0)
    is_paid_to_installer: bool = Field(default=False)

    order: "Order" = Relationship(back_populates="installers")
    installer: "Installer" = Relationship()


class RepairComplaintPreset(SQLModel, table=True):
    __tablename__ = "repair_complaint_preset"

    id: Optional[int] = Field(default=None, primary_key=True)
    complaint_group: str = Field(default="", index=True)
    customer_phrase: str = Field(index=True)
    document_wording: str = Field(default="")
    likely_diagnosis: str = Field(default="")
    is_favorite: bool = Field(default=False, index=True)
    is_active: bool = Field(default=True, index=True)
    sort_order: int = Field(default=0, index=True)
    comment: Optional[str] = Field(default=None)

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(
        default_factory=datetime.now,
        sa_column_kwargs={"onupdate": datetime.now},
    )


class OrderProposal(SQLModel, table=True):
    __tablename__ = "order_proposal"

    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="order.id", index=True)

    name: str = Field(default="Основное")
    status: str = Field(
        default="draft",
        sa_column=Column(String, default="draft", nullable=False),
    )
    is_selected: bool = Field(default=False, index=True)
    is_archived: bool = Field(default=False, index=True)
    sort_order: int = Field(default=0, index=True)

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(
        default_factory=datetime.now, sa_column_kwargs={"onupdate": datetime.now}
    )

    order: "Order" = Relationship(back_populates="proposals")
    product_links: List["OrderProductLink"] = Relationship(back_populates="proposal")
    service_links: List["OrderServiceLink"] = Relationship(back_populates="proposal")


class OrderProductLink(SQLModel, table=True):
    __tablename__ = "order_product_link"
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: Optional[int] = Field(default=None, foreign_key="order.id")
    proposal_id: Optional[int] = Field(
        default=None, foreign_key="order_proposal.id", index=True
    )
    product_id: Optional[int] = Field(default=None, foreign_key="product.id")
    quantity: int = Field(default=1)

    price: int = Field(default=0)
    title_snapshot: Optional[str] = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    client_description: Optional[str] = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    currency_snapshot: Optional[str] = Field(
        default=None,
        sa_column=Column(String(3), nullable=True),
    )
    cost: int = Field(default=0)

    is_installation_included: bool = Field(default=False)
    installation_price: int = Field(default=0)
    installation_details: Optional[Dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON)
    )
    logistics_components: Optional[List[Dict[str, Any]]] = Field(
        default=None, sa_column=Column(JSON)
    )

    order: "Order" = Relationship(back_populates="product_links")
    proposal: Optional[OrderProposal] = Relationship(back_populates="product_links")
    product: "Product" = Relationship(back_populates="order_links")


class OrderServiceLink(SQLModel, table=True):
    __tablename__ = "order_service_link"
    __table_args__ = (
        UniqueConstraint("proposal_id", "installation_estimate_revision_id", "installation_line_index",
                         name="uq_order_service_installation_revision_line"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: Optional[int] = Field(default=None, foreign_key="order.id")
    proposal_id: Optional[int] = Field(
        default=None, foreign_key="order_proposal.id", index=True
    )
    service_id: Optional[int] = Field(default=None, foreign_key="service.id")
    installation_estimate_revision_id: Optional[int] = Field(
        default=None, foreign_key="installation_estimate_revision.id", index=True
    )
    installation_line_index: Optional[int] = Field(default=None)
    installation_projection_mode: Optional[str] = Field(default=None)
    quantity: int = Field(default=1)

    title: Optional[str] = Field(default=None)

    description: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    unit: Optional[str] = Field(default=None, sa_column=Column(String(100), nullable=True))

    price: Decimal = Field(default=Decimal("0.00"), sa_column=Column(Numeric(), nullable=False))
    cost: Decimal = Field(default=Decimal("0.00"), sa_column=Column(Numeric(), nullable=False))

    order: "Order" = Relationship(back_populates="service_links")
    proposal: Optional[OrderProposal] = Relationship(back_populates="service_links")
    service: "Service" = Relationship(back_populates="order_links")


class DocumentTemplateCustomerLink(SQLModel, table=True):
    __tablename__ = "document_template_customer_link"

    template_id: int = Field(foreign_key="document_template.id", primary_key=True)
    customer_id: int = Field(foreign_key="customer.id", primary_key=True)


class DocumentTemplateActLink(SQLModel, table=True):
    __tablename__ = "document_template_act_link"

    contract_template_id: int = Field(
        foreign_key="document_template.id", primary_key=True
    )
    act_template_id: int = Field(foreign_key="document_template.id", primary_key=True)


class DocumentTemplate(SQLModel, table=True):
    __tablename__ = "document_template"
    __table_args__ = (
        ForeignKeyConstraint(
            ["legal_entity_id", "tenant_id"],
            ["document_legal_entity.id", "document_legal_entity.tenant_id"],
            name="fk_document_template_legal_entity_tenant",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "legal_entity_id IS NULL OR tenant_id IS NOT NULL",
            name="ck_document_template_legal_entity_requires_tenant",
        ),
        CheckConstraint(
            "contract_scenario IS NULL OR contract_scenario IN "
            "('services', 'repair', 'maintenance', 'supply_installation', "
            "'installation', 'framework', 'supply')",
            name="ck_document_template_contract_scenario_valid",
        ),
        CheckConstraint(
            "business_role IS NULL OR business_role IN ('payment_request', 'offer')",
            name="ck_document_template_business_role_valid",
        ),
        CheckConstraint(
            "contract_scenario IS NULL OR doc_type = 'contract'",
            name="ck_document_template_contract_scenario_scope",
        ),
        CheckConstraint(
            "business_role IS NULL OR doc_type = 'invoice'",
            name="ck_document_template_business_role_scope",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    # Nullable only for legacy templates during the expand phase.
    tenant_id: Optional[int] = Field(default=None, foreign_key="tenant.id", index=True)
    legal_entity_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    name: str = Field(index=True)
    doc_type: str = Field(index=True)
    google_template_id: Optional[str] = Field(default=None, index=True)
    document_role_type: Optional[DocumentRoleType] = Field(
        default=None, sa_column=Column(String, nullable=True)
    )
    description: Optional[str] = None
    base_document_type_label: Optional[str] = Field(
        default=None, sa_column=Column(String, nullable=True)
    )
    contract_scenario: Optional[str] = Field(
        default=None, sa_column=Column(String(32), nullable=True, index=True)
    )
    business_role: Optional[str] = Field(
        default=None, sa_column=Column(String(32), nullable=True, index=True)
    )

    is_default: bool = Field(default=False, index=True)
    is_active: bool = Field(default=True, index=True)
    is_open_contract: bool = Field(default=False, index=True)
    client_restricted: bool = Field(default=False, index=True)
    sort_order: int = Field(default=0, index=True)

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(
        default_factory=datetime.now, sa_column_kwargs={"onupdate": datetime.now}
    )

    customers: List["Customer"] = Relationship(
        link_model=DocumentTemplateCustomerLink,
        sa_relationship_kwargs={"lazy": "selectin"},
    )
    linked_act_templates: List["DocumentTemplate"] = Relationship(
        link_model=DocumentTemplateActLink,
        sa_relationship_kwargs={
            "primaryjoin": "DocumentTemplate.id==DocumentTemplateActLink.contract_template_id",
            "secondaryjoin": "DocumentTemplate.id==DocumentTemplateActLink.act_template_id",
            "lazy": "selectin",
            "overlaps": "linked_contract_templates",
        },
    )
    linked_contract_templates: List["DocumentTemplate"] = Relationship(
        link_model=DocumentTemplateActLink,
        sa_relationship_kwargs={
            "primaryjoin": "DocumentTemplate.id==DocumentTemplateActLink.act_template_id",
            "secondaryjoin": "DocumentTemplate.id==DocumentTemplateActLink.contract_template_id",
            "lazy": "selectin",
            "overlaps": "linked_act_templates",
        },
    )

    def __str__(self):
        return self.name


class OrderWorkStage(SQLModel, table=True):
    __tablename__ = "order_work_stage"
    __table_args__ = (
        UniqueConstraint("id", "order_id", name="uq_work_stage_id_order"),
        Index(
            "uq_unassigned_order_work_stage_schedule",
            "order_id",
            "name",
            "start_time",
            unique=True,
            postgresql_where=text("installer_id IS NULL AND start_time IS NOT NULL"),
            sqlite_where=text("installer_id IS NULL AND start_time IS NOT NULL"),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="order.id", index=True)

    name: str  # "Закладка трассы", "Монтаж"
    status: OrderStageStatus = Field(
        default=OrderStageStatus.PLANNED, sa_column=Column(String, index=True)
    )

    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None

    installer_id: Optional[int] = Field(default=None, foreign_key="installers.id")
    manager_comment: Optional[str] = None
    installer_report: Optional[str] = None

    order: "Order" = Relationship(back_populates="work_stages")
    installer: Optional["Installer"] = Relationship()


class Order(SQLModel, table=True):
    __table_args__ = (
        ForeignKeyConstraint(["responsible_staff_user_id"], ["staff_users.id"],
                             name="fk_order_responsible_staff", ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "responsible_staff_user_id"],
                             ["tenant_membership.tenant_id", "tenant_membership.staff_user_id"],
                             name="fk_order_responsible_membership", ondelete="RESTRICT"),
        CheckConstraint("responsible_staff_user_id IS NULL OR tenant_id IS NOT NULL",
                        name="ck_order_responsible_tenant"),
        CheckConstraint("responsible_version >= 0", name="ck_order_responsible_version"),
        Index("ix_order_tenant_responsible", "tenant_id", "responsible_staff_user_id"),
        UniqueConstraint(
            "id",
            "tenant_id",
            "storefront_id",
            name="uq_order_id_tenant_storefront",
        ),
        Index(
            "uq_order_source_fingerprint",
            "tenant_id",
            "storefront_id",
            "source_fingerprint",
            unique=True,
            postgresql_where=text("source_fingerprint IS NOT NULL"),
            sqlite_where=text("source_fingerprint IS NOT NULL"),
        ),
        Index("ix_order_tenant_status_created_at", "tenant_id", "status", "created_at"),
        Index(
            "ix_order_storefront_status_created_at",
            "storefront_id",
            "status",
            "created_at",
        ),
        ForeignKeyConstraint(
            ["storefront_id", "tenant_id"],
            ["storefront.id", "storefront.tenant_id"],
            name="fk_order_storefront_tenant",
        ),
        ForeignKeyConstraint(
            ["customer_id", "tenant_id"],
            ["customer.id", "customer.tenant_id"],
            name="fk_order_customer_tenant",
        ),
        ForeignKeyConstraint(
            ["linked_order_id", "tenant_id", "storefront_id"],
            ["order.id", "order.tenant_id", "order.storefront_id"],
            name="fk_order_linked_target_same_scope",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "linked_order_id IS NULL OR linked_order_id <> id",
            name="ck_order_linked_target_not_self",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    tenant_id: int = Field(foreign_key="tenant.id", nullable=False)
    storefront_id: int = Field(sa_column=Column(Integer, nullable=False))
    # A follow-up email stays as an auditable source record while its files and
    # review are attached to the existing customer order.
    linked_order_id: Optional[int] = Field(default=None, index=True)
    linked_at: Optional[datetime] = Field(default=None)
    linked_by: Optional[str] = Field(default=None, sa_column=Column(String(120), nullable=True))

    customer_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, nullable=True),
    )
    customer_branch_id: Optional[int] = Field(
        default=None,
        foreign_key="customer_branches.id",
        ondelete="SET NULL",
        index=True,
    )
    customer_contract_id: Optional[int] = Field(
        default=None, foreign_key="customer_contract.id", index=True
    )

    delivery_address: Optional[str] = None
    document_role_type: Optional[DocumentRoleType] = Field(
        default=None, sa_column=Column(String, nullable=True)
    )

    user_id: Optional[int] = Field(default=None, index=True)
    responsible_staff_user_id: Optional[int] = Field(default=None)
    responsible_version: int = Field(default=0, sa_column=Column(Integer, nullable=False, server_default="0"))


    status: OrderStatus = Field(
        default=OrderStatus.NEW_LEAD,
        sa_column=Column(String, index=True, nullable=False),
    )
    lead_source: LeadSource = Field(
        default=LeadSource.MANAGER, sa_column=Column(String, index=True)
    )
    title: Optional[str] = Field(default=None)
    comment: Optional[str] = Field(default=None)
    workflow_type: str = Field(default="sales_installation", index=True)
    source_fingerprint: Optional[str] = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )

    technical_meta: Dict[str, Any] = Field(default={}, sa_column=Column(JSON))

    total_amount: float = Field(default=0.0)
    total_cost: float = Field(default=0.0)
    # Exact remuneration component, updated with the agreements under the order lock.
    worker_pay_cost_byn: Decimal = Field(
        default=Decimal("0.00"),
        sa_column=Column(Numeric(14, 2), nullable=False, server_default="0"),
    )
    margin: float = Field(default=0.0)

    # Financials
    total_payments: float = Field(default=0.0)
    balance_due: float = Field(default=0.0)
    is_paid: bool = Field(default=False)  # Will be deprecated but left for now

    # Currency tracking
    target_currency: Optional[PaymentCurrency] = Field(
        default=None,
        sa_column=Column(String, nullable=True),
    )  # 'USD' or 'EUR'
    target_currency_amount: Optional[float] = Field(
        default=None
    )  # The fixed total price in chosen currency
    target_currency_payments: Optional[float] = Field(
        default=0.0
    )  # Payments made in chosen currency

    # --- Closing ---
    closing_result: Optional[str] = Field(
        default=None, sa_column=Column(String, nullable=True, index=True)
    )
    reject_reason: Optional[str] = Field(default=None)

    # --- Pause / On Hold ---
    is_on_hold: bool = Field(default=False, index=True)
    on_hold_reason: Optional[str] = Field(default=None)
    on_hold_reason_code: Optional[str] = Field(default=None, max_length=40)
    on_hold_started_at: Optional[datetime] = None
    workflow_revision: int = Field(default=0, sa_column_kwargs={"server_default": "0"})

    # --- Internal: Negotiation stage ---
    measurement_required: bool = Field(default=False)
    measurement_date: Optional[datetime] = None  # renamed from assessment_date
    measurer_id: Optional[int] = Field(default=None, index=True)
    measurement_result: Optional[str] = Field(default=None)
    additional_conditions: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    negotiation_status: str = Field(
        default="awaiting_offer",
        sa_column=Column(
            String,
            default="awaiting_offer",
            index=True,
            nullable=False,
        ),
    )
    negotiation_status_changed_at: Optional[datetime] = None
    proposal_status: str = Field(
        default="draft", sa_column=Column(String, default="draft", index=True)
    )
    proposal_sent_at: Optional[datetime] = None
    execution_without_payment: bool = Field(default=False, index=True)
    execution_without_payment_reason: Optional[str] = Field(default=None)
    auto_execution_on_payment: bool = Field(default=False, index=True)
    auto_close_on_payment: bool = Field(default=False, index=True)

    # --- Internal: Execution stage ---
    execution_status: str = Field(
        default="needs_schedule",
        sa_column=Column(
            String,
            default="needs_schedule",
            index=True,
            nullable=False,
        ),
    )
    execution_status_changed_at: Optional[datetime] = None
    works_plan: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))

    # Store equipment state
    equipment_status: EquipmentStatus = Field(
        default=EquipmentStatus.PENDING,
        sa_column=Column(String, default="pending", index=True),
    )
    standard_install_kit_issued: bool = Field(default=False)

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(
        default_factory=datetime.now, sa_column_kwargs={"onupdate": datetime.now}
    )
    installation_date: Optional[datetime] = None
    next_followup_date: Optional[datetime] = Field(
        default=None, description="Дата следующего касания"
    )
    status_changed_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    contract_date: Optional[datetime] = Field(
        default_factory=datetime.now, description="Дата заключения договора"
    )

    customer: Optional["Customer"] = Relationship(back_populates="orders")
    customer_branch: Optional["CustomerBranch"] = Relationship(back_populates="orders")
    customer_contract: Optional["CustomerContract"] = Relationship(
        back_populates="orders"
    )

    proposals: List[OrderProposal] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "lazy": "selectin",
        },
    )
    product_links: List[OrderProductLink] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "lazy": "selectin",
        },
    )
    work_stages: List[OrderWorkStage] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "lazy": "selectin",
        },
    )
    service_links: List[OrderServiceLink] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "lazy": "selectin",
        },
    )
    installers: List[OrderInstaller] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "lazy": "selectin",
        },
    )
    documents: List["OrderDocument"] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "lazy": "selectin",
        },
    )
    payments: List["Payment"] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "lazy": "selectin",
        },
    )

    @property
    def installer_cost_byn(self) -> Decimal:
        legacy = sum(
            (Decimal(str(link.agreed_pay or 0)) for link in self.installers),
            Decimal("0"),
        )
        return legacy + Decimal(str(self.worker_pay_cost_byn or 0))

    def calculate_totals(self):
        selected_proposal = next(
            (
                proposal
                for proposal in self.proposals
                if proposal.is_selected and not proposal.is_archived
            ),
            None,
        )
        if not selected_proposal:
            selected_proposal = next(
                (
                    proposal
                    for proposal in sorted(
                        self.proposals, key=lambda item: item.sort_order
                    )
                    if not proposal.is_archived
                ),
                None,
            )
        selected_proposal_id = (
            selected_proposal.id
            if selected_proposal and selected_proposal.id is not None
            else None
        )

        if selected_proposal_id is not None:
            product_links = [
                item
                for item in self.product_links
                if item.proposal_id == selected_proposal_id
            ]
            service_links = [
                item
                for item in self.service_links
                if item.proposal_id == selected_proposal_id
            ]
        else:
            product_links = list(self.product_links)
            service_links = list(self.service_links)

        def cents(value: object) -> Decimal:
            return Decimal(str(value if value is not None else 0)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        p_sum = sum((cents(item.price) * item.quantity for item in product_links), Decimal("0"))
        s_sum = sum((cents(item.price) * item.quantity for item in service_links), Decimal("0"))
        p_cost = sum((cents(item.cost) * item.quantity for item in product_links), Decimal("0"))
        s_cost = sum((cents(item.cost) * item.quantity for item in service_links), Decimal("0"))
        i_cost = self.installer_cost_byn

        # Cached order totals remain FLOAT until the later money migration.
        self.total_amount = float(p_sum + s_sum)
        self.total_cost = float(p_cost + s_cost + i_cost)
        self.margin = float(p_sum + s_sum - p_cost - s_cost - i_cost)

        # Infer rate for currency logic if a fixed price is set.
        rate = 1.0
        if (
            self.target_currency
            and self.target_currency_amount
            and self.target_currency_amount > 0
        ):
            rate = self.total_amount / self.target_currency_amount

        # Foreign-currency payments only affect totals when the order is fixed in
        # the same target currency.
        byn_amounts = []
        target_amounts = []
        for payment in self.payments:
            curr = (
                getattr(payment, "currency", PaymentCurrency.BYN) or PaymentCurrency.BYN
            )
            if curr == PaymentCurrency.BYN:
                byn_amounts.append(payment.amount)
                if self.target_currency and rate > 0:
                    target_amounts.append(payment.amount / rate)
            elif self.target_currency and curr == self.target_currency:
                target_amounts.append(payment.amount)
                if rate > 0:
                    byn_amounts.append(payment.amount * rate)

        self.total_payments = sum(byn_amounts)
        self.balance_due = max(0.0, self.total_amount - self.total_payments)
        self.target_currency_payments = sum(target_amounts)

    def __str__(self):
        customer_name = self.customer.name if self.customer else "N/A"
        return f"Заказ #{self.id} ({customer_name})"


class OrderDocument(SQLModel, table=True):
    __tablename__ = "order_document"
    __table_args__ = (
        CheckConstraint(
            "contract_act_number IS NULL OR (contract_act_number > 0 "
            "AND base_customer_contract_id IS NOT NULL AND doc_type = 'act')",
            name="ck_order_document_contract_act_number",
        ),
        Index(
            "uq_order_document_contract_act_number", "base_customer_contract_id",
            "contract_act_number", unique=True,
            postgresql_where=text("contract_act_number IS NOT NULL"),
            sqlite_where=text("contract_act_number IS NOT NULL"),
        ),
        Index("uq_order_document_id_tenant", "id", "tenant_id", unique=True),
        Index(
            "uq_order_document_id_tenant_legal_entity",
            "id",
            "tenant_id",
            "legal_entity_id",
            unique=True,
        ),
        Index(
            "uq_order_document_active_replacement",
            "tenant_id",
            "replaces_document_id",
            unique=True,
            postgresql_where=text(
                "replaces_document_id IS NOT NULL AND status IN ('draft', 'issued', 'sent', 'signed')"
            ),
            sqlite_where=text(
                "replaces_document_id IS NOT NULL AND status IN ('draft', 'issued', 'sent', 'signed')"
            ),
        ),
        ForeignKeyConstraint(
            ["legal_entity_id", "tenant_id"],
            ["document_legal_entity.id", "document_legal_entity.tenant_id"],
            name="fk_order_document_legal_entity_tenant",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "legal_entity_id IS NULL OR tenant_id IS NOT NULL",
            name="ck_order_document_legal_entity_requires_tenant",
        ),
        CheckConstraint(
            "status IS NULL OR status IN ('draft', 'discarded', 'issued', 'sent', 'signed', 'void', 'replaced')",
            name="ck_order_document_status_valid",
        ),
        CheckConstraint(
            "status IS NULL OR (tenant_id IS NOT NULL AND legal_entity_id IS NOT NULL "
            "AND internal_reference IS NOT NULL)",
            name="ck_order_document_managed_scope_complete",
        ),
        CheckConstraint(
            "(origin IS NULL AND external_status IS NULL) OR "
            "(origin IS NOT NULL AND origin = 'external_upload' AND external_status IN ('received', 'signed') "
            "AND external_status IS NOT NULL AND status IS NULL AND tenant_id IS NOT NULL)",
            name="ck_order_document_external_origin",
        ),
        CheckConstraint(
            "official_number IS NULL OR (tenant_id IS NOT NULL AND legal_entity_id IS NOT NULL "
            "AND official_series IS NOT NULL AND official_period_key IS NOT NULL "
            "AND official_date IS NOT NULL)",
            name="ck_order_document_official_identity_complete",
        ),
        CheckConstraint(
            "business_role IS NULL OR business_role IN ('payment_request', 'offer')",
            name="ck_order_document_business_role_valid",
        ),
        Index(
            "uq_order_document_internal_reference",
            "tenant_id",
            "internal_reference",
            unique=True,
            postgresql_where=text(
                "tenant_id IS NOT NULL AND internal_reference IS NOT NULL"
            ),
            sqlite_where=text(
                "tenant_id IS NOT NULL AND internal_reference IS NOT NULL"
            ),
        ),
        Index(
            "uq_order_document_official_identity",
            "tenant_id",
            "legal_entity_id",
            "doc_type",
            "official_series",
            "official_period_key",
            "official_number",
            unique=True,
            postgresql_where=text(
                "tenant_id IS NOT NULL AND legal_entity_id IS NOT NULL "
                "AND official_number IS NOT NULL"
            ),
            sqlite_where=text(
                "tenant_id IS NOT NULL AND legal_entity_id IS NOT NULL "
                "AND official_number IS NOT NULL"
            ),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    # Nullable only for legacy documents during the expand phase.
    tenant_id: Optional[int] = Field(default=None, foreign_key="tenant.id", index=True)
    legal_entity_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    order_id: int = Field(foreign_key="order.id", index=True)
    proposal_id: Optional[int] = Field(
        default=None, foreign_key="order_proposal.id", index=True
    )
    base_document_id: Optional[int] = Field(
        default=None, foreign_key="order_document.id", index=True
    )
    contract_act_number: Optional[int] = Field(default=None)
    base_customer_contract_id: Optional[int] = Field(
        default=None, foreign_key="customer_contract.id", index=True
    )
    document_template_id: Optional[int] = Field(
        default=None, foreign_key="document_template.id", index=True
    )
    template_id: Optional[str] = Field(default=None, index=True)
    scope_customer_branch_id: Optional[int] = Field(
        default=None, foreign_key="customer_branches.id", index=True
    )
    scope_title: Optional[str] = Field(
        default=None, sa_column=Column(String, nullable=True)
    )
    scope_address: Optional[str] = Field(
        default=None, sa_column=Column(String, nullable=True)
    )
    scope_meta: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    doc_type: str = Field(index=True)
    origin: Optional[str] = Field(default=None, max_length=24)
    external_status: Optional[str] = Field(default=None, max_length=16)
    status: Optional[str] = Field(
        default=None, sa_column=Column(String(24), nullable=True, index=True)
    )
    internal_reference: Optional[str] = Field(
        default=None, sa_column=Column(String(64), nullable=True)
    )
    official_series: Optional[str] = Field(
        default=None, sa_column=Column(String(64), nullable=True)
    )
    official_period_key: Optional[str] = Field(
        default=None, sa_column=Column(String(64), nullable=True)
    )
    official_number: Optional[str] = Field(
        default=None, sa_column=Column(String(160), nullable=True)
    )
    official_date: Optional[DateValue] = Field(
        default=None, sa_column=Column(Date(), nullable=True)
    )
    business_role: Optional[str] = Field(
        default=None, sa_column=Column(String(32), nullable=True, index=True)
    )
    snapshot_version: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    render_snapshot: Optional[Dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    template_version_id: Optional[int] = Field(
        default=None,
        foreign_key="document_template_version.id",
        ondelete="RESTRICT",
        index=True,
    )
    replaces_document_id: Optional[int] = Field(
        default=None,
        foreign_key="order_document.id",
        ondelete="RESTRICT",
        index=True,
    )
    issued_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    sent_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    signed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    voided_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    void_reason: Optional[str] = Field(
        default=None, sa_column=Column(String(1000), nullable=True)
    )
    number: str
    date: datetime = Field(default_factory=datetime.now)

    google_file_id: Optional[str] = None
    google_edit_url: Optional[str] = None

    created_at: datetime = Field(default_factory=datetime.now)

    order: "Order" = Relationship(back_populates="documents")
    proposal: Optional[OrderProposal] = Relationship()
    base_document: Optional["OrderDocument"] = Relationship(
        sa_relationship_kwargs={
            "remote_side": "OrderDocument.id",
            "foreign_keys": "OrderDocument.base_document_id",
        }
    )
    base_customer_contract: Optional["CustomerContract"] = Relationship(
        sa_relationship_kwargs={"foreign_keys": "OrderDocument.base_customer_contract_id"}
    )
    document_template: Optional["DocumentTemplate"] = Relationship()
    scope_customer_branch: Optional["CustomerBranch"] = Relationship()

    def __str__(self):
        return (
            f"{self.doc_type.upper()} {self.number} от {self.date.strftime('%d.%m.%Y')}"
        )


class BankReceipt(SQLModel, table=True):
    __tablename__ = "bank_receipt"

    id: Optional[int] = Field(default=None, primary_key=True)
    status: str = Field(default="new", sa_column=Column(String, index=True))

    operation_type: str = Field(
        default="incoming_funds", sa_column=Column(String, index=True)
    )
    sender_email: str = Field(index=True)
    subject: str
    message_id: Optional[str] = Field(default=None, index=True, unique=True)
    fingerprint: str = Field(index=True, unique=True)
    email_date: Optional[datetime] = Field(default=None, index=True)

    received_at: Optional[datetime] = Field(default=None, index=True)
    our_account: Optional[str] = Field(default=None, index=True)
    amount: float = Field(default=0.0, index=True)
    currency: PaymentCurrency = Field(
        default=PaymentCurrency.BYN,
        sa_column=Column(String, nullable=False, default=PaymentCurrency.BYN.value),
    )
    payer_name: Optional[str] = Field(default=None, index=True)
    payer_unp: Optional[str] = Field(default=None, index=True)
    payer_account: Optional[str] = Field(default=None, index=True)
    payment_document_raw: Optional[str] = None
    payment_document_number: Optional[str] = Field(default=None, index=True)
    payment_purpose: Optional[str] = None
    account_balance_after: Optional[float] = Field(default=None, index=True)

    raw_body: str
    parse_error: Optional[str] = None
    matched_order_id: Optional[int] = Field(
        default=None, foreign_key="order.id", index=True
    )
    matched_payment_id: Optional[int] = Field(default=None, index=True)
    match_meta: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(
        default_factory=datetime.now, sa_column_kwargs={"onupdate": datetime.now}
    )

    matched_order: Optional["Order"] = Relationship()


class OutgoingEmail(SQLModel, table=True):
    __tablename__ = "outgoing_email"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_outgoing_email_tenant_id"),
        ForeignKeyConstraint(["storefront_id"], ["storefront.id"], name="fk_outgoing_email_storefront_id"),
        ForeignKeyConstraint(["created_by_staff_user_id"], ["staff_users.id"], name="fk_outgoing_email_created_by_staff_user_id"),
        ForeignKeyConstraint(["sent_by_staff_user_id"], ["staff_users.id"], name="fk_outgoing_email_sent_by_staff_user_id"),
        ForeignKeyConstraint(["confirmed_by_staff_user_id"], ["staff_users.id"], name="fk_outgoing_email_confirmed_by_staff_user_id"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    # Nullable only for pre-workspace history. Legacy rows remain system-owned.
    tenant_id: Optional[int] = Field(default=None, index=True)
    storefront_id: Optional[int] = Field(default=None, index=True)
    account_id: str = Field(default="system", sa_column=Column(String(64), nullable=False, server_default="system"))
    version: int = Field(default=1, sa_column=Column(Integer, nullable=False, server_default="1"))
    cc_emails: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False, server_default=text("'[]'")))
    bcc_emails: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False, server_default=text("'[]'")))
    created_by_staff_user_id: Optional[int] = Field(default=None)
    sent_by_staff_user_id: Optional[int] = Field(default=None)
    confirmed_version: Optional[int] = None
    confirmed_hash: Optional[str] = None
    confirmed_by_staff_user_id: Optional[int] = Field(default=None)
    confirmed_at: Optional[datetime] = None
    send_started_at: Optional[datetime] = None
    send_token: Optional[str] = None
    status: str = Field(default="pending", sa_column=Column(String, index=True))
    delivery_projection_pending: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default=text("false")))
    in_reply_to: Optional[str] = None
    references: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False, server_default=text("'[]'")))
    retry_of_email_id: Optional[int] = Field(
        default=None, foreign_key="outgoing_email.id", index=True
    )
    order_id: Optional[int] = Field(default=None, foreign_key="order.id", index=True)
    customer_id: Optional[int] = Field(
        default=None, foreign_key="customer.id", index=True
    )

    recipient_email: str = Field(index=True)
    subject: str
    body_text: Optional[str] = None
    body_html: Optional[str] = None
    from_email: Optional[str] = None
    from_name: Optional[str] = None
    reply_to: Optional[str] = None
    attachments: Optional[List[Dict[str, Any]]] = Field(
        default=None, sa_column=Column(JSON)
    )
    error: Optional[str] = None

    sent_at: Optional[datetime] = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(
        default_factory=datetime.now, sa_column_kwargs={"onupdate": datetime.now}
    )

    order: Optional["Order"] = Relationship()
    customer: Optional["Customer"] = Relationship()


class Payment(SQLModel, table=True):
    __tablename__ = "payment"
    __table_args__ = (UniqueConstraint("id", "order_id", name="uq_payment_id_order"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="order.id", index=True)
    bank_receipt_id: Optional[int] = Field(
        default=None, foreign_key="bank_receipt.id", index=True
    )

    amount: float = Field(default=0.0)
    currency: PaymentCurrency = Field(
        default=PaymentCurrency.BYN,
        sa_column=Column(String, nullable=False, default=PaymentCurrency.BYN.value),
    )
    date: datetime = Field(default_factory=datetime.now)
    type: PaymentType = Field(
        default=PaymentType.PREPAYMENT, sa_column=Column(String, index=True)
    )

    comment: Optional[str] = Field(default=None)

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(
        default_factory=datetime.now, sa_column_kwargs={"onupdate": datetime.now}
    )

    order: "Order" = Relationship(back_populates="payments")
    bank_receipt: Optional[BankReceipt] = Relationship()

    def __str__(self):
        return f"Платеж {self.amount} BYN от {self.date.strftime('%d.%m.%Y')} ({self.type})"
