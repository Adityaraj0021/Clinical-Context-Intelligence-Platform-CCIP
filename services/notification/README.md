# Notification Service

**Port:** 8010  
**Base Path:** `/api/v1/notifications`  
**Databases:** PostgreSQL `notif_schema`, Redis (event pub/sub)

---

## Overview

The Notification Service manages multi-channel communications across CCIP for clinical alerts, ABDM consent requests, missing data reminders, and transactional system notifications.

```
Clinical / FHIR / ABDM Services
               │
               ▼ POST /api/v1/notifications/send
┌─────────────────────────────────────────────────────────┐
│                   Notification Service                  │
│                                                         │
│   ┌───────────────────┬─────────────────────────────┐   │
│   │ Preference Engine │  Jinja2 Templating Engine   │   │
│   │ (Opt-ins/Quiet)   │  (Clinical, Consent, Labs)  │   │
│   └───────────────────┴─────────────────────────────┘   │
│                           │                             │
│       ┌───────────────────┼───────────────────┐         │
│       ▼                   ▼                   ▼         │
│  Email Provider      SMS Provider       Push Provider   │
│ (Console/SMTP/SG)   (Console/Twilio)    (Console/FCM)   │
└─────────────────────────────────────────────────────────┘
```

---

## Channels & Providers

| Channel | Supported Providers | Environment Setting |
|---------|---------------------|---------------------|
| **Email** | `console` (default), `smtp`, `sendgrid` | `EMAIL_PROVIDER=console` |
| **SMS** | `console` (default), `twilio`, `sns` | `SMS_PROVIDER=console` |
| **Push** | `console` (default), `fcm` | `PUSH_PROVIDER=console` |

---

## Pre-Configured Clinical Templates

| Template Code | Purpose | Target Audience |
|---------------|---------|-----------------|
| `CLINICAL_ALERT` | Medication conflicts, critical lab alerts, contradictory data | Physicians & Specialists |
| `CONSENT_REQUEST` | ABDM M3 consent request dispatched to patient | Patients |
| `MISSING_DATA_REMINDER` | Reminders for overdue chronic disease monitoring panels | Care Teams & Patients |
| `OVERDUE_CRITICAL_FOLLOWUP` | Risk-tiered escalation when an open diagnostic loop passes `due_at` | Care Teams & Patients |
| `BREAK_GLASS_ALERT` | Immediate alert when Emergency Break-Glass access is invoked | Patient & Emergency Contacts |
| `GENERAL_NOTICE` | Generic notifications and system status updates | All Users |

---

## API Endpoints

### Dispatch

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/notifications/send` | Send email, SMS, or push notification |
| `GET` | `/api/v1/notifications/history` | Audit log of dispatched notifications |

### Template Management

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/notifications/templates` | Create a custom Jinja2 template |
| `GET` | `/api/v1/notifications/templates` | List existing templates |

### Preferences

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/v1/notifications/preferences/{user_id}` | Retrieve channel opt-ins |
| `PUT` | `/api/v1/notifications/preferences/{user_id}` | Update channel opt-ins |

---

## Example Usage

### 1. Send Clinical Conflict Alert (Email)

```bash
curl -X POST http://localhost:8010/api/v1/notifications/send \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "channel": "email",
    "recipient_address": "dr.sharma@hospital.org",
    "template_code": "CLINICAL_ALERT",
    "priority": "critical",
    "template_data": {
      "physician_name": "Sharma",
      "patient_name": "Rohan Verma",
      "patient_id": "P-101",
      "alert_type": "Contraindicated Medication Combination",
      "description": "Patient prescribed Sildenafil while on active Isosorbide Mononitrate.",
      "recommended_action": "Contact patient immediately to prevent severe hypotension."
    }
  }'
```

**Response:**
```json
{
  "notification_id": "e4f5a6b7-8901-2345-6789-abcdef012345",
  "status": "DELIVERED",
  "channel": "email",
  "recipient": "dr.sharma@hospital.org",
  "sent_at": "2026-11-23T15:18:00Z",
  "message": "Notification processed successfully"
}
```

---

### 2. Send SMS Alert

```bash
curl -X POST http://localhost:8010/api/v1/notifications/send \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "channel": "sms",
    "recipient_address": "+919876543210",
    "message": "CCIP Health Alert: Your doctor has updated your clinical care plan. View updates at https://portal.ccip.health",
    "priority": "high"
  }'
```

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `EMAIL_PROVIDER` | `console` | `console`, `smtp`, or `sendgrid` |
| `SMTP_HOST` | `smtp.example.com` | SMTP Server Host |
| `SMTP_PORT` | `587` | SMTP Port |
| `DEFAULT_FROM_EMAIL` | `no-reply@ccip.health` | Outgoing email address |
| `SMS_PROVIDER` | `console` | `console`, `twilio`, or `sns` |
| `PUSH_PROVIDER` | `console` | `console` or `fcm` |

