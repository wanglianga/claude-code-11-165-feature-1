# ---- 前端构建阶段 ----
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
ENV npm_config_registry=https://registry.npmmirror.com
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# ---- 后端运行阶段（FastAPI 同时托管前端静态产物与 /api） ----
FROM python:3.12-slim AS backend
WORKDIR /app
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PYTHONUNBUFFERED=1 \
    APP_DB_PATH=/data/app.db \
    APP_FRONTEND_DIST=/app/frontend/dist \
    APP_TICK_SECONDS=1
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/scripts ./scripts
COPY --from=frontend /app/frontend/dist /app/frontend/dist
RUN mkdir -p /data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
