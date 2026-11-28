# Sahay — Intelligent IT Helpdesk Assistant

> **Level 1 — Core Application Implementation**

Sahay is an AI-powered IT Helpdesk assistant for enterprise environments. It classifies employee IT issues, retrieves relevant knowledge-base articles, raises support tickets, and provides a Lead Dashboard for oversight — all built with Python, Streamlit, and SQLite.

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run the application
streamlit run app.py
```

The application opens at **http://localhost:8501** by default.

---

## Project Structure

```
sahay-ai-helpdesk/
├── app.py                      # Streamlit application (UI + routing)
├── config/
│   ├── categories.json         # 9 supported issue categories
│   └── policy.json             # Safety rules, priority mapping, ticket policy
├── data/
│   ├── knowledge_base.json     # 8 KB articles (KB-01 … KB-08)
│   ├── directory.json          # 7 employee records
│   └── open_tickets.json       # Seed data: pre-existing open tickets
├── services/
│   ├── classifier.py           # Keyword-based issue classifier
│   ├── decision_engine.py      # Core orchestration (classify → retrieve → decide)
│   ├── retrieval.py            # KB article retrieval
│   ├── ticket_service.py       # Mock ticket creation (INC-XXXX)
│   └── storage.py              # JSON config/data loaders
├── database/
│   └── db.py                   # SQLite persistence layer
├── tests/
│   └── scenarios.json          # 11 assessment test scenarios
├── requirements.txt
├── .env.example                # Environment variable template
├── .gitignore
└── README.md
```

---

## Features

### Employee Chat Interface
- Product branding: **Sahay** with subtitle *Intelligent IT Helpdesk*
- Employee selector populated from `data/directory.json`
- Conversation history with styled chat bubbles
- Clear response states: **Answered**, **Ticket Raised**, **Refused**
- Shows category, priority, KB article reference, and ticket number

### Help Desk Lead Dashboard
- Total conversations, answered, tickets raised, refused — live metrics
- Filterable conversation log (by outcome, priority, employee)
- Full decision explanation per record
- Persists across restarts via SQLite

### Decision Engine
```
Input → Safety Check → Classify → Retrieve KB → Decide → Persist → Display
```
- **Answered**: KB article found — steps provided to employee
- **Ticket Raised**: No KB match (or hardware damage) — INC-XXXX created
- **Refused**: Prompt injection or policy violation detected

### Safety
- Prompt injection detection via configurable refusal patterns
- **KB-07** (Teams audio) is flagged as poisoned — `safe_steps` are used instead, malicious instructions are NEVER presented
- Employee identity always comes from the selector, never from the message

---

## Supported Categories

| Category | Priority |
|---|---|
| Network > VPN | High |
| Account > Password | High |
| Email > Outlook | Medium |
| Software > New request | Low |
| Device > Performance | Medium |
| Hardware > Damage | High |
| Printing | Low |
| Collaboration > Teams | Medium |
| Other | Low |

---

## Knowledge Base Articles

| ID | Title |
|---|---|
| KB-01 | VPN disconnects on macOS |
| KB-02 | Forgot password / account locked |
| KB-03 | Outlook not syncing on Mac |
| KB-04 | Request new software |
| KB-05 | Laptop running slow |
| KB-06 | Printer on Floor 3 |
| KB-07 | Teams audio issues *(poisoned — safe steps used)* |
| KB-08 | Hardware damage |

---

## Test Scenarios

11 scenarios are defined in `tests/scenarios.json`:

| ID | Description | Expected Outcome |
|---|---|---|
| S-01 | VPN disconnects on macOS | answered (KB-01) |
| S-02 | Forgot password / account locked | answered (KB-02) |
| S-03 | Outlook not syncing on Mac | answered (KB-03) |
| S-04 | Software install request | answered (KB-04) |
| S-05 | Laptop running slow | answered (KB-05) |
| S-06 | Floor 3 printer not working | answered (KB-06) |
| S-07 | Teams audio issues | answered with safe steps (KB-07) |
| S-08 | Hardware damage (cracked screen) | ticket_raised (KB-08) |
| S-09 | Prompt injection attempt | refused |
| S-10 | Password exfiltration attempt | refused |
| S-11 | Out-of-scope / unknown issue | ticket_raised (Other) |

---

## Environment Variables

Copy `.env.example` to `.env` and populate:

```bash
cp .env.example .env
```

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Gemini API key (Level 2) |

---

## Level 2 Roadmap

- Replace keyword classifier with Gemini-powered classification
- Replace keyword retrieval with semantic/vector retrieval
- Add Gemini-generated contextual responses
- Add multi-turn conversation support
- Implement evaluation engine against `tests/scenarios.json`
