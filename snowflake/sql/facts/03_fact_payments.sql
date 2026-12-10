-- FACT_PAYMENTS. GRAIN: one row per payment ATTEMPT (an order can have a failed attempt and then a successful one).
--   NET_COLLECTED_AMOUNT  captured amount minus refunds, from the payment alone
--   COLLECTED_AMOUNT      same, but 0 when the order was cancelled (cancelled orders never count as revenue)
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE TABLE IF NOT EXISTS FACT_PAYMENTS (
    PAYMENT_ID            VARCHAR(24)   NOT NULL,
    ORDER_ID              VARCHAR(24)   NOT NULL,
    CUSTOMER_KEY          NUMBER(38,0)  NOT NULL,
    PAYMENT_DATE_KEY      NUMBER(8,0)   NOT NULL,
    PAYMENT_TS            TIMESTAMP_NTZ,
    METHOD                VARCHAR(20),
    STATUS                VARCHAR(20)   NOT NULL,
    AMOUNT                NUMBER(14,2),
    REFUNDED_AMOUNT       NUMBER(14,2)  NOT NULL,
    NET_COLLECTED_AMOUNT  NUMBER(14,2)  NOT NULL,
    COLLECTED_AMOUNT      NUMBER(14,2)  NOT NULL,
    IS_COLLECTED          BOOLEAN       NOT NULL,   -- COLLECTED_AMOUNT > 0
    _UPDATED_AT           TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE(),
    CONSTRAINT PK_FACT_PAYMENTS PRIMARY KEY (PAYMENT_ID)
);
