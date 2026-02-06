# Gmail Bot: Automatic Meeting Scheduler — Build Plan

## Overview

Build a FastAPI web application that connects to Gmail accounts, detects
meeting-related email threads using an LLM (GPT-5.2 via Agno), proposes
available calendar slots, and creates Google Calendar events with Google
Meet links when confirmed.

---

## 1. Prerequisites & Setup

### 1.1 Google Cloud Project

- Create a project in [Google Cloud Console](https://console.cloud.google.com/).
- Enable **Gmail API** and **Google Calendar API**.
- Create **OAuth 2.0 credentials** (Web application type).
  - Add `http://localhost:8080/auth/google-callback` as an authorized redirect URI.
  - Copy the client ID and client secret to `.env`.
- Configure OAuth consent screen (add scopes below).

### 1.2 Required OAuth Scopes

- `openid` — OpenID Connect
- `https://www.googleapis.com/auth/userinfo.email` — read user email
- `https://www.googleapis.com/auth/userinfo.profile` — read display name
- `https://www.googleapis.com/auth/gmail.readonly` — read emails
- `https://www.googleapis.com/auth/gmail.send` — send reply emails
- `https://www.googleapis.com/auth/gmail.modify` — mark emails as read
- `https://www.googleapis.com/auth/calendar` — full calendar access (availability + events)

### 1.3 Tech Stack

**Python** + **FastAPI** + **PostgreSQL** + **Agno** (GPT-5.2)

| Component | Library |
|---|---|
| Web framework | FastAPI + Uvicorn |
| Database | PostgreSQL + SQLAlchemy |
| LLM agent | Agno + OpenAI GPT-5.2 |
| Scheduler | APScheduler |
| Google APIs | google-api-python-client |
| Template engine | Jinja2 + Tailwind CSS |

---

## 2. Architecture (High Level)

```
Dashboard (http://localhost:8080/dashboard)
    → Connect Google account (OAuth 2.0 web flow)
    → Store credentials in PostgreSQL
    → Start per-user cron job (every 2 minutes)

Cron Job (per connected user):
    → Refresh OAuth token if expired
    → Fetch new/unread email threads from Gmail
    → For each thread:
        → Analyse with LLM (GPT-5.2 via Agno)
        → If scheduling request:
            → Check calendar availability (FreeBusy API)
            → Find 3-5 available weekday slots (9am-5pm, user TZ)
            → Reply with proposed slots
        → If slot confirmation:
            → Verify slot still available
            → If yes: create Calendar event with Google Meet, reply
            → If no: re-propose new slots
        → If not scheduling: ignore
    → Mark thread as read
    → Update last_checked_at
```

---

## 3. Data Model

### connections

| Column | Type | Description |
|---|---|---|
| id | SERIAL PK | |
| email | VARCHAR(320) UNIQUE | Google account email |
| display_name | VARCHAR(255) | User's name |
| access_token | TEXT | OAuth access token |
| refresh_token | TEXT | OAuth refresh token |
| token_expiry | TIMESTAMP | When access token expires |
| scopes | TEXT | Granted scopes |
| timezone | VARCHAR(64) | User's timezone |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |
| last_checked_at | TIMESTAMP | Last cron run |

### processed_threads

| Column | Type | Description |
|---|---|---|
| id | SERIAL PK | |
| connection_id | FK → connections | |
| thread_id | VARCHAR(64) | Gmail thread ID |
| subject | VARCHAR(998) | Thread subject |
| status | VARCHAR(32) | pending / slots_proposed / event_created / ignored |
| requester_email | VARCHAR(320) | Who is requesting the meeting |
| requester_name | VARCHAR(255) | |
| meeting_duration_minutes | INT | Default 30 |
| proposed_slots | JSON | List of proposed slot objects |
| confirmed_slot | TIMESTAMP | |
| calendar_event_id | VARCHAR(255) | |
| last_message_id | VARCHAR(64) | Track newest message processed |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

---

## 4. Project Structure

```
auto-scheduling/
├── main.py                         # Uvicorn entry point
├── src/
│   ├── __init__.py
│   ├── app.py                      # FastAPI app factory + lifespan
│   ├── config.py                   # Settings loaded from .env
│   ├── database.py                 # SQLAlchemy engine, session, Base
│   ├── models.py                   # Connection + ProcessedThread ORM models
│   ├── schemas.py                  # Pydantic schemas (LLM output + API)
│   ├── auth.py                     # Google OAuth web-flow routes
│   ├── dashboard.py                # Dashboard page + REST API
│   ├── gmail.py                    # Gmail API helpers (threads, replies)
│   ├── calendar_service.py         # Calendar availability + event creation
│   ├── agent.py                    # Agno / GPT-5.2 email-thread analyser
│   ├── scheduler.py                # APScheduler cron jobs per connection
│   └── templates/
│       └── dashboard.html          # Dashboard UI (Tailwind CSS)
├── requirements.txt
├── .env.example
├── .gitignore
└── plan.md                         # This file
```

---

## 5. Implementation Phases

### Phase 1: Foundation

- [x] FastAPI app with lifespan, session middleware
- [x] PostgreSQL + SQLAlchemy models
- [x] Config from .env

### Phase 2: OAuth & Dashboard

- [x] Google OAuth web flow (`/auth/google`, `/auth/google-callback`)
- [x] Dashboard page with connection list + connect/disconnect
- [x] Store credentials in DB

### Phase 3: Gmail & Calendar Services

- [x] Thread-based Gmail reading
- [x] Reply-in-thread sending
- [x] Calendar FreeBusy availability checking
- [x] Available slot finder (weekdays, working hours, ASAP)
- [x] Event creation with Google Meet link

### Phase 4: LLM Agent

- [x] Agno agent with GPT-5.2
- [x] Structured output schema (EmailThreadAnalysis)
- [x] Prompt for scheduling detection + slot confirmation

### Phase 5: Scheduler & End-to-End Flow

- [x] APScheduler with per-connection interval jobs
- [x] Full pipeline: fetch → analyse → propose/confirm → reply
- [x] Idempotency via ProcessedThread tracking
- [x] Auto-restart jobs on server boot

---

## 6. Security & Best Practices

- **Secrets:** Never commit `.env`, `credentials.json`, or `token.json`. Use `.gitignore`.
- **Scopes:** Request only the scopes needed.
- **Token refresh:** Automatically refresh expired access tokens before API calls.
- **Rate limits:** Respect Gmail and Calendar API quotas.
- **Idempotency:** Track processed threads in DB; skip already-handled threads.

---

## 7. Testing Strategy

1. **OAuth:** Connect a test account; verify token is stored and refreshed.
2. **Gmail:** Send test emails with "schedule a meeting" → verify detection.
3. **LLM:** Confirm structured output parses correctly for propose/confirm/ignore.
4. **Calendar:** Verify slots are within working hours, on weekdays, and not conflicting.
5. **End-to-end:** Send scheduling email → receive slot proposal → reply confirming → verify event + Meet link created.

---

## 8. Optional Enhancements

- **Webhook (Gmail Push):** Use Pub/Sub for real-time instead of polling.
- **Multiple calendars:** Config-driven calendar ID per connection.
- **Timezone detection:** Auto-detect timezone from Google Calendar settings.
- **Thread reply UI:** Show processed threads on the dashboard.
- **Recurring events:** Detect "weekly 1:1" patterns and create recurring events.
