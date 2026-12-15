# UGENTIX on Hugging Face Spaces (Docker SDK)
#
# One process serves the API and the built UI on 7860, which is the port a Docker Space expects.
# No secret is baked in: every key comes from the Space's secrets at run time.

FROM node:22-slim AS ui
WORKDIR /ui
COPY ugentix-frontend/package*.json ./
RUN npm ci
COPY ugentix-frontend/ ./
RUN npm run build

FROM python:3.12-slim

# Hosted defaults. Supply SECRET_KEY and provider credentials as service variables.
ENV UGENTIX_PUBLIC=1 MAX_ACTIVE_SIMULATIONS=1 MAX_ACTIVE_SIMULATIONS_PER_USER=1
ENV LLM_MODE=require UGENTIX_LLM_FAILOVER=1 UGENTIX_STRICT_REAL_DATA=1
ENV LLM_PROVIDER=gemini GROQ_MODEL=openai/gpt-oss-120b UGENTIX_SEARCH_PROVIDERS=gemini,tavily,brave,serper

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    FRONTEND_DIST=/app/ugentix-backend/frontend_dist \
    DATABASE_URL=sqlite:////data/ugentix.db \
    HOME=/home/user

# Chromium's shared libraries: the same set `playwright install-deps chromium` pulls in, listed explicitly so the
# image does not need the playwright CLI's apt helper at build time.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates tini \
      libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 \
      libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libpango-1.0-0 libcairo2 \
      libasound2 libatspi2.0-0 \
      fonts-liberation fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
COPY ugentix-backend/requirements.txt /app/ugentix-backend/requirements.txt
RUN pip install --no-cache-dir -r /app/ugentix-backend/requirements.txt \
    && python -m playwright install chromium \
    && rm -rf /root/.cache/ms-playwright/.links

# The app, with the built UI already inside ugentix-backend/frontend_dist (see DEPLOY-HF.md).
COPY ugentix-backend /app/ugentix-backend
COPY --from=ui /ui/dist /app/ugentix-backend/frontend_dist

RUN mkdir -p /data \
    && useradd --create-home --uid 1000 user \
    && chown -R user:user /app /ms-playwright /data

USER user
WORKDIR /app/ugentix-backend

EXPOSE 7860

ENTRYPOINT ["tini", "--"]
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-7860}\""]
