FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Set BOT_TOKEN, GROUP_ID, COMMUNITY_INVITE_LINK and DB_PATH=/data/need4th.db as host env vars.
# Mount a persistent volume at /data so matches survive restarts.
CMD ["python", "bot.py"]
