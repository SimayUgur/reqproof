# Minimal image for CI usage: `docker run --rm -v "$PWD":/work reqproof analyze docs/`
FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
RUN pip install --no-cache-dir build && python -m build --wheel --outdir /dist

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 reqproof
COPY --from=build /dist/*.whl /tmp/
RUN pip install --no-cache-dir "$(ls /tmp/*.whl)[server]" && rm /tmp/*.whl
USER reqproof
WORKDIR /work
ENTRYPOINT ["reqproof"]
CMD ["--help"]
