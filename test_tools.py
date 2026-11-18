"""Tool-calling test for a local llama-server (OpenAI-compatible API).

Start the server first (with --jinja), then run:  python test_tools.py
"""
import json
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8080/v1", api_key="none")
MODEL = "any-name"  # llama-server serves whichever model it loaded

tools = [{
    "type": "function",
    "function": {
        "name": "get_error_rate",
        "description": "Get the current error rate (in percent) for a service.",
        "parameters": {
            "type": "object",
            "properties": {"service": {"type": "string"}},
            "required": ["service"],
        },
    },
}]


def get_error_rate(service: str) -> str:
    # Fake tool: pretend checkout is unhealthy
    return json.dumps({"service": service, "error_rate_percent": 18.0})


messages = [{"role": "user", "content": "What is the error rate of the checkout service?"}]

# Step 1: does the model ask to call the tool?
resp = client.chat.completions.create(model=MODEL, messages=messages, tools=tools)
msg = resp.choices[0].message
print("Step 1 - tool_calls:", msg.tool_calls)

if not msg.tool_calls:
    print("\nFAIL: no tool call. Check that the server runs with --jinja,")
    print("or try a different model/quantization.")
    print("Model said:", msg.content)
    raise SystemExit(1)

# Step 2: run the tool and send the result back
messages.append(msg)
for call in msg.tool_calls:
    args = json.loads(call.function.arguments)
    print(f"Calling {call.function.name} with {args}")
    result = get_error_rate(**args)
    messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

final = client.chat.completions.create(model=MODEL, messages=messages, tools=tools)
print("\nStep 2 - final answer:", final.choices[0].message.content)
print("\nPASS: tool calling works.")