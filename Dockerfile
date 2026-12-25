# Rescoring and the results page. Needs no model, key or network once built.
FROM python:3.13-slim
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src src
RUN uv sync --locked --no-dev
COPY cases cases
COPY runs runs
RUN useradd --create-home app && mkdir -p reports build && chown app reports build
USER app
EXPOSE 8000
CMD [".venv/bin/flutebench", "demo", "--host", "0.0.0.0"]
