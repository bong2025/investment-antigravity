# 🐳 안티그래비티 투자 봇 - Docker 설정
# Python 3.11 슬림 이미지 (가볍고 빠름)
FROM python:3.11-slim

# 작업 디렉토리 설정
WORKDIR /app

# 시스템 패키지 설치 (pandas 등에 필요)
RUN apt-get update && apt-get install -y \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# 파이썬 패키지 먼저 설치 (캐싱 최적화)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 앱 코드 복사 (static 폴더 포함)
COPY main.py .
COPY static/ ./static/

# 포트 노출 (FastAPI 서버)
EXPOSE 8000

# 봇 실행
CMD ["python", "main.py"]
