-- FACT_ORDERS. GRAIN: one row per order.
-- A fact table holds the MEASURABLE EVENTS of the business (an order was placed, a payment was made)
-- as numbers, plus keys pointing at the dimensions that describe them (who, when, what).
--
-- Money columns, and the difference that matters:
--   ORDER_VALUE        what the customer was asked to pay (grand total). NOT revenue.
--   COLLECTED_AMOUNT   money actually kept, incl. GST: captured payments minus refunds, 0 for cancelled orders.
--   COLLECTED_EX_GST   the same, with GST removed. This is the headline "net revenue".
-- See docs/business-metrics.md for the full rules.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE TABLE IF NOT EXISTS FACT_ORDERS (
    ORDER_ID          VARCHAR(24)   NOT NULL,
    CUSTOMER_KEY      NUMBER(38,0)  NOT NULL,
    ORDER_DATE_KEY    NUMBER(8,0)   NOT NULL,
    ORDER_TS          TIMESTAMP_NTZ,
    STATUS            VARCHAR(20)   NOT NULL,
    IS_CANCELLED      BOOLEAN       NOT NULL,
    DISCOUNT_CODE     VARCHAR(50),
    ITEM_COUNT        NUMBER(4,0)   NOT NULL,
    UNITS             NUMBER(8,0)   NOT NULL,
    TAXABLE_SUBTOTAL  NUMBER(14,2),
    DISCOUNT          NUMBER(14,2),
    TOTAL_GST         NUMBER(14,2),
    ORDER_VALUE       NUMBER(14,2),
    COLLECTED_AMOUNT  NUMBER(14,2)  NOT NULL,
    COLLECTED_EX_GST  NUMBER(14,2)  NOT NULL,
    REFUNDED_AMOUNT   NUMBER(14,2)  NOT NULL,
    IS_REVENUE_ORDER  BOOLEAN       NOT NULL,   -- COLLECTED_AMOUNT > 0
    _UPDATED_AT       TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE(),
    CONSTRAINT PK_FACT_ORDERS PRIMARY KEY (ORDER_ID)
);
