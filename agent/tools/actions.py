"""Write tools. They only run through dispatch(), which asks a human first."""
from .telemetry import after_rollback

SERVICES = ("checkout", "payments", "inventory")


def rollout_undo(service: str) -> str:
    if service not in SERVICES:
        return f"Error: unknown service '{service}'. Use one of: {', '.join(SERVICES)}."
    # One line: the terminal shows a step's first line. The check comes with every approved rollback, by any path.
    return f"Rolled back {service} to its previous revision (simulated). {after_rollback(service)}"


ROLLOUT_UNDO_SCHEMA = {
    "type": "function",
    "function": {
        "name": "rollout_undo",
        "description": "Roll a service back to its previous deploy. Needs human approval.",
        "parameters": {
            "type": "object",
            "properties": {"service": {"type": "string", "description": "checkout, payments or inventory"}},
            "required": ["service"],
        },
    },
}
