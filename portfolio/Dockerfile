FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY portfolio/dashboard/package*.json ./
RUN npm ci --legacy-peer-deps --no-audit
COPY portfolio/dashboard/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY portfolio/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd -u 10001 -M desk && mkdir -p portfolio/state && chown desk portfolio/state
COPY code/*.py code/
COPY code/evaluation/main.py code/evaluation/
COPY portfolio/app/ portfolio/app/
COPY --from=web /web/dist/ portfolio/dashboard/dist/
USER desk
EXPOSE 8000
CMD ["python","-m","uvicorn","portfolio.app.api:app","--host","0.0.0.0","--port","8000","--no-access-log"]
