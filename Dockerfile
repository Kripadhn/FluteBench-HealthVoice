# The results page and the review screen. Needs no model, key or network once built.
FROM python:3.13-slim
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
COPY src src
RUN uv sync --locked --no-dev --extra app
COPY cases cases
COPY runs runs
COPY reports reports
RUN useradd --create-home app && mkdir -p build && chown -R app reports build
USER app
EXPOSE 8000 8100
CMD [".venv/bin/flutebench", "demo", "--host", "0.0.0.0"]
