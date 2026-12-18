FROM python:3.12-slim

# Browsers live outside any user's home, so the non-root "app" user can read them.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .

# libatomic1 is needed by Playwright's own driver before it can install Chromium.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && pip install --no-cache-dir -r requirements.txt \
 && playwright install --with-deps chromium \
 && chmod -R a+rX /ms-playwright \
 && rm -rf /var/lib/apt/lists/*

COPY . .
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh \
 && useradd -m app \
 && mkdir -p data \
 && chown app data

# Starts as root only to fix the data folder's owner, then runs the app as "app".
ENTRYPOINT ["/docker-entrypoint.sh"]
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]