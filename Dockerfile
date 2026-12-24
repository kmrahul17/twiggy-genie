FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TWIGGY_BIND=0.0.0.0
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY twiggy ./twiggy
COPY scripts ./scripts
COPY web ./web
RUN python -m scripts.seed_data && adduser --system --group --home /app twiggy && mkdir -p /app/var && chown twiggy:twiggy /app/var
USER twiggy
EXPOSE 8000
CMD ["python","-m","scripts.serve"]
