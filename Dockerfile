FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 kitchen && mkdir -p /app/data && chown kitchen:kitchen /app/data
COPY fandazi ./fandazi
COPY web ./web
COPY start.py ./
USER kitchen
EXPOSE 8765
CMD ["python","start.py"]
