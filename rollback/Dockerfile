FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv

WORKDIR /srv
COPY pyproject.toml uv.lock ./
# Compiled now, because the user below may not write there and would compile on every start.
RUN uv sync --frozen --no-dev --no-cache --compile-bytecode

COPY rollback ./rollback
RUN useradd --create-home runner && mkdir /logs /data && chown runner /logs /data
USER runner

ENV PATH="/srv/.venv/bin:$PATH"
EXPOSE 8001
CMD ["uvicorn", "rollback.main:app", "--host", "0.0.0.0", "--port", "8001"]
