FROM python:3.11-slim

# Hugging Face Spaces runs the container as user 1000; Azure Container Apps is fine with it too.
RUN useradd -m -u 1000 user
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=user . .
USER user

# Listen on all interfaces inside the container (Gradio's default is 127.0.0.1, unreachable from outside).
ENV GRADIO_SERVER_NAME=0.0.0.0 GRADIO_SERVER_PORT=7860 PYTHONUNBUFFERED=1
EXPOSE 7860
CMD ["python", "app.py"]
