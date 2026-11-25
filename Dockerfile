# syntax=docker/dockerfile:1

# Pinned by digest so every build gets the same image. Update tag and digest together.
ARG PYTHON_IMAGE=python:3.11-slim@sha256:61e01f72680f86a5279ad510818ab7b2ee9f049822589d4e34e33e044360356c

FROM ${PYTHON_IMAGE} AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt .
RUN pip install -r requirements.txt

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="Beagle" \
  org.opencontainers.image.description="On-call agent that sniffs out the cause, waits for your nod"

ENV PATH=/opt/venv/bin:$PATH \
  PYTHONDONTWRITEBYTECODE=1 \
  PYTHONUNBUFFERED=1 \
  GRADIO_SERVER_NAME=0.0.0.0 \
  GRADIO_SERVER_PORT=7860 \
  GRADIO_ANALYTICS_ENABLED=False \
  AUDIT_PATH=/data/audit.jsonl

# Runs as a normal user; the app can only write to /data
RUN useradd --create-home --uid 1000 beagle && mkdir /data && chown beagle /data

COPY --from=build /opt/venv /opt/venv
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
