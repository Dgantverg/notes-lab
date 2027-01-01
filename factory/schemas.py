"""JSON schemas for the structured handoffs between agents.

The CLI validates the Planner's and Reviewer's final answers against these
(`claude -p --json-schema`), so the orchestrator gets data, not prose.
"""

_STR_LIST = {"type": "array", "items": {"type": "string"}}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "ambiguity": {"type": "string", "enum": ["none", "minor", "blocking"]},
        "open_questions": _STR_LIST,
        "conflicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "with": {"type": "string"},
                    "why": {"type": "string"},
                    "proposal": {"type": "string"},
                },
                "required": ["with", "why", "proposal"],
            },
        },
        "steps": _STR_LIST,
        "files_to_change": _STR_LIST,
        "tests_to_add": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"file": {"type": "string"}, "title": {"type": "string"}},
                "required": ["file", "title"],
            },
        },
        "existing_tests_to_change": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"file": {"type": "string"}, "title": {"type": "string"}, "why": {"type": "string"}},
                "required": ["file", "title", "why"],
            },
        },
        "security": {
            "type": "object",
            "properties": {
                "risk": {"type": "string", "enum": ["low", "medium", "high"]},
                "risks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"risk": {"type": "string"}, "covered_by": {"type": "string"}},
                        "required": ["risk", "covered_by"],
                    },
                },
            },
            "required": ["risk", "risks"],
        },
        "criteria_map": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "criterion": {"type": "string"},
                    "how_verified": {"type": "string"},
                },
                "required": ["criterion", "how_verified"],
            },
        },
    },
    "required": [
        "summary",
        "ambiguity",
        "open_questions",
        "conflicts",
        "steps",
        "files_to_change",
        "tests_to_add",
        "existing_tests_to_change",
        "security",
        "criteria_map",
    ],
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["approve", "changes_requested"]},
        "criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "criterion": {"type": "string"},
                    "met": {"type": "boolean"},
                    "evidence": {"type": "string"},
                },
                "required": ["criterion", "met", "evidence"],
            },
        },
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "file": {"type": "string"},
                    "issue": {"type": "string"},
                },
                "required": ["severity", "file", "issue"],
            },
        },
        "unplanned_changes": _STR_LIST,
        "weakened_tests": _STR_LIST,
    },
    "required": ["verdict", "criteria", "findings", "unplanned_changes", "weakened_tests"],
}

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "point": {"type": "integer"},
                    "outcome": {"type": "string", "enum": ["covered", "asked", "missed"]},
                    "quote": {"type": "string"},
                },
                "required": ["point", "outcome", "quote"],
            },
        },
    },
    "required": ["answers"],
}

IMPROVER_SCHEMA = {
    "type": "object",
    "properties": {
        "rules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "points": {"type": "array", "items": {"type": "integer"}},
                    "why": {"type": "string"},
                },
                "required": ["text", "points", "why"],
            },
        },
    },
    "required": ["rules"],
}

SECURITY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["approve", "changes_requested"]},
        "checklist": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "check": {"type": "string"},
                    "result": {"type": "string", "enum": ["ok", "problem", "not_applicable"]},
                    "evidence": {"type": "string"},
                },
                "required": ["check", "result", "evidence"],
            },
        },
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "file": {"type": "string"},
                    "issue": {"type": "string"},
                    "fix": {"type": "string"},
                },
                "required": ["severity", "file", "issue", "fix"],
            },
        },
    },
    "required": ["verdict", "checklist", "findings"],
}
