FROM python:3.13-alpine

# 파이썬 기본 기능만 쓰므로 따로 설치할 것이 없다. 그래서 빌드가 금방 끝난다.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY app /app
# 화면 아래에 버전을 보여 주기 위해 함께 넣는다.
COPY config.yaml /app/config.yaml

CMD ["python3", "/app/server.py"]
