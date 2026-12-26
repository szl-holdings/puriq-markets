FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.lock requirements.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock \
    && python -m pip check \
    && python -c "from importlib.metadata import version; from pathlib import Path; import sys; deps = [s.split('==') for s in Path('requirements.txt').read_text().splitlines() if s and not s.startswith('#')]; sys.exit(int(any(version(k) != v for k,v in deps)))"
COPY app.py cases.json policy_bundle.json ./
COPY static ./static/
RUN chmod 0444 app.py cases.json policy_bundle.json && chmod -R a+rX static
USER 1000:1000
EXPOSE 7860
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7860"]
