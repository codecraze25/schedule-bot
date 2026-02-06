"""
Agno LLM agent for analysing email threads and deciding scheduling actions.
"""

import logging
import time

from agno.agent import Agent
from agno.models.openai import OpenAIResponses

from src.schemas import EmailThreadAnalysis

logger = logging.getLogger(__name__)

# ── Agent factory ────────────────────────────────────────────────────────────

def _build_agent(user_name: str, user_email: str, timezone: str) -> Agent:
    """Return a fresh Agno agent configured for email-thread analysis."""
    system_prompt = f"""\
You are an AI scheduling assistant acting on behalf of **{user_name}** ({user_email}).
Their timezone is **{timezone}**.

You will be given the full text of an email thread.  Analyse the **latest
state** of the conversation and decide which action to take.

### Possible actions

| action               | when to use |
|----------------------|-------------|
| `propose_slots`      | Someone is asking to schedule a meeting / call with {user_name} and no available slots have been proposed yet, OR the previously proposed slots were all rejected and new ones are needed. |
| `confirm_and_create` | The requester has replied confirming a specific timeslot (e.g. "Let's go with slot 2", "Tuesday 10am works", etc.). Return the confirmed datetime in ISO-8601 format in the `confirmed_datetime_iso` field. |
| `no_action`          | The thread is not about scheduling, OR the scheduling is already fully handled (event created), OR {user_name} is the one requesting—not the one being asked. |

### Rules
- Only consider the **latest** state.  If slots were proposed and the
  requester confirmed, the action is `confirm_and_create`.
- If the requester's reply is ambiguous about which slot they picked,
  choose `propose_slots` so we can re-ask.
- Populate `requester_name` and `requester_email` with the person who is
  **asking** {user_name} for a meeting (never {user_name} themselves).
- `meeting_duration_minutes` should default to 30 unless the thread
  explicitly mentions a different duration.
- For `confirm_and_create`, `confirmed_datetime_iso` **must** be a valid
  ISO-8601 datetime string.
"""
    return Agent(
        model=OpenAIResponses(id="gpt-5.2"),
        instructions=system_prompt,
        output_schema=EmailThreadAnalysis,
    )


# ── Public API ───────────────────────────────────────────────────────────────

def analyse_thread(
    thread_text: str,
    user_name: str,
    user_email: str,
    timezone: str,
) -> EmailThreadAnalysis:
    """
    Send *thread_text* to the LLM and return a structured
    ``EmailThreadAnalysis``.
    """
    agent = _build_agent(user_name, user_email, timezone)

    prompt = (
        f"Analyse the following email thread and determine the scheduling action.\n\n"
        f"--- EMAIL THREAD START ---\n{thread_text}\n--- EMAIL THREAD END ---"
    )

    logger.info(
        "[LLM] Sending thread to LLM for analysis — user=%s, tz=%s, "
        "thread_length=%d chars",
        user_email, timezone, len(thread_text),
    )
    t0 = time.perf_counter()
    response = agent.run(prompt)
    elapsed = time.perf_counter() - t0
    analysis: EmailThreadAnalysis = response.content

    logger.info(
        "[LLM] Analysis complete (%.1fs) — action=%s, requester=%s, summary=%s",
        elapsed,
        analysis.action,
        analysis.requester_email or "(unknown)",
        analysis.summary,
    )
    return analysis
