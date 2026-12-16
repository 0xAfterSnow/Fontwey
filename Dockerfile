FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && playwright install --with-deps chromium
COPY . .
RUN useradd -m app && mkdir -p data && chown app data
# Playwright installs browsers per user, so move them where "app" can read them.
RUN mv /root/.cache /home/app/.cache && chown -R app /home/app/.cache
USER app
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
