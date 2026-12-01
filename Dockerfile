FROM python:3.11-alpine
WORKDIR /app
COPY app.py .
CMD ["python3", "app.py"]
