# One image, two roles: `relay` and `client`. The role is the first argument.

# -- the libraries, exactly the versions in uv.lock ---------------------------
FROM python:3.12-slim AS libraries

ENV UV_PYTHON=/usr/local/bin/python3 \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1 \
    UV_HTTP_TIMEOUT=120

RUN pip install --no-cache-dir --timeout 120 --retries 10 uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# -- the image that runs ------------------------------------------------------
FROM python:3.12-slim

# Not root. A new volume mounted on /data takes the owner that /data has here.
RUN useradd --system --no-create-home linkchat \
 && install --directory --owner linkchat /data

# This image brings Python's own library uncompiled. Without this, every process would
# compile it again when it starts, and a relay would take seconds more to come back.
RUN python -m compileall -q -j 0 -x '/(test|idlelib|site-packages|ensurepip)/' \
    /usr/local/lib/python3.12

WORKDIR /app
COPY --from=libraries /app/.venv ./.venv
COPY docker/entrypoint.sh ./
# Last, and found through PYTHONPATH instead of installed: after a change in our code
# a build copies this folder and downloads nothing.
COPY src ./src
RUN python -m compileall -q src

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER linkchat
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
