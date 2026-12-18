FROM python:3.12-slim

# PyExecJS 需要 Node.js 运行时
RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONUNBUFFERED=1

# 默认启动靶场；跑采集见 docker-compose.yml 里的 crawler 服务
CMD ["python", "-m", "scripts.run_lab", "--host", "0.0.0.0", "--advertise-host", "lab"]
