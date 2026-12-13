FROM python:3.12-alpine3.20

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY unified_proxy.py /app/unified_proxy.py
COPY firebase_store.py /app/firebase_store.py
COPY patient_ai.py /app/patient_ai.py
COPY firebase_doctor.py /app/firebase_doctor.py
COPY mcp_server.py /app/mcp_server.py
COPY backfill_firestore.py /app/backfill_firestore.py

EXPOSE 8080

CMD ["uvicorn", "unified_proxy:app", "--host", "0.0.0.0", "--port", "8080"]
