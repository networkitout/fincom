FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FINCOM_HOST=0.0.0.0 \
    FINCOM_DB=/data/fincom.sqlite3

WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY fincom /app/fincom
COPY static /app/static
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "fincom"]
