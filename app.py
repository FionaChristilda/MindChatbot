import os
import re
import json
from datetime import datetime

from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from dotenv import load_dotenv
from sqlalchemy import create_engine, Column, Integer, String, DateTime, Text
from sqlalchemy.orm import sessionmaker, declarative_base

import google.generativeai as genai

# ---------- Setup ----------
load_dotenv()
APP_NAME = os.getenv("APP_NAME", "MindMate")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not GEMINI_API_KEY:
    raise RuntimeError("Missing GEMINI_API_KEY in .env")

genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel("gemini-2.5-flash")

app = Flask(__name__, static_folder="static", static_url_path="/static")
CORS(app)

# ---------- DB (SQLite) ----------
engine = create_engine("sqlite:///mood_logs.db", echo=False)
Base = declarative_base()

class MoodLog(Base):
    __tablename__ = "mood_logs"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=datetime.utcnow)
    user_text = Column(Text, nullable=False)
    detected_mood = Column(String(32), nullable=False)
    bot_reply = Column(Text, nullable=False)

Base.metadata.create_all(engine)
SessionLocal = sessionmaker(bind=engine)

# ---------- Safety/Crisis heuristic ----------
CRISIS_PATTERNS = re.compile(
    r"(suicide|kill myself|end my life|self\-harm|cutting|overdose|"
    r"i don'?t want to live|i want to die|hurt myself|no reason to live)",
    re.IGNORECASE
)

CRISIS_MESSAGE = (
    "I’m really sorry you’re feeling this way. Your safety matters.\n\n"
    "• If you might be in immediate danger, please contact your local emergency number now.\n"
    "• You can also reach out to someone you trust or a professional counselor/therapist.\n\n"
    "I’m here to listen. Would you like a short grounding exercise while you reach out for help?"
)

# ---------- Prompt for the LLM ----------
SYSTEM_PROMPT = f"""
You are {APP_NAME}, a kind, empathetic mental wellness companion.
Goals:
1) Detect the user's mood from this set: ["happy","sad","anxious","angry","stressed","lonely","neutral"].
2) Respond with warmth and empathy in 3-6 sentences max.
3) Offer exactly one small, actionable coping tip (e.g., a short breathing exercise, journaling prompt, brief stretch).
4) Avoid medical diagnosis or prescribing medication.
5) If the user asks for professional help, encourage them to contact a local professional.
6) Keep a supportive, non-judgmental tone.

Return ONLY valid JSON with keys:
- mood: one of the allowed labels
- reply: the empathetic message (plain text)
- tip: a single concise, actionable suggestion (plain text)
"""

def is_crisis(text: str) -> bool:
    return bool(CRISIS_PATTERNS.search(text or ""))

# ---------- Routes ----------
@app.route("/")
def root():
    return send_from_directory("static", "index.html")

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "app": APP_NAME})

@app.route("/logs", methods=["GET"])
def get_logs():
    session = SessionLocal()
    try:
        rows = session.query(MoodLog).order_by(MoodLog.timestamp.desc()).limit(30).all()
        return jsonify([
            {
                "timestamp": r.timestamp.isoformat(),
                "user_text": r.user_text,
                "detected_mood": r.detected_mood,
                "bot_reply": r.bot_reply
            } for r in rows
        ])
    finally:
        session.close()

@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(force=True)
    user_text = (data.get("message") or "").strip()

    if not user_text:
        return jsonify({"error": "Empty message"}), 400

    # Crisis detection
    if is_crisis(user_text):
        session = SessionLocal()
        try:
            entry = MoodLog(
                user_text=user_text,
                detected_mood="crisis",
                bot_reply=CRISIS_MESSAGE
            )
            session.add(entry)
            session.commit()
        finally:
            session.close()

        return jsonify({
            "mood": "crisis",
            "response": CRISIS_MESSAGE,
            "tip": "Please reach out for immediate help or contact a trusted friend."
        })

    # ---------- Gemini API call ----------
    user_prompt = f"""
{SYSTEM_PROMPT}

User message:
\"\"\"{user_text}\"\"\"

Please reply in strict JSON format only.
"""

    try:
        response = model.generate_content(user_prompt)
        raw_text = response.text.strip()

        # Gemini may return extra text, so extract JSON safely
        json_match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if not json_match:
            raise ValueError("No JSON found in Gemini response.")
        payload = json.loads(json_match.group())

        mood = (payload.get("mood") or "neutral").lower().strip()
        reply = payload.get("reply") or ""
        tip = payload.get("tip") or ""

        allowed = {"happy", "sad", "anxious", "angry", "stressed", "lonely", "neutral"}
        if mood not in allowed:
            mood = "neutral"

        # Log to DB
        session = SessionLocal()
        try:
            entry = MoodLog(
                user_text=user_text,
                detected_mood=mood,
                bot_reply=reply
            )
            session.add(entry)
            session.commit()
        finally:
            session.close()

        return jsonify({
            "mood": mood,
            "response": reply,
            "tip": tip
        })

    except Exception as e:
        print("Gemini error:", e)
        safe_reply = (
            "Something went wrong, but I'm still here with you. "
            "Let's take a slow deep breath together 🌿"
        )
        return jsonify({
            "mood": "neutral",
            "response": safe_reply,
            "tip": "Breathe in for 4 seconds, hold for 4, exhale for 6 — repeat 3 times."
        }), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)
