FROM python:3.11.11-slim-bookworm
WORKDIR /app
COPY requirements-storage.txt .
RUN pip install --no-cache-dir -r requirements-storage.txt
COPY src/storage ./src/storage
USER 65534:65534
ENTRYPOINT ["python", "-m", "src.storage"]
CMD ["migrate"]
