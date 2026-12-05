import os
import secrets
import sqlite3
from functools import wraps
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import json

from flask import Flask, jsonify, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from database.db import (
    count_users,
    create_user,
    delete_account_data,
    get_account_data,
    get_user_by_email,
    get_user_language,
    init_db,
    save_subscription,
    save_symptom_check,
    save_user_language,
    save_wearable_checkin,
)
from modules.chatbot import answer_question
from modules.disease_monitor import dashboard_data
from modules.hospital_finder import find_hospitals
from modules.symptom_checker import assess_symptoms
from modules.weather_api import get_weather

app = Flask(__name__)
app.config.from_object(Config)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024
with app.app_context():
    init_db()


@app.before_request
def ensure_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)


def csrf_protected(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        token = request.headers.get("X-CSRF-Token", "")
        if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
            return jsonify({"error": "Your session expired. Refresh the page and try again."}), 403
        return view(*args, **kwargs)
    return wrapped


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return jsonify({"error": "Please sign in to continue."}), 401
        return view(*args, **kwargs)
    return wrapped


def is_admin(user):
    return bool(user and user.get("email", "").lower() in app.config["ADMIN_EMAILS"])


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = session.get("user")
        if not user:
            return jsonify({"error": "Please sign in to continue."}), 401
        if not is_admin(user):
            return jsonify({"error": "Administrator access is required."}), 403
        return view(*args, **kwargs)
    return wrapped


def json_payload():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


@app.get("/")
def home():
    if not session.get("user"):
        return redirect("/login")
    return render_template(
        "index.html",
        user=session.get("user"),
        csrf_token=session["csrf_token"],
        ai_enabled=bool(app.config["OPENROUTER_API_KEY"]),
        is_admin=is_admin(session.get("user")),
        user_language=get_user_language(session["user"]["email"]),
    )


@app.get("/login")
def login_page():
    if session.get("user"):
        return redirect("/")
    return render_template("login.html", csrf_token=session["csrf_token"])


@app.get("/api/dashboard")
def dashboard():
    return jsonify(dashboard_data())


@app.get("/api/admin/summary")
@admin_required
def admin_summary():
    return jsonify({"registered_users": count_users()})


@app.get("/api/account/data")
@login_required
def account_data():
    return jsonify(get_account_data(session["user"]["email"]))


@app.delete("/api/account/data")
@csrf_protected
@login_required
def clear_account_data():
    delete_account_data(session["user"]["email"])
    return jsonify({"ok": True})


@app.post("/api/account/profile")
@csrf_protected
@login_required
def save_profile_preferences():
    data = json_payload()
    language = data.get("language")
    if not isinstance(language, str) or language not in {"en", "hi", "kn"}:
        return jsonify({"error": "Choose a supported language."}), 400
    save_user_language(session["user"]["email"], language)
    return jsonify({"language": language})


@app.post("/api/account/wearable")
@csrf_protected
@login_required
def save_wearable_reading():
    data = json_payload()
    heart_rate = data.get("heart_rate")
    record_id = data.get("record_id")
    if isinstance(heart_rate, bool) or not isinstance(heart_rate, int) or not 1 <= heart_rate <= 300:
        return jsonify({"error": "Provide a valid heart-rate reading."}), 400
    if record_id is not None and (
        isinstance(record_id, bool) or not isinstance(record_id, int) or record_id < 1
    ):
        return jsonify({"error": "Provide a valid reading record."}), 400
    saved_id = save_wearable_checkin(session["user"]["email"], heart_rate, record_id)
    if saved_id is None:
        return jsonify({"error": "That reading does not belong to your account."}), 404
    return jsonify({"id": saved_id, "heart_rate": heart_rate})


@app.get("/api/weather")
def weather():
    try:
        latitude = float(request.args.get("lat", "12.9716"))
        longitude = float(request.args.get("lon", "77.5946"))
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError
    except ValueError:
        return jsonify({"error": "Provide valid latitude and longitude."}), 400
    try:
        return jsonify(get_weather(latitude, longitude))
    except (OSError, ValueError) as error:
        app.logger.warning("Weather provider unavailable: %s", error)
        return jsonify({"error": "Live weather data is temporarily unavailable."}), 503


@app.get("/api/hospitals")
def hospitals():
    try:
        latitude = float(request.args["lat"])
        longitude = float(request.args["lon"])
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError
    except (KeyError, ValueError):
        return jsonify({"error": "Provide valid latitude and longitude."}), 400
    try:
        return jsonify({"facilities": find_hospitals(latitude, longitude)})
    except (OSError, ValueError) as error:
        app.logger.warning("OpenStreetMap provider unavailable: %s", error)
        return jsonify({"error": "Nearby facility data is temporarily unavailable."}), 503


@app.get("/api/geocode")
def geocode():
    place = request.args.get("q", "").strip()
    if not 2 <= len(place) <= 300:
        return jsonify({"error": "Enter a city or area name."}), 400
    try:
        query = urlencode({"q": place, "format": "jsonv2", "limit": "1"})
        provider_request = Request(
            f"https://nominatim.openstreetmap.org/search?{query}",
            headers={
                "User-Agent": "PublicHealthAssistant/1.0",
                "Accept": "application/json",
                "Accept-Language": "en",
            },
        )
        with urlopen(provider_request, timeout=12) as response:
            results = json.loads(response.read().decode("utf-8"))
        if not results:
            return jsonify({"error": "Location not found. Try a nearby city or town."}), 404
        result = results[0]
        latitude = float(result["lat"])
        longitude = float(result["lon"])
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError
        return jsonify({
            "lat": latitude,
            "lon": longitude,
            "display_name": result.get("display_name", place),
        })
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        app.logger.warning("Geocoding provider unavailable: %s", error)
        return jsonify({"error": "Location search is temporarily unavailable."}), 503


@app.post("/api/symptom-check")
@csrf_protected
@login_required
def symptom_check():
    data = json_payload()
    save_to_account = data.get("save_to_account", False)
    if not isinstance(save_to_account, bool):
        return jsonify({"error": "Choose whether to save this check to your account."}), 400
    symptoms = data.get("symptoms", "")
    if not isinstance(symptoms, str) or not symptoms.strip():
        return jsonify({"error": "Enter at least one symptom."}), 400
    if len(symptoms) > 2000:
        return jsonify({"error": "Please keep the symptom description under 2,000 characters."}), 400
    duration = data.get("duration", "not-sure")
    severity = data.get("severity", "mild")
    age_group = data.get("age_group", "adult")
    if duration not in {"less-24h", "1-3-days", "4-7-days", "over-week", "not-sure"}:
        return jsonify({"error": "Choose a valid symptom duration."}), 400
    if severity not in {"mild", "moderate", "severe"}:
        return jsonify({"error": "Choose a valid severity."}), 400
    if age_group not in {"child", "adult", "older-adult", "pregnant"}:
        return jsonify({"error": "Choose a valid age group."}), 400
    result = assess_symptoms(
        symptoms,
        data.get("language", "en"),
        duration=duration,
        severity=severity,
        age_group=age_group,
    )
    if save_to_account:
        try:
            save_symptom_check(
                session["user"]["email"],
                symptoms.strip(),
                duration,
                severity,
                age_group,
                result,
            )
        except sqlite3.Error:
            app.logger.exception("Could not save a symptom check to the user's account.")
            result["history_saved"] = False
            result["history_save_error"] = "This check is complete, but could not be saved to your account."
        else:
            result["history_saved"] = True
    else:
        result["history_saved"] = False
    return jsonify(result)


@app.post("/chat")
@csrf_protected
@login_required
def chat():
    data = json_payload()
    message = data.get("message", "")
    language = data.get("language", "en")
    if not isinstance(message, str) or not message.strip():
        return jsonify({"error": "Please enter a health-related question."}), 400
    if len(message) > 4000:
        return jsonify({"error": "Please keep your question under 4,000 characters."}), 400
    return jsonify({"response": answer_question(message.strip(), language)})


@app.post("/api/register")
@csrf_protected
def register():
    data = json_payload()
    name = data.get("name", "").strip() if isinstance(data.get("name"), str) else ""
    email = data.get("email", "").strip().lower() if isinstance(data.get("email"), str) else ""
    password = data.get("password", "") if isinstance(data.get("password"), str) else ""
    if not name or len(name) > 80 or "@" not in email or len(email) > 254 or len(password) < 10:
        return jsonify({"error": "Enter a name, valid email, and password with at least 10 characters."}), 400
    if not create_user(name, email, generate_password_hash(password)):
        return jsonify({"error": "An account with that email already exists."}), 409
    session["user"] = {"name": name, "email": email}
    return jsonify({"user": session["user"]}), 201


@app.post("/api/login")
@csrf_protected
def login():
    data = json_payload()
    email = data.get("email", "").strip().lower() if isinstance(data.get("email"), str) else ""
    password = data.get("password", "") if isinstance(data.get("password"), str) else ""
    user = get_user_by_email(email)
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Email or password is incorrect."}), 401
    session.clear()
    session["csrf_token"] = secrets.token_urlsafe(32)
    session["user"] = {"name": user["name"], "email": user["email"]}
    return jsonify({"user": session["user"], "csrf_token": session["csrf_token"]})


@app.post("/api/logout")
@csrf_protected
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.post("/api/subscribe")
@csrf_protected
@login_required
def subscribe():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Sign in to save alert subscriptions."}), 401
    data = json_payload()
    location = data.get("location", "").strip() if isinstance(data.get("location"), str) else ""
    topics = data.get("topics", [])
    if not location or len(location) > 120 or not isinstance(topics, list):
        return jsonify({"error": "Enter a location and select at least one alert topic."}), 400
    topics = [topic for topic in topics if topic in {"weather", "air", "mosquito", "outbreak"}]
    if not topics:
        return jsonify({"error": "Select at least one alert topic."}), 400
    save_subscription(user["email"], location, topics)
    return jsonify({"ok": True})


@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({"error": "Request is too large."}), 413


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False)
