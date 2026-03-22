# ============================================================
#  Smart Irrigation System — Flask Backend (Cloud Version)
#  Deployed on Render.com
# ============================================================

from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import sqlite3
import requests
from datetime import datetime
import os

app = Flask(__name__)
CORS(app)

# ---- Telegram settings ----
TELEGRAM_TOKEN   = "8763977196:AAEQ0AHZuBHV_0B3rtCdKGTF9vjuqkYH3iU"
TELEGRAM_CHAT_ID = "6066785232"

# ---- Rain threshold ----
RAIN_CHANCE_THRESHOLD = 40

# ---- Pump state ----
manual_pump_override = None
last_pump_status     = None

# ---- Database path ----
DB_PATH = os.path.join(os.path.dirname(__file__), "irrigation.db")

# ============================================================
#  DATABASE
# ============================================================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp    TEXT,
            soil_raw     INTEGER,
            soil_percent INTEGER,
            temperature  REAL,
            humidity     REAL,
            pump_status  TEXT,
            rain_chance  REAL
        )
    """)
    conn.commit()
    conn.close()
    print("Database ready.")

def save_reading(soil_raw, soil_percent, temperature, humidity, pump_status, rain_chance):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        INSERT INTO readings
        (timestamp, soil_raw, soil_percent, temperature, humidity, pump_status, rain_chance)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        soil_raw, soil_percent, temperature, humidity, pump_status, rain_chance
    ))
    conn.commit()
    conn.close()

def get_last_100():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        SELECT timestamp, soil_percent, temperature, humidity, pump_status, rain_chance
        FROM readings ORDER BY id DESC LIMIT 100
    """)
    rows = c.fetchall()
    conn.close()
    return rows

# ============================================================
#  TELEGRAM
# ============================================================
def send_telegram(message):
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, data={
            "chat_id": TELEGRAM_CHAT_ID,
            "text":    message,
            "parse_mode": "Markdown"
        }, timeout=5)
        print(f"Telegram sent: {message}")
    except Exception as e:
        print(f"Telegram error: {e}")

# ============================================================
#  WEATHER — Open-Meteo (no API key needed)
# ============================================================
def get_rain_chance():
    try:
        url = (
            "https://api.open-meteo.com/v1/forecast"
            "?latitude=11.7482&longitude=75.4925"
            "&hourly=precipitation_probability&forecast_days=1"
        )
        resp = requests.get(url, timeout=5)
        data = resp.json()
        next_6_hours = data["hourly"]["precipitation_probability"][:6]
        max_rain = max(next_6_hours)
        print(f"Rain chance next 6 hrs: {max_rain}%")
        return max_rain
    except Exception as e:
        print(f"Weather API error: {e}")
        return 0

# ============================================================
#  ROUTES
# ============================================================

@app.route("/data", methods=["POST"])
def receive_data():
    global manual_pump_override, last_pump_status
    try:
        data         = request.get_json()
        soil_raw     = data.get("soil_raw", 0)
        soil_percent = data.get("soil_percent", 0)
        temperature  = data.get("temperature", 0)
        humidity     = data.get("humidity", 0)
        pump_status  = data.get("pump_status", "OFF")

        rain_chance  = get_rain_chance()

        if rain_chance >= RAIN_CHANCE_THRESHOLD and soil_percent > 20:
            pump_status = "OFF"
            print(f"Rain expected ({rain_chance}%) — skipping irrigation")

        if manual_pump_override is not None:
            pump_status = manual_pump_override

        if pump_status == "ON" and last_pump_status != "ON":
            send_telegram(
                f"💧 *Pump turned ON*\n"
                f"Soil moisture: {soil_percent}%\n"
                f"Temp: {temperature}°C | Humidity: {humidity}%\n"
                f"Rain chance: {rain_chance}%"
            )
        elif pump_status == "OFF" and last_pump_status == "ON":
            send_telegram(
                f"✅ *Pump turned OFF*\n"
                f"Soil moisture: {soil_percent}%\n"
                f"Soil is wet enough now."
            )

        if rain_chance >= RAIN_CHANCE_THRESHOLD and last_pump_status != "RAIN_SKIP":
            send_telegram(
                f"🌧️ *Rain expected in Thalassery!*\n"
                f"Rain chance: {rain_chance}%\n"
                f"Irrigation skipped automatically — saving water!"
            )
            last_pump_status = "RAIN_SKIP"

        if temperature > 40:
            send_telegram(
                f"🌡️ *High temperature warning!*\n"
                f"Temperature: {temperature}°C — check your plants!"
            )

        last_pump_status = pump_status
        save_reading(soil_raw, soil_percent, temperature, humidity, pump_status, rain_chance)

        print(f"[{datetime.now().strftime('%H:%M:%S')}] "
              f"Soil: {soil_percent}% | Temp: {temperature}°C | "
              f"Humidity: {humidity}% | Pump: {pump_status} | Rain: {rain_chance}%")

        return jsonify({"pump": pump_status, "rain_chance": rain_chance}), 200

    except Exception as e:
        print(f"Error: {e}")
        return jsonify({"error": str(e)}), 400


@app.route("/readings", methods=["GET"])
def get_readings():
    rows = get_last_100()
    result = []
    for row in reversed(rows):
        result.append({
            "timestamp":    row[0],
            "soil_percent": row[1],
            "temperature":  row[2],
            "humidity":     row[3],
            "pump_status":  row[4],
            "rain_chance":  row[5]
        })
    return jsonify(result), 200


@app.route("/latest", methods=["GET"])
def get_latest():
    rows = get_last_100()
    if rows:
        row = rows[0]
        return jsonify({
            "timestamp":    row[0],
            "soil_percent": row[1],
            "temperature":  row[2],
            "humidity":     row[3],
            "pump_status":  row[4],
            "rain_chance":  row[5]
        }), 200
    return jsonify({"error": "No data yet"}), 404


@app.route("/pump", methods=["POST"])
def control_pump():
    global manual_pump_override
    data   = request.get_json()
    action = data.get("action", "AUTO")

    if action == "ON":
        manual_pump_override = "ON"
        send_telegram("🔧 *Manual override:* Pump forced ON from dashboard")
    elif action == "OFF":
        manual_pump_override = "OFF"
        send_telegram("🔧 *Manual override:* Pump forced OFF from dashboard")
    else:
        manual_pump_override = None
        send_telegram("🤖 *Switched to AUTO mode* from dashboard")

    print(f"Manual override: {action}")
    return jsonify({"status": "ok", "mode": action}), 200


@app.route("/")
def dashboard():
    return render_template("dashboard.html")


# ============================================================
init_db()
if __name__ == "__main__":
    print("===========================================")
    print(" Smart Irrigation Server running!")
    print(" Open dashboard at: http://localhost:5000")
    print("===========================================")
    app.run(host="0.0.0.0", port=5000, debug=True)
