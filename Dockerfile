# Minga server. Data (SQLite, context files, published deliveries, mail
# outbox) lives under /data, which is a mounted volume in production.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --create-home --uid 10001 minga
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY minga ./minga
COPY deploy/run.sh /app/run
RUN chmod 755 /app/run
EXPOSE 8080
# /app/run prepares /data, drops to the minga user and runs the command.
ENTRYPOINT ["/app/run"]
CMD ["python", "-m", "minga", "serve", "--host", "0.0.0.0", "--port", "8080"]
