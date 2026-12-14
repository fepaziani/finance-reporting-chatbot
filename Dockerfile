FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python data/generate_sources.py && python -m etl.pipeline
EXPOSE 8501
# Pass ANTHROPIC_API_KEY with `docker run -e` to use the analyst tab; the dashboard works without it.
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
