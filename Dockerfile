# Simülatör ve yerel köprü için ortak imaj (yalnızca yerel mod).
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY simulator/ simulator/
COPY functions/ functions/
COPY local/ local/
ENV PYTHONUNBUFFERED=1
CMD ["python", "simulator/simulator.py"]
