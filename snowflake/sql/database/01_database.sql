-- Creates the analytics database. Idempotent.
USE ROLE SYSADMIN;

CREATE DATABASE IF NOT EXISTS {{DB}}
    COMMENT = 'GearSwap analytics warehouse (loaded from MongoDB by the data pipeline)';
