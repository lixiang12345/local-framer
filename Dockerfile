# local-framer
# FastAPI backend + Vite/React frontend, single Docker image
#
# docker build -t local-framer .
# docker run -p 8177:8177 -e LOCAL_FRAMER_API_KEY=... -e LOCAL_FRAMER_BASE_URL=... local-framer

# --- frontend build ---
FROM node:20-slim AS frontend
WORKDIR /app
COPY canvas/package.json canvas/package-lock.json ./
RUN npm ci
COPY canvas/ ./
RUN npm run build

# --- runtime ---
FROM python:3.12-slim AS runtime
WORKDIR /app

# PyPI 国内镜像加速 + 超时重试
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple && \
    pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn

COPY requirements.txt ./
RUN pip install --no-cache-dir --default-timeout=120 --retries 5 -r requirements.txt

COPY --from=frontend /app/dist /app/canvas/dist
COPY server/ server/
COPY src/ src/
COPY scripts/ scripts/
COPY sources/ sources/
COPY tests/ tests/
COPY canvas/state.empty.json canvas/state.empty.json
COPY canvas/state.json canvas/state.json
COPY schema/ schema/

# 默认空画布;加载 demo 用 LF_STATE=/app/canvas/state.json
ENV LF_STATE=/app/canvas/state.empty.json
ENV LF_MODEL=gpt-5.6-sol
ENV LF_REASONING_EFFORT=xhigh

EXPOSE 8177
CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8177"]
