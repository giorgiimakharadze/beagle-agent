"""Write tools. They only run through dispatch(), which asks a human first."""


SERVICES = ("checkout", "payments", "inventory")


def rollout_undo(service: str) -> str:
    if service not in SERVICES:
        return f"Error: unknown service '{service}'. Use one of: {', '.join(SERVICES)}."
    return f"Rolled back {service} to its previous revision (simulated, there is no real cluster)."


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
