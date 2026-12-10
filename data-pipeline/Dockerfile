# Build from the repository root (the image needs snowflake/sql for table DDL):
#   docker build -f data-pipeline/Dockerfile -t gearswap-pipeline .
# Python 3.12 on Linux: the Snowflake connector ships wheels for it.
FROM python:3.12-slim

WORKDIR /app
COPY data-pipeline/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY data-pipeline/src ./src
COPY snowflake/sql ./snowflake/sql

RUN useradd --system --uid 10001 pipeline && mkdir /work && chown pipeline /work
USER pipeline
ENV SNOWFLAKE_SQL_DIR=/app/snowflake/sql \
    PIPELINE_WORK_DIR=/work \
    PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "-m", "src.cli"]
CMD ["run"]
