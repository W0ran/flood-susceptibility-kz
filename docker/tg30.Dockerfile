FROM python:3.11-slim@sha256:e88e9763f943ec1834f992a4b51e0f24500486803e8bc534e5767af9ea65f6ce
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements*.txt ./
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 libgomp1 \
    && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir -r requirements.txt
COPY src/model ./src/model
COPY src/storage ./src/storage
COPY tests/model ./tests/model
COPY tests/storage/conftest.py ./tests/storage/conftest.py
COPY tools/seed_tg30.py ./tools/seed_tg30.py
CMD ["python", "-m", "tools.seed_tg30"]
