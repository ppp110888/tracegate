# Base sandbox image: runs pytest / coverage inside a restricted container.
# Extend it per project (pip install your project's dependencies) if tests need them.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1

RUN pip install --no-cache-dir pytest coverage

USER 65534:65534

WORKDIR /workspace

ENTRYPOINT ["python"]
