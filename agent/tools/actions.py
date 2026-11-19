"""Write tools. They only run through dispatch(), which asks a human first."""


def rollout_undo(service: str) -> str:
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
