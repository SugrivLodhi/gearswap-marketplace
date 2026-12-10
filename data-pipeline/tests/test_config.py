import pytest

from src.config import ConfigError, load_settings

MONGO = {"MONGODB_URI": "mongodb://localhost:27017/gearswap"}


def test_minimal_config_has_no_snowflake():
    s = load_settings(MONGO)
    assert s.mongodb_database == "gearswap" and s.snowflake is None and s.batch_size == 5000
    with pytest.raises(ConfigError):
        s.require_snowflake()


def test_snowflake_config_and_validation():
    env = {**MONGO, "SNOWFLAKE_ACCOUNT": "acc", "SNOWFLAKE_USER": "u", "SNOWFLAKE_PRIVATE_KEY_PATH": "/k.p8"}
    s = load_settings(env)
    assert s.snowflake.role == "GEARSWAP_PIPELINE_ROLE" and s.snowflake.database == "GEARSWAP_ANALYTICS"
    with pytest.raises(ConfigError):
        load_settings({**MONGO, "SNOWFLAKE_ACCOUNT": "acc"})  # user + key missing
    with pytest.raises(ConfigError):
        load_settings({**env, "SNOWFLAKE_DATABASE": "x; DROP"})


def test_bad_values_are_rejected():
    for bad in [{}, {"MONGODB_URI": "mongodb://localhost:27017"}, {**MONGO, "PIPELINE_BATCH_SIZE": "0"}, {**MONGO, "PIPELINE_BATCH_SIZE": "abc"}]:
        with pytest.raises(ConfigError):
            load_settings(bad)
    assert load_settings({"MONGODB_URI": "mongodb://localhost:27017", "MONGODB_DATABASE": "d"}).mongodb_database == "d"
