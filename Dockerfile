# syntax=docker/dockerfile:1

# Pinned by digest so every build gets the same image. Update tag and digest together.
ARG PYTHON_IMAGE=python:3.11-slim@sha256:61e01f72680f86a5279ad510818ab7b2ee9f049822589d4e34e33e044360356c

FROM ${PYTHON_IMAGE} AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt .
RUN pip install -r requirements.txt

# actionlint checks generated GitHub workflows. Pinned version, and the build fails if the download doesn't match its checksum.
ARG ACTIONLINT_VERSION=1.7.12
ARG ACTIONLINT_SHA256=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
ADD https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz /tmp/actionlint.tgz
RUN echo "${ACTIONLINT_SHA256}  /tmp/actionlint.tgz" | sha256sum -c - \
  && tar -xzf /tmp/actionlint.tgz -C /usr/local/bin actionlint

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="Beagle" \
  org.opencontainers.image.description="On-call agent that sniffs out the cause, waits for your nod"

ENV PATH=/opt/venv/bin:$PATH \
  PYTHONDONTWRITEBYTECODE=1 \
  PYTHONUNBUFFERED=1 \
  GRADIO_SERVER_NAME=0.0.0.0 \
  GRADIO_SERVER_PORT=7860 \
  GRADIO_ANALYTICS_ENABLED=False \
  AUDIT_PATH=/dev/stdout

# Runs as a normal user that can't change its own code. The audit log goes to stdout, where the platform keeps it.
RUN useradd --create-home --uid 1000 beagle

COPY --from=build /opt/venv /opt/venv
COPY --from=build /usr/local/bin/actionlint /usr/local/bin/actionlint
WORKDIR /app
COPY app.py beagle.svg ./
COPY agent/ agent/
# demo/keys holds the scoring answers, so it stays out of the image
COPY demo/scenarios/ demo/scenarios/

USER beagle
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7860/', timeout=4)"]
CMD ["python", "app.py"]
