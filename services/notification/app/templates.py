"""
Notification Service — Templating Engine

Provides built-in clinical templates and Jinja2 rendering.
"""

from typing import Dict, Any, Tuple
from jinja2 import Template

from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)

DEFAULT_TEMPLATES = {
    "CLINICAL_ALERT": {
        "subject": "CRITICAL ALERT: Clinical Conflict / High-Risk Event for Patient {{ patient_name }}",
        "body": (
            "Dear Dr. {{ physician_name }},\n\n"
            "A critical clinical event has been identified by the Clinical Context Intelligence Platform:\n"
            "- Patient: {{ patient_name }} (ID: {{ patient_id }})\n"
            "- Alert Type: {{ alert_type }}\n"
            "- Details: {{ description }}\n"
            "- Recommended Action: {{ recommended_action }}\n\n"
            "Please review the patient's longitudinal record on the CCIP Physician Portal."
        ),
    },
    "CONSENT_REQUEST": {
        "subject": "ABDM Health Data Access Request from {{ requester_name }}",
        "body": (
            "Hello {{ patient_name }},\n\n"
            "{{ requester_name }} has requested access to your health records for the purpose of {{ purpose }}.\n"
            "- Access Period: {{ date_range }}\n"
            "- Record Types: {{ hi_types }}\n\n"
            "You can review, grant, or deny this consent request on your ABHA mobile app."
        ),
    },
    "MISSING_DATA_REMINDER": {
        "subject": "Clinical Follow-Up: Overdue Health Information for {{ patient_name }}",
        "body": (
            "Dear Care Team,\n\n"
            "The following vital clinical investigations are overdue for Patient {{ patient_name }}:\n"
            "- Missing Investigation: {{ missing_test }}\n"
            "- Reason: {{ reason }}\n\n"
            "Prompt scheduling is advised to maintain comprehensive clinical monitoring."
        ),
    },
    "OVERDUE_CRITICAL_FOLLOWUP": {
        "subject": "URGENT FOLLOW-UP OVERDUE: {{ investigation_name }} for {{ patient_name }}",
        "body": (
            "Dear {{ recipient_name | default('Care Team / Patient') }},\n\n"
            "A {{ risk_tier | upper }} follow-up investigation has exceeded its recommended window:\n"
            "- Investigation: {{ investigation_name }} ({{ code }})\n"
            "- Due Date: {{ due_at }}\n"
            "- Clinical Context: {{ reason }}\n\n"
            "Please complete or verify this investigation promptly."
        ),
    },
    "BREAK_GLASS_ALERT": {
        "subject": "EMERGENCY BREAK-GLASS ACCESS ALERT — CCIP",
        "body": (
            "Dear {{ recipient_name | default('Patient / Emergency Contact') }},\n\n"
            "Emergency Break-Glass access was invoked for your clinical records:\n"
            "- Accessed By User ID: {{ actor_user_id }}\n"
            "- Role: {{ actor_role }}\n"
            "- Justification Recorded: {{ break_glass_reason }}\n"
            "- Timestamp (UTC): {{ accessed_at }}\n\n"
            "This event has been permanently recorded in the immutable CCIP audit log."
        ),
    },
    "GENERAL_NOTICE": {
        "subject": "{{ subject | default('CCIP System Notification') }}",
        "body": "{{ message }}",
    },
}


class TemplateEngine:
    @staticmethod
    def render(
        template_code: str,
        template_data: Dict[str, Any],
        custom_subject: str = None,
        custom_body: str = None,
    ) -> Tuple[str, str]:
        """
        Renders subject and body using Jinja2.
        Falls back to DEFAULT_TEMPLATES if pre-configured.
        """
        raw_subj = custom_subject
        raw_body = custom_body

        if template_code and template_code in DEFAULT_TEMPLATES:
            raw_subj = raw_subj or DEFAULT_TEMPLATES[template_code]["subject"]
            raw_body = raw_body or DEFAULT_TEMPLATES[template_code]["body"]

        if not raw_body:
            raw_body = template_data.get("message", "No message content provided.")
        if not raw_subj:
            raw_subj = "CCIP Notification"

        rendered_subj = Template(raw_subj).render(**template_data)
        rendered_body = Template(raw_body).render(**template_data)

        return rendered_subj, rendered_body

