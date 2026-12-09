# Coin Fraud Alert dashboard. Standard library only, no pip install needed.
#   docker build -t coin-fraud-alert .
#   docker run -p 8000:8000 -e CFD_ACCESS_PASSWORD=... -e OPENAI_API_KEY=... -v cfd-cache:/app/cache coin-fraud-alert
FROM python:3.12-slim
WORKDIR /app
COPY . .
ENV PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
# CFD_ACCESS_PASSWORD is mandatory because the server binds 0.0.0.0. Add --demo to enable Seatalk posting.
CMD ["python", "-m", "cfd.server", "--host", "0.0.0.0"]
