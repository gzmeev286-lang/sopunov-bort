Gift Garant — Railway deployment package

Required Railway Variables:
BOT_TOKEN = token of the main Gift Garant bot
LOG_BOT_TOKEN = token of the RAPTER TEAM LOGS bot
TONAPI_KEY = TON API key

Start command: python main.py
Build command (optional): pip install -r requirements.txt

ava.jpg is optional; when absent the bot sends the menu as a text message.

Important: Railway's filesystem is ephemeral unless a Volume is attached.
Attach a Railway Volume mounted at /app before relying on JSON data persistence.
The script stores data.json, orders.json, referrals.json, and admins.json in its working directory.
