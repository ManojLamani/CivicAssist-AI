import json
import os
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import ComplaintCategory


class PriorityRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    high_categories: list[ComplaintCategory] = Field(default_factory=list, max_length=8)
    review_after_hours: int = Field(default=72, ge=1, le=8760)


def guidance(complaint):
    rules = PriorityRules.model_validate(json.loads(os.getenv("PRIORITY_RULES_JSON") or "{}"))
    age = (datetime.now(UTC) - complaint.created_at).total_seconds() / 3600
    reasons = []
    if complaint.category in rules.high_categories:
        reasons.append("Category is marked for priority review in local configuration.")
    if age >= rules.review_after_hours and complaint.status not in {"resolved", "closed"}:
        reasons.append(
            f"Open longer than the configured {rules.review_after_hours}-hour review threshold."
        )
    return {
        "suggested_priority": "high" if reasons else "normal",
        "reasons": reasons or ["No configured escalation rule matched."],
        "note": (
            "Internal review guidance, not an official SLA or emergency assessment. "
            "Affected population and safety risk require human verification."
        ),
    }
