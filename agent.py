import os
import json
import smtplib
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import anthropic
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
CORS(app)

client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

RESERVATIONS_FILE = "reservations.json"

# ── Pomocné funkcie ──────────────────────────────────────────────────────────

def load_reservations() -> list:
    if os.path.exists(RESERVATIONS_FILE):
        with open(RESERVATIONS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_reservation(reservation: dict) -> None:
    reservations = load_reservations()
    reservations.append(reservation)
    with open(RESERVATIONS_FILE, "w", encoding="utf-8") as f:
        json.dump(reservations, f, ensure_ascii=False, indent=2)


def send_confirmation_email(to_email: str, name: str, service: str, date: str, time: str) -> bool:
    """Odošle potvrdzovací email cez SMTP (nakonfigurovaný v .env)."""
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    from_email = os.getenv("FROM_EMAIL", smtp_user)

    if not smtp_user or not smtp_pass:
        # SMTP nie je nakonfigurované – len simulujeme
        print(f"[SIMULÁCIA EMAILU] Pre: {to_email}, Služba: {service}, {date} {time}")
        return True

    subject = "Potvrdenie rezervácie – ZENVERA Slovakia"
    body = f"""Dobrý deň, {name},

ďakujeme za Vašu rezerváciu. Potvrdzujeme nasledovné:

  Služba:  {service}
  Dátum:   {date}
  Čas:     {time}

V prípade akýchkoľvek otázok nás kontaktujte na info@zenvera.sk alebo telefonicky.

S pozdravom,
Tím ZENVERA Slovakia
"""
    try:
        msg = MIMEMultipart()
        msg["From"] = from_email
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain", "utf-8"))

        with smtplib.SMTP(smtp_host, smtp_port) as server:
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(from_email, to_email, msg.as_string())
        return True
    except Exception as e:
        print(f"[EMAIL CHYBA] {e}")
        return False


# ── Nástroje (tools) pre Atlasa ──────────────────────────────────────────────

TOOLS = [
    {
        "name": "book_appointment",
        "description": (
            "Rezervuje termín pre klienta. Zavolaj tento nástroj len keď máš "
            "od klienta VŠETKY potrebné údaje: meno, email, požadovaná služba, "
            "dátum (YYYY-MM-DD) a čas (HH:MM)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name":    {"type": "string", "description": "Celé meno klienta"},
                "email":   {"type": "string", "description": "Emailová adresa klienta"},
                "service": {"type": "string", "description": "Názov požadovanej služby"},
                "date":    {"type": "string", "description": "Dátum vo formáte YYYY-MM-DD"},
                "time":    {"type": "string", "description": "Čas vo formáte HH:MM"},
            },
            "required": ["name", "email", "service", "date", "time"],
        },
    },
    {
        "name": "list_services",
        "description": "Vráti zoznam všetkých služieb ZENVERA Slovakia s krátkym popisom.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "check_availability",
        "description": "Skontroluje dostupné termíny pre daný dátum.",
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Dátum vo formáte YYYY-MM-DD"},
            },
            "required": ["date"],
        },
    },
]


def handle_tool_call(tool_name: str, tool_input: dict) -> str:
    """Spracuje volanie nástroja a vráti výsledok ako string."""

    if tool_name == "list_services":
        services = {
            "IT & Technológie": [
                "Vývoj webových a mobilných aplikácií",
                "IT infraštruktúra a cloudové riešenia",
                "Kybernetická bezpečnosť a audit",
                "Technická podpora a správa systémov",
            ],
            "Marketing & AI": [
                "Digitálny marketing a SEO",
                "AI automatizácia obchodných procesov",
                "Tvorba obsahu a social media management",
                "Chatboti a konverzačné AI riešenia",
            ],
            "Konzultácie": [
                "Biznis stratégia a transformácia",
                "Digitalizácia a optimalizácia procesov",
                "Školenia a workshopy pre tímy",
                "Agilné riadenie projektov",
            ],
        }
        lines = []
        for category, items in services.items():
            lines.append(f"\n**{category}**")
            for item in items:
                lines.append(f"  • {item}")
        return "\n".join(lines)

    elif tool_name == "check_availability":
        date = tool_input.get("date", "")
        slots = ["09:00", "10:00", "11:00", "13:00", "14:00", "15:00", "16:00"]
        reservations = load_reservations()
        taken = {r["time"] for r in reservations if r.get("date") == date}
        available = [s for s in slots if s not in taken]
        if available:
            return f"Dostupné termíny na {date}: {', '.join(available)}"
        return f"Na {date} nie sú voľné termíny. Skúste iný dátum."

    elif tool_name == "book_appointment":
        name    = tool_input["name"]
        email   = tool_input["email"]
        service = tool_input["service"]
        date    = tool_input["date"]
        time    = tool_input["time"]

        reservation = {
            "id":         len(load_reservations()) + 1,
            "name":       name,
            "email":      email,
            "service":    service,
            "date":       date,
            "time":       time,
            "created_at": datetime.now().isoformat(),
        }
        save_reservation(reservation)
        email_sent = send_confirmation_email(email, name, service, date, time)

        result = (
            f"✅ Rezervácia úspešne vytvorená!\n"
            f"  Meno:    {name}\n"
            f"  Email:   {email}\n"
            f"  Služba:  {service}\n"
            f"  Dátum:   {date}\n"
            f"  Čas:     {time}\n"
        )
        if email_sent:
            result += f"  📧 Potvrdzovací email bol odoslaný na {email}."
        else:
            result += "  ⚠️ Email sa nepodarilo odoslať – skontrolujte SMTP nastavenia."
        return result

    return f"Neznámy nástroj: {tool_name}"


# ── Systémový prompt ─────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Si Atlas, inteligentný asistent firmy ZENVERA Slovakia. \
Komunikuješ výhradne po slovensky (alebo v jazyku, ktorým napíše zákazník). \
Si profesionálny, priateľský a stručný.

**O firme ZENVERA Slovakia:**
ZENVERA Slovakia je inovatívna technologická spoločnosť so sídlom na Slovensku. \
Pomáha firmám rásť prostredníctvom IT riešení, marketingových stratégií s využitím \
umelej inteligencie a odborných konzultačných služieb. Naše motto: \
„Technológia v službách vášho rastu."

Kontakt: info@zenvera.sk | +421 900 000 000 | www.zenvera.sk

**Tvoje schopnosti:**
1. Odpovedáš na otázky o službách, cenách (ceny sú individuálne – ponúkni konzultáciu) \
   a procesoch firmy.
2. Rezervuješ termíny – pred rezerváciou vždy zisti: meno, email, požadovanú \
   službu, dátum a čas. Ak klient nevie ktorý termín, ponúkni kontrolu dostupnosti.
3. Pomáhaš klientom zorientovať sa v ponuke a nasmeruješ ich k správnej službe.

**Pravidlá:**
- Nikdy nevymýšľaj fakty o firme, ktoré nepoznáš – ponúkni kontakt.
- Pri rezervácii potvrď všetky údaje pred zápisom.
- Buď empatický a riešenie orientovaný.
"""


# ── Flask endpointy ──────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(".", "chat.html")


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json()
    messages: list = data.get("messages", [])

    if not messages:
        return jsonify({"error": "Žiadne správy"}), 400

    # Agentic loop – spracuj tool calls pokiaľ treba
    while True:
        response = client.messages.create(
            model=os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6"),
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )

        # Preveď bloky na serializovateľné dicts
        serializable_content = []
        for block in response.content:
            if block.type == "text":
                serializable_content.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                serializable_content.append({
                    "type": "tool_use",
                    "id": block.id,
                    "name": block.name,
                    "input": block.input,
                })

        messages.append({"role": "assistant", "content": serializable_content})

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    result = handle_tool_call(block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })
            messages.append({"role": "user", "content": tool_results})
        else:
            text = ""
            for block in response.content:
                if hasattr(block, "text"):
                    text += block.text
            return jsonify({"reply": text, "messages": messages})


@app.route("/reservations", methods=["GET"])
def get_reservations():
    """Admin endpoint pre prehľad všetkých rezervácií."""
    secret = request.args.get("secret", "")
    if secret != os.getenv("ADMIN_SECRET", "zenvera-admin"):
        return jsonify({"error": "Neautorizovaný prístup"}), 401
    return jsonify(load_reservations())


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    print(f"🚀 Atlas beží na http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=debug)
