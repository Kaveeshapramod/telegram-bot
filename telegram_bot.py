import os
import threading
import requests
from flask import Flask, request

app = Flask(__name__)

# ---- Render > Environment එකේ මේවා දාන්න ----
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "TELEGRAM_TOKEN_HERE")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")  # අකුරු/ඉලක්කම් විතරක්, ඕනෑම එකක්
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "GEMINI_KEY_HERE")
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "YOUTUBE_KEY_HERE")
GEMINI_MODEL = "gemini-2.0-flash"  # model නම වෙනස් වෙලා නම් මෙතන update කරන්න

API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

SYSTEM_PROMPT = (
    "You are a friendly, helpful assistant for a Sri Lankan student. "
    "Reply in the same language the user writes in (Sinhala, English or Singlish). "
    "For Advanced Level / Ordinary Level questions, explain step by step and clearly. "
    "Keep answers reasonably short."
)

HELP_TEXT = (
    "මම multi-purpose bot කෙනෙක් 🤖\n\n"
    "/help - මේ උදව් මැසේජ් එක\n"
    "/translate <භාෂාව> <text> - උදා: /translate english ඔබට කොහොමද\n"
    "/remind <විනාඩි> <text> - උදා: /remind 10 තේ බොන්න\n"
    "/calc <ගණනය> - උදා: /calc 5*(3+2)\n"
    "/paper <විෂය/අවුරුද්ද> - past paper PDF හොයලා දෙනවා. උදා: /paper 2022 OL maths\n"
    "/song <නම> - සින්දුව YouTube එකෙන් හොයලා link දෙනවා\n"
    "/clear - AI chat history මකන්න\n\n"
    "වෙන ඕනෑම මැසේජ් එකකට AI එකෙන් උත්තර දෙනවා (කලින් මැසේජ් මතකත් තියාගන්නවා)."
)

# chat_id -> කලින් මැසේජ් (AI chat memory). Server restart වුණාම මැකෙනවා.
history = {}
MAX_TURNS = 8


def tg_send(chat_id, text):
    text = text or "(හිස් උත්තරයක්)"
    for i in range(0, len(text), 4000):
        r = requests.post(
            f"{API}/sendMessage",
            json={"chat_id": chat_id, "text": text[i : i + 4000]},
            timeout=30,
        )
        if r.status_code != 200:
            print("Send error:", r.status_code, r.text)


def tg_send_document(chat_id, url):
    r = requests.post(
        f"{API}/sendDocument",
        json={"chat_id": chat_id, "document": url},
        timeout=60,
    )
    if r.status_code != 200:
        print("Document error:", r.status_code, r.text)


def gemini(contents, system=None):
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    )
    body = {"contents": contents}
    if system:
        body["system_instruction"] = {"parts": [{"text": system}]}
    try:
        r = requests.post(url, json=body, timeout=60)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print("Gemini error:", e)
        return "සමාවෙන්න, AI එකෙන් උත්තරයක් ගන්න බැරි වුණා. පසුව උත්සාහ කරන්න."


def ai_chat(chat_id, text):
    turns = history.setdefault(chat_id, [])
    turns.append({"role": "user", "parts": [{"text": text}]})
    answer = gemini(turns[-MAX_TURNS * 2 :], SYSTEM_PROMPT)
    turns.append({"role": "model", "parts": [{"text": answer}]})
    del turns[: -MAX_TURNS * 2]
    return answer


def find_pdfs(query):
    """Web එකෙන් PDF links හොයනවා (pip install ddgs)."""
    try:
        from ddgs import DDGS

        results = DDGS().text(f"{query} filetype:pdf", max_results=10)
        return [
            r["href"] for r in results if r.get("href", "").lower().endswith(".pdf")
        ]
    except Exception as e:
        print("PDF search error:", e)
        return []


def find_songs(query):
    try:
        r = requests.get(
            "https://www.googleapis.com/youtube/v3/search",
            params={
                "part": "snippet",
                "q": query,
                "type": "video",
                "maxResults": 3,
                "key": YOUTUBE_API_KEY,
            },
            timeout=30,
        )
        r.raise_for_status()
        return [
            (i["snippet"]["title"], f"https://www.youtube.com/watch?v={i['id']['videoId']}")
            for i in r.json().get("items", [])
        ]
    except Exception as e:
        print("YouTube error:", e)
        return []


def handle(chat_id, text):
    text = text.strip()
    parts = text.split(maxsplit=1)
    cmd = parts[0].split("@")[0].lower() if parts else ""
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/start", "/help"):
        return tg_send(chat_id, HELP_TEXT)

    if cmd == "/clear":
        history.pop(chat_id, None)
        return tg_send(chat_id, "AI chat history මැකුවා ✅")

    if cmd == "/translate":
        p = arg.split(maxsplit=1)
        if len(p) < 2:
            return tg_send(chat_id, "භාවිතය: /translate english ඔබට කොහොමද")
        prompt = f"Translate the following text to {p[0]}. Reply with only the translation:\n{p[1]}"
        return tg_send(chat_id, gemini([{"role": "user", "parts": [{"text": prompt}]}]))

    if cmd == "/remind":
        p = arg.split(maxsplit=1)
        try:
            minutes = float(p[0])
            note = p[1]
        except (IndexError, ValueError):
            return tg_send(chat_id, "භාවිතය: /remind 10 තේ බොන්න")
        threading.Timer(
            minutes * 60, tg_send, args=(chat_id, f"⏰ Reminder: {note}")
        ).start()
        return tg_send(chat_id, f"හරි, විනාඩි {minutes:g}කින් මතක් කරන්නම්.")

    if cmd == "/calc":
        if (
            not arg
            or "**" in arg
            or any(c not in "0123456789+-*/(). %" for c in arg)
        ):
            return tg_send(chat_id, "භාවිතය: /calc 5*(3+2)")
        try:
            return tg_send(chat_id, f"උත්තරය: {eval(arg, {'__builtins__': {}}, {})}")
        except Exception:
            return tg_send(chat_id, "ගණනය වැරදියි.")

    if cmd == "/paper":
        if not arg:
            return tg_send(chat_id, "භාවිතය: /paper 2022 OL maths")
        tg_send(chat_id, "හොයනවා... ටිකක් ඉන්න 🔎")
        links = find_pdfs(f"past paper {arg}")
        if not links:
            return tg_send(chat_id, "PDF එකක් හොයාගන්න බැරි වුණා. වෙන විදිහට ලියලා බලන්න.")
        tg_send(chat_id, "හම්බවුණු PDF links:\n" + "\n".join(links[:5]))
        tg_send_document(chat_id, links[0])
        return

    if cmd == "/song":
        if not arg:
            return tg_send(chat_id, "භාවිතය: /song සින්දුවේ නම")
        songs = find_songs(arg)
        if not songs:
            return tg_send(chat_id, "සින්දුව හොයාගන්න බැරි වුණා.")
        return tg_send(chat_id, "\n\n".join(f"🎵 {t}\n{l}" for t, l in songs))

    # වෙන ඕනෑම මැසේජ් එකක් -> AI chat
    tg_send(chat_id, ai_chat(chat_id, text))


@app.route("/", methods=["GET"])
def home():
    return "Bot is running", 200


@app.route("/webhook", methods=["POST"])
def webhook():
    if WEBHOOK_SECRET and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
        return "Forbidden", 403
    update = request.get_json(silent=True) or {}
    msg = update.get("message") or {}
    text = msg.get("text")
    chat = msg.get("chat") or {}
    if text and "id" in chat:
        threading.Thread(target=handle, args=(chat["id"], text)).start()
    return "OK", 200


if __name__ == "__main__":
    app.run(port=int(os.getenv("PORT", 5000)))
