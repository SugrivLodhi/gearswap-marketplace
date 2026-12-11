-- RAW: append-only landing tables. Every extracted version of a record is kept,
-- tagged with the batch that loaded it. Nothing is cleaned here.
--
-- Privacy: email, password and other personal data are NEVER extracted from MongoDB.
-- Customers are identified only by their opaque USER_ID; DISPLAY_NAME is filled for
-- sellers (business names) and left NULL for buyers.
--
-- All timestamps are UTC (TIMESTAMP_NTZ). Money is INR with 2 decimals.
-- Snowflake PRIMARY KEY constraints are informational only (not enforced), so
-- uniqueness is enforced by the pipeline's MERGE and checked by data-quality tests.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.RAW;

CREATE FILE FORMAT IF NOT EXISTS CSV_FORMAT
    TYPE = CSV
    FIELD_DELIMITER = ','
    SKIP_HEADER = 1
    FIELD_OPTIONALLY_ENCLOSED_BY = '"'
    EMPTY_FIELD_AS_NULL = TRUE
    NULL_IF = ('')
    TIMESTAMP_FORMAT = 'YYYY-MM-DD HH24:MI:SS.FF3'
    ERROR_ON_COLUMN_COUNT_MISMATCH = TRUE;

CREATE STAGE IF NOT EXISTS GEARSWAP_STAGE
    FILE_FORMAT = CSV_FORMAT
    COMMENT = 'Internal stage the pipeline PUTs CSV batches into before COPY INTO';

CREATE TABLE IF NOT EXISTS USERS (
    USER_ID        VARCHAR(24)   NOT NULL,
    ROLE           VARCHAR(20)   NOT NULL,   -- BUYER | SELLER | SUPER_ADMIN
    DISPLAY_NAME   VARCHAR(200),             -- sellers only
    CITY           VARCHAR(100),
    STATE          VARCHAR(100),
    COUNTRY        VARCHAR(100),
    IS_DELETED     BOOLEAN,
    CREATED_AT     TIMESTAMP_NTZ,
    UPDATED_AT     TIMESTAMP_NTZ NOT NULL,
    _BATCH_ID      VARCHAR(64)   NOT NULL,
    _LOADED_AT     TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE()
);

CREATE TABLE IF NOT EXISTS PRODUCTS (
    PRODUCT_ID     VARCHAR(24)   NOT NULL,
    SELLER_ID      VARCHAR(24)   NOT NULL,
    NAME           VARCHAR(500),
    CATEGORY       VARCHAR(200),
    HSN_CODE       VARCHAR(8),
    GST_RATE       NUMBER(5,2),
    IS_DELETED     BOOLEAN,
    CREATED_AT     TIMESTAMP_NTZ,
    UPDATED_AT     TIMESTAMP_NTZ NOT NULL,
    _BATCH_ID      VARCHAR(64)   NOT NULL,
    _LOADED_AT     TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE()
);

-- One row per product variant (flattened from products.variants[]).
CREATE TABLE IF NOT EXISTS PRODUCT_VARIANTS (
    VARIANT_ID     VARCHAR(24)   NOT NULL,
    PRODUCT_ID     VARCHAR(24)   NOT NULL,
    SKU            VARCHAR(100),
    PRICE          NUMBER(12,2),
    STOCK          NUMBER(10,0),
    UPDATED_AT     TIMESTAMP_NTZ NOT NULL,   -- the parent product's updatedAt
    _BATCH_ID      VARCHAR(64)   NOT NULL,
    _LOADED_AT     TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE()
);

CREATE TABLE IF NOT EXISTS ORDERS (
    ORDER_ID          VARCHAR(24)   NOT NULL,
    BUYER_ID          VARCHAR(24)   NOT NULL,
    STATUS            VARCHAR(20)   NOT NULL,  -- PENDING|PAID|SHIPPED|COMPLETED|CANCELLED
    DISCOUNT_CODE     VARCHAR(50),
    TAXABLE_SUBTOTAL  NUMBER(14,2),
    DISCOUNT          NUMBER(14,2),
    TOTAL_GST         NUMBER(14,2),
    GRAND_TOTAL       NUMBER(14,2),
    CANCELLED_AT      TIMESTAMP_NTZ,
    CREATED_AT        TIMESTAMP_NTZ,
    UPDATED_AT        TIMESTAMP_NTZ NOT NULL,
    _BATCH_ID         VARCHAR(64)   NOT NULL,
    _LOADED_AT        TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE()
);

-- One row per order line (flattened from orders.items[]). Key: (ORDER_ID, LINE_NUMBER).
CREATE TABLE IF NOT EXISTS ORDER_ITEMS (
    ORDER_ID         VARCHAR(24)   NOT NULL,
    LINE_NUMBER      NUMBER(4,0)   NOT NULL,  -- position in the source array, starting at 1
    PRODUCT_ID       VARCHAR(24)   NOT NULL,
    SELLER_ID        VARCHAR(24)   NOT NULL,
    VARIANT_ID       VARCHAR(24),
    SKU              VARCHAR(100),
    QUANTITY         NUMBER(6,0),
    UNIT_PRICE       NUMBER(12,2),            -- GST-exclusive
    TAXABLE_AMOUNT   NUMBER(14,2),
    GST_RATE         NUMBER(5,2),
    GST_AMOUNT       NUMBER(14,2),
    TOTAL_AMOUNT     NUMBER(14,2),            -- taxable + GST
    UPDATED_AT       TIMESTAMP_NTZ NOT NULL,  -- the parent order's updatedAt
    _BATCH_ID        VARCHAR(64)   NOT NULL,
    _LOADED_AT       TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE()
);

CREATE TABLE IF NOT EXISTS PAYMENTS (
    PAYMENT_ID       VARCHAR(24)   NOT NULL,
    ORDER_ID         VARCHAR(24)   NOT NULL,
    BUYER_ID         VARCHAR(24)   NOT NULL,
    AMOUNT           NUMBER(14,2),
    CURRENCY         VARCHAR(3),
    METHOD           VARCHAR(20),
    STATUS           VARCHAR(20)   NOT NULL,  -- CREATED|CAPTURED|FAILED|REFUNDED
    REFUNDED_AMOUNT  NUMBER(14,2),
    CREATED_AT       TIMESTAMP_NTZ,
    UPDATED_AT       TIMESTAMP_NTZ NOT NULL,
    _BATCH_ID        VARCHAR(64)   NOT NULL,
    _LOADED_AT       TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE()
);
