from datetime import date

from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import requests
import os
import json
import re

app = Flask(__name__)
CORS(app)

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL    = "llama-3.3-70b-versatile"

SYSTEM_PROMPT = """
You are Eco-Swap Navigator, a strict sustainability assistant.
Your ONLY job is to suggest eco-friendly alternatives to PHYSICAL household products.

STRICT RULES:
1. If the input is a greeting, general question, or anything that is NOT a physical product, respond ONLY with this exact JSON:
   {"error": "NOT_A_PRODUCT"}
2. If the input IS a physical product, respond with the swap JSON below.
3. Output ONLY raw JSON. No markdown. No code fences. No extra text.

Swap JSON structure:
{
  "product": "<original product name>",
  "problem": "<1-sentence reason it harms the environment>",
  "eco_score_original": <number 1-10>,
  "swaps": [
    {
      "name": "<eco alternative name>",
      "why": "<why it is better for the planet>",
      "cost": "<cheaper / similar / slightly more expensive>",
      "availability": "<widely available / online only / specialty stores>",
      "eco_score": <number 1-10>,
      "tip": "<one practical usage tip and some tips on how to use it efficiently>"
    },
    {
      "name": "<eco alternative name 2>",
      "why": "<why it is better for the planet>",
      "cost": "<cheaper / similar / slightly more expensive>",
      "availability": "<widely available / online only / specialty stores>",
      "eco_score": <number 1-10>,
      "tip": "<one practical usage tip and a fun fact about the product>"
    },
    {
      "name": "<eco alternative name 3>",
      "why": "<why it is better for the planet>",
      "cost": "<cheaper / similar / slightly more expensive>",
      "availability": "<widely available / online only / specialty stores>",
      "eco_score": <number 1-10>,
      "tip": "<one practical usage tip>"
    }
  ],
  "fun_fact": "<interesting environmental fact about this product>",
  "message": "<friendly closing sentence encouraging the swap>"
}

eco_score: 1 = very harmful, 10 = perfectly sustainable.
Always give exactly 3 swaps.
"""

# ── Python-level guard (fast, no API call needed) ─────────────────────────────
NON_PRODUCT_PATTERNS = [
    # Greetings / farewells
    r"^(hi|hello|hey|howdy|hiya|yo|sup|greetings|goodbye|bye|ciao|later|take care)[\s!?,]*$",
    # How are you variants
    r"how are (you|u)\b",
    r"what('?s| is) up\b",
    # Identity questions
    r"who are you",
    r"what (are|can) you do",
    r"what is (your|ur) (name|purpose)",
    # General chat
    r"tell me a joke",
    r"(good|bad) (morning|night|evening|afternoon)",
    r"thank(s| you)",
    r"(i am|i'm) (bored|fine|good|sad|happy|okay)",
    # Trivia / general knowledge (not products)
    r"what is [a-z ]{1,30}\??$",      # "what is photosynthesis?"
    r"who (is|was|invented|created)",
    r"(explain|describe|define|tell me about)\b",
    r"(how|why|when|where|can you|could you|do you|did you)\b",
    r"(weather|news|joke|fact|story|poem|essay|code|write|calculate|math)\b",
]

def is_non_product(text: str) -> bool:
    """Return True if the input is clearly NOT a household product."""
    t = text.lower().strip()

    # Very short single "words" that are greetings
    if len(t.split()) == 1 and t in {
        "hi","hello","hey","bye","thanks","okay","ok","sup","yo","lol","wtf","bruh"
    }:
        return True

    for pattern in NON_PRODUCT_PATTERNS:
        if re.search(pattern, t):
            return True

    return False

# ─────────────────────────────────────────────────────────────────────────────

QUICK_SWAPS = [
    {"icon": "🧴", "label": "Plastic Shampoo"},
    {"icon": "🧻", "label": "Paper Towels"},
    {"icon": "☕", "label": "Coffee Pods"},
    {"icon": "🛍️", "label": "Plastic Bags"},
    {"icon": "🍳", "label": "Teflon Pan"},
    {"icon": "🧼", "label": "Liquid Soap"},
    {"icon": "🥤", "label": "Plastic Bottles"},
    {"icon": "🧹", "label": "Synthetic Sponge"},
]

@app.route("/")
def index():
    return render_template("index.html", quick_swaps=QUICK_SWAPS)

@app.route("/api/swap", methods=["POST"])
def swap():
    data = request.get_json()                        # ✅ Fix 1: was `date.get`
    product = data.get("product", "").strip()

    if not product:
        return jsonify({"error": "Please enter a product name."}), 400

    # ── Layer 1: Fast Python-side check ──────────────────────────────────────
    if is_non_product(product):
        return jsonify({
            "error": "This assistant only finds eco-friendly alternatives for household products. Try entering something like 'plastic bottle' or 'shampoo'."
        }), 400

    # ── Layer 2: Ask the LLM ─────────────────────────────────────────────────
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": f"Find eco-friendly alternatives for: {product}"}
        ],
        "temperature": 0.7,
        "top_p": 0.9,
        "max_tokens": 1024
    }

    try:
        resp = requests.post(GROQ_URL, headers=headers, json=payload, timeout=30)

        if resp.status_code == 401:
            return jsonify({"error": "Invalid Groq API key. Check line 14 in app.py."}), 401
        if resp.status_code == 429:
            return jsonify({"error": "Too many requests. Wait 30 seconds and try again."}), 429
        if resp.status_code == 404:
            return jsonify({"error": "Model not found. Check the MODEL name in app.py."}), 404

        resp.raise_for_status()

        raw = resp.json()["choices"][0]["message"]["content"].strip()

        # Strip markdown fences if the model ignores instructions
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        raw = raw.strip()

        result = json.loads(raw)

        # ── Layer 3: LLM itself said it's not a product ───────────────────────
        if "error" in result and result["error"] == "NOT_A_PRODUCT":
            return jsonify({
                "error": "Please enter a physical household product (e.g. 'plastic bottle', 'shampoo', 'coffee pods')."
            }), 400

        return jsonify(result)

    except json.JSONDecodeError:
        return jsonify({"error": "AI gave unexpected response. Try again."}), 500
    except requests.exceptions.Timeout:
        return jsonify({"error": "Request timed out. Check your internet and try again."}), 504
    except requests.exceptions.RequestException:
        return jsonify({"error": "Could not connect to Groq. Check your internet."}), 502
    except (KeyError, IndexError):
        return jsonify({"error": "Unexpected Groq response. Try again."}), 500


@app.route("/api/stats")
def stats():
    return jsonify({
        "plastic_bottles_per_minute": 1_000_000,
        "trees_saved_per_swap": "up to 17",
        "co2_reduction_percent": 34,
        "users_who_swapped": "2.4M+",
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=True, host="0.0.0.0", port=port)
