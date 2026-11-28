FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src

EXPOSE 8000

# One worker: the streams and LocalSharedStorage live in this process.
# Threads: Dash's streaming polls and report downloads each need a free thread.
CMD ["gunicorn", "src.main:app", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "8"]
