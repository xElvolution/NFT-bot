"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-05-31

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "collections",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("chain", sa.String(32), nullable=False),
        sa.Column("contract_address", sa.String(64), nullable=False),
        sa.Column("slug", sa.String(255)),
        sa.Column("name", sa.String(255)),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("blacklisted", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("paused_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("chain", "contract_address", name="uq_collection_chain_contract"),
    )
    op.create_index("ix_collections_chain", "collections", ["chain"])
    op.create_index("ix_collections_contract_address", "collections", ["contract_address"])
    op.create_index("ix_collections_slug", "collections", ["slug"])

    op.create_table(
        "collection_metrics",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "collection_id",
            sa.Integer,
            sa.ForeignKey("collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("floor_eth", sa.Float),
        sa.Column("median_top_n_floor_eth", sa.Float),
        sa.Column("best_offer_eth", sa.Float),
        sa.Column("spread_percent", sa.Float),
        sa.Column("volume_24h_eth", sa.Float),
        sa.Column("volume_7d_eth", sa.Float),
        sa.Column("sales_count_24h", sa.Integer),
        sa.Column("holder_count", sa.Integer),
        sa.Column("listing_count", sa.Integer),
        sa.Column("offer_count", sa.Integer),
        sa.Column("listing_concentration", sa.Float),
        sa.Column("sales_velocity_per_hour", sa.Float),
        sa.Column("score", sa.Float),
        sa.Column("observed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "ix_metrics_collection_observed",
        "collection_metrics",
        ["collection_id", "observed_at"],
    )

    marketplace_enum = sa.Enum("reservoir", "opensea", "blur", name="marketplace")
    offer_status_enum = sa.Enum(
        "pending", "active", "outbid", "filled", "expired", "cancelled", "rejected",
        name="offerstatus",
    )
    listing_status_enum = sa.Enum(
        "pending", "active", "sold", "repriced", "expired", "cancelled", name="listingstatus"
    )
    ignored_reason_enum = sa.Enum(
        "abnormal", "insufficient_book", "blacklisted_collection", name="ignoredofferreason"
    )
    risk_event_enum = sa.Enum(
        "volume_collapse", "sales_collapse", "thin_order_book", "floor_crash",
        "wash_suspected", "manual_pause", name="riskeventtype",
    )

    op.create_table(
        "offers",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "collection_id",
            sa.Integer,
            sa.ForeignKey("collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("marketplace", marketplace_enum, nullable=False),
        sa.Column("external_id", sa.String(255)),
        sa.Column("price_eth", sa.Float, nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False, server_default="1"),
        sa.Column("status", offer_status_enum, nullable=False),
        sa.Column("is_ours", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("placed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("filled_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("notes", sa.Text),
    )
    op.create_index("ix_offers_collection_id", "offers", ["collection_id"])
    op.create_index("ix_offers_status", "offers", ["status"])
    op.create_index("ix_offers_external_id", "offers", ["external_id"])

    op.create_table(
        "ignored_offers",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "collection_id",
            sa.Integer,
            sa.ForeignKey("collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("marketplace", marketplace_enum),
        sa.Column("external_id", sa.String(255)),
        sa.Column("price_eth", sa.Float, nullable=False),
        sa.Column("floor_at_observation_eth", sa.Float),
        sa.Column("reason", ignored_reason_enum, nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_ignored_collection_id", "ignored_offers", ["collection_id"])

    op.create_table(
        "inventory",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "collection_id",
            sa.Integer,
            sa.ForeignKey("collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_id", sa.String(128), nullable=False),
        sa.Column("cost_basis_eth", sa.Float, nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("acquired_via_offer_id", sa.BigInteger, sa.ForeignKey("offers.id", ondelete="SET NULL")),
        sa.Column("sold", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("sold_at", sa.DateTime(timezone=True)),
        sa.Column("sale_price_eth", sa.Float),
        sa.Column("realized_pnl_eth", sa.Float),
        sa.UniqueConstraint("collection_id", "token_id", "acquired_at", name="uq_inventory_token"),
    )
    op.create_index("ix_inventory_collection_id", "inventory", ["collection_id"])
    op.create_index("ix_inventory_sold", "inventory", ["sold"])
    op.create_index("ix_inventory_token_id", "inventory", ["token_id"])

    op.create_table(
        "listings",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "inventory_id",
            sa.BigInteger,
            sa.ForeignKey("inventory.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("marketplace", marketplace_enum, nullable=False),
        sa.Column("external_id", sa.String(255)),
        sa.Column("price_eth", sa.Float, nullable=False),
        sa.Column("status", listing_status_enum, nullable=False),
        sa.Column("listed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("sold_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_listings_inventory_id", "listings", ["inventory_id"])
    op.create_index("ix_listings_status", "listings", ["status"])
    op.create_index("ix_listings_external_id", "listings", ["external_id"])

    op.create_table(
        "trades",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "collection_id",
            sa.Integer,
            sa.ForeignKey("collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_id", sa.String(128), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("price_eth", sa.Float, nullable=False),
        sa.Column("fees_eth", sa.Float, nullable=False, server_default="0"),
        sa.Column("royalty_eth", sa.Float, nullable=False, server_default="0"),
        sa.Column("marketplace", marketplace_enum, nullable=False),
        sa.Column("external_id", sa.String(255)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("pnl_eth", sa.Float),
        sa.Column("inventory_id", sa.BigInteger, sa.ForeignKey("inventory.id", ondelete="SET NULL")),
    )
    op.create_index("ix_trades_collection_id", "trades", ["collection_id"])
    op.create_index("ix_trades_occurred_at", "trades", ["occurred_at"])

    op.create_table(
        "risk_events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "collection_id",
            sa.Integer,
            sa.ForeignKey("collections.id", ondelete="CASCADE"),
        ),
        sa.Column("event_type", risk_event_enum, nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="warn"),
        sa.Column("details", sa.Text),
        sa.Column("paused_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_risk_collection_id", "risk_events", ["collection_id"])
    op.create_index("ix_risk_created_at", "risk_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("risk_events")
    op.drop_table("trades")
    op.drop_table("listings")
    op.drop_table("inventory")
    op.drop_table("ignored_offers")
    op.drop_table("offers")
    op.drop_table("collection_metrics")
    op.drop_table("collections")
    for enum_name in (
        "riskeventtype",
        "ignoredofferreason",
        "listingstatus",
        "offerstatus",
        "marketplace",
    ):
        sa.Enum(name=enum_name).drop(op.get_bind(), checkfirst=True)
