FROM python:3.13-slim AS runtime
WORKDIR /monitor
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt && python -m pip check
COPY main.py recorder.py monitoring.py index.html .
USER 10001:10001

FROM runtime AS test
COPY test_monitor.py test_monitoring.py .
RUN python -m unittest -v

FROM runtime AS monitor
EXPOSE 8080
ENTRYPOINT ["python", "main.py", "--container"]
