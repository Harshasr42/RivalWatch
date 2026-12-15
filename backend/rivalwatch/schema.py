"""Intelligence layer: the profile schema. Every item carries its verbatim evidence excerpt.
Absent fields stay empty (None / []), never inferred.

Stored / evaluated keys are stable (name, price, period, included, evidence). Alternative names are accepted on
input and readable as properties: plan_name, amount, billing_period, included_limits, source_quote.
"""
import re

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

PROMPT_VERSION = "p4"  # p4: integrations, customers, compliance, trial terms + custom watch questions
SCHEMA_VERSION = "s3"  # s3: additive optional fields over s2 (s1/s2 profiles still validate)
MAX_WATCHES = 10  # custom watch questions per competitor

_SOURCE_QUOTE = Field(min_length=1, validation_alias=AliasChoices("evidence", "source_quote"),
                      description="Verbatim excerpt copied from the page text")
# unambiguous symbols only: a bare "$", "¥" or "kr" names several currencies and is rejected (never guessed)
_CURRENCY_SYMBOLS = {"US$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "A$": "AUD", "C$": "CAD", "R$": "BRL"}
# canonical stored period -> billing_period vocabulary
_PERIODS = {"month": ("month", "monthly", "mo", "/mo", "per month", "a month"),
            "year": ("year", "yearly", "annual", "annually", "yr", "/yr", "per year", "a year"),
            "one-time": ("one-time", "one time", "once", "lifetime"),
            "custom": ("custom", "contact sales", "quote")}
_BILLING = {"month": "monthly", "year": "annual", "one-time": "one_time", "custom": "custom"}


# "$12/user/month billed yearly": the number is the monthly rate; "yearly" only describes the billing term
MONTHLY_RATE = re.compile(r"/\s*(user\s*/\s*|seat\s*/\s*)?(mo\b|month)|per\s+(user\s+|seat\s+)?month|a month|monthly", re.I)
_ANNUAL_BILLING = re.compile(r"billed\s+(yearly|annually)|annual(ly)?\s+billing|billed\s+per\s+year", re.I)


def norm_period(v: str | None) -> str | None:
    if v is None or not v.strip():
        return None
    s = v.strip().lower()
    return next((k for k, syn in _PERIODS.items() if s in syn), s)


class _Fact(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    value: str = Field(min_length=1)
    evidence: str = _SOURCE_QUOTE
    self_confidence: float | None = Field(default=None, ge=0, le=1)
    category: str | None = Field(default=None, description="Short category, e.g. security, analytics, integrations")
    claim: str | None = Field(default=None, description="The claim as the page states it, if different from value")
    target_persona: str | None = Field(default=None, description="Who this is aimed at, only if stated")
    differentiator_tag: str | None = Field(default=None, description="e.g. unique | parity | table_stakes; null if unclear")

    @property
    def source_quote(self) -> str:
        return self.evidence


class FeatureFact(_Fact):
    pass


class PositioningFact(_Fact):
    pass


class PricingTier(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1, validation_alias=AliasChoices("name", "plan_name"))
    price: float | None = Field(default=None, ge=0, validation_alias=AliasChoices("price", "amount"),
                                description="Numeric price; null if not stated / contact sales")
    currency: str | None = Field(default=None, description="ISO 4217 code: USD, EUR, INR, GBP, ...")
    period: str | None = Field(default=None, validation_alias=AliasChoices("period", "billing_period"),
                               description="month | year | one-time | custom | null")
    usage_unit: str | None = Field(default=None, description="Billing unit if stated, e.g. per user, per 1k events")
    included: list[str] = Field(default_factory=list, validation_alias=AliasChoices("included", "included_limits"))
    target_segment: str | None = Field(default=None, description="Who the plan is for, only if stated")
    billing_note: str | None = Field(default=None, description="Billing cadence if it differs from the price period")
    evidence: str = _SOURCE_QUOTE
    self_confidence: float | None = Field(default=None, ge=0, le=1)

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, v):
        if v is None or v == "":
            return None
        if not isinstance(v, str):
            raise ValueError("currency must be a 3-letter ISO code")
        v = v.strip().upper()
        v = _CURRENCY_SYMBOLS.get(v, v)
        if len(v) != 3 or not v.isalpha():
            raise ValueError("currency must be a 3-letter ISO code")
        return v

    @field_validator("period", mode="before")
    @classmethod
    def _period(cls, v):
        return norm_period(v) if isinstance(v, str) else v

    @model_validator(mode="after")
    def _monthly_rate_billed_yearly(self):
        if self.period == "year" and self.price is not None and MONTHLY_RATE.search(self.evidence or "") \
                and _ANNUAL_BILLING.search(self.evidence or ""):
            self.period, self.billing_note = "month", "billed annually"
        return self

    @property
    def plan_name(self) -> str:
        return self.name

    @property
    def amount(self) -> float | None:
        return self.price

    @property
    def billing_period(self) -> str | None:
        return _BILLING.get(self.period, self.period) if self.period else None

    @property
    def included_limits(self) -> list[str]:
        return self.included

    @property
    def source_quote(self) -> str:
        return self.evidence


class WatchAnswer(BaseModel):
    """Answer to a user's custom watch question, cited like any other fact (only when the page states it)."""
    model_config = ConfigDict(populate_by_name=True)

    question: str = Field(min_length=1, description="The watch question, copied exactly as asked")
    value: str = Field(min_length=1, description="Short answer as the page states it")
    evidence: str = _SOURCE_QUOTE
    self_confidence: float | None = Field(default=None, ge=0, le=1)


class Role(BaseModel):
    """Open role on a careers page (extension used by the hiring-signal feature)."""
    model_config = ConfigDict(populate_by_name=True)

    title: str = Field(min_length=1)
    department: str | None = None
    location: str | None = None
    evidence: str = _SOURCE_QUOTE
    self_confidence: float | None = Field(default=None, ge=0, le=1)


class Profile(BaseModel):
    value_proposition: PositioningFact | None = None
    target_market: PositioningFact | None = None
    features: list[FeatureFact] = Field(default_factory=list)
    pricing_tiers: list[PricingTier] = Field(default_factory=list)
    open_roles: list[Role] = Field(default_factory=list)
    # s3 (all optional, evidence-backed; empty when the page does not state them)
    integrations: list[FeatureFact] = Field(default_factory=list, description="Named third-party integrations")
    customers: list[FeatureFact] = Field(default_factory=list, description="Customers / logos the page claims")
    compliance: list[FeatureFact] = Field(default_factory=list, description="Certifications, e.g. SOC 2, ISO 27001")
    trial: PositioningFact | None = Field(default=None, description="Free trial / freemium terms")
    watches: list[WatchAnswer] = Field(default_factory=list, description="Answers to the custom watch questions")

    def items(self) -> list[tuple[str, str, BaseModel]]:
        """(field, key, item) for every evidenced item — used by confidence and evaluation."""
        out: list[tuple[str, str, BaseModel]] = []
        for f in ("value_proposition", "target_market", "trial"):
            it = getattr(self, f)
            if it:
                out.append((f, f, it))
        out += [("features", it.value, it) for it in self.features]
        out += [("pricing_tiers", it.name, it) for it in self.pricing_tiers]
        out += [("open_roles", it.title, it) for it in self.open_roles]
        for f in ("integrations", "customers", "compliance"):
            out += [(f, it.value, it) for it in getattr(self, f)]
        out += [("watches", it.question, it) for it in self.watches]
        return out
