-- DIM_CUSTOMERS: one row per buyer. Contains NO personal data: no name, no email.
-- Surrogate key CUSTOMER_KEY (what facts point at) is separate from the business key CUSTOMER_ID
-- (the MongoDB id), so the warehouse is insulated from source-system id changes.
-- Slowly changing dimension TYPE 1: when a customer moves city we overwrite it, so history reports
-- show their CURRENT location. (Type 2 would keep versions; not needed yet.)
-- Row -1 is the "unknown" member: facts that arrive before their dimension row point at it
-- instead of being dropped.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE TABLE IF NOT EXISTS DIM_CUSTOMERS (
    CUSTOMER_KEY   NUMBER(38,0) AUTOINCREMENT START 1 INCREMENT 1,
    CUSTOMER_ID    VARCHAR(24)  NOT NULL,
    CITY           VARCHAR(100),
    STATE          VARCHAR(100),
    COUNTRY        VARCHAR(100),
    SIGNUP_DATE    DATE,
    IS_DELETED     BOOLEAN      NOT NULL,
    _UPDATED_AT    TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE(),
    CONSTRAINT PK_DIM_CUSTOMERS PRIMARY KEY (CUSTOMER_KEY)
);

INSERT INTO DIM_CUSTOMERS (CUSTOMER_KEY, CUSTOMER_ID, CITY, STATE, COUNTRY, SIGNUP_DATE, IS_DELETED)
SELECT -1, 'UNKNOWN', 'Unknown', 'Unknown', 'Unknown', NULL, FALSE
WHERE NOT EXISTS (SELECT 1 FROM DIM_CUSTOMERS WHERE CUSTOMER_KEY = -1);
