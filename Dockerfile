# DataPulse runtime image. Pinned base image and pinned Python dependencies.
FROM python:3.12.16-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md alembic.ini ./
COPY src ./src
COPY migrations ./migrations
COPY dashboard ./dashboard
RUN pip install --no-cache-dir --no-deps -e .

RUN useradd --create-home --uid 10001 datapulse
USER datapulse

EXPOSE 8501
CMD ["streamlit", "run", "dashboard/app.py", "--server.port=8501", "--server.address=0.0.0.0"]
