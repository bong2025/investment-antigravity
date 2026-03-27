# 🐳 안티그래비티 투자 봇 - Docker 설정
FROM python:3.11-slim

# 작업 디렉토리 설정
WORKDIR /app

# 시스템 패키지 설치
RUN apt-get update && apt-get install -y \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# 파이썬 패키지 설치
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 전체 소스 코드 복사 ( .dockerignore 에 설정된 파일은 제외됨 )
COPY . .

# 포트 노출
EXPOSE 8000

# 봇 실행
CMD ["python", "main.py"]
