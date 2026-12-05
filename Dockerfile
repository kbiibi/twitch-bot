FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --uid 10001 --create-home bot \
    && mkdir -p /app/data \
    && chown bot:bot /app/data

COPY --chown=bot:bot main.py .
COPY --chown=bot:bot twitch_bot/ twitch_bot/
USER bot
EXPOSE 8080
CMD ["python", "main.py"]
