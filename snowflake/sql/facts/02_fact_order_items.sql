-- FACT_ORDER_ITEMS. GRAIN: one row per order line (an order for 2 guitars and an amp has 2 rows).
-- Needed because revenue questions are asked per product / category / seller, and one order can
-- span several of each. Order-level money is ALLOCATED to lines in proportion to each line's
-- total; the allocation is done with running totals so the lines always add back to the order
-- to the paisa (no rounding drift).
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE TABLE IF NOT EXISTS FACT_ORDER_ITEMS (
    ORDER_ID           VARCHAR(24)   NOT NULL,
    LINE_NUMBER        NUMBER(4,0)   NOT NULL,
    ORDER_DATE_KEY     NUMBER(8,0)   NOT NULL,
    CUSTOMER_KEY       NUMBER(38,0)  NOT NULL,
    PRODUCT_KEY        NUMBER(38,0)  NOT NULL,
    VARIANT_KEY        NUMBER(38,0)  NOT NULL,
    SELLER_KEY         NUMBER(38,0)  NOT NULL,
    SKU                VARCHAR(100),
    QUANTITY           NUMBER(6,0),
    UNIT_PRICE         NUMBER(12,2),
    TAXABLE_AMOUNT     NUMBER(14,2),
    GST_AMOUNT         NUMBER(14,2),
    LINE_TOTAL         NUMBER(14,2),
    ALLOCATED_DISCOUNT NUMBER(14,2)  NOT NULL,
    COLLECTED_AMOUNT   NUMBER(14,2)  NOT NULL,   -- this line's share of the order's COLLECTED_AMOUNT
    COLLECTED_EX_GST   NUMBER(14,2)  NOT NULL,   -- this line's share of the order's COLLECTED_EX_GST (net revenue)
    IS_CANCELLED       BOOLEAN       NOT NULL,
    IS_REVENUE_ORDER   BOOLEAN       NOT NULL,
    _UPDATED_AT        TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE(),
    CONSTRAINT PK_FACT_ORDER_ITEMS PRIMARY KEY (ORDER_ID, LINE_NUMBER)
);
