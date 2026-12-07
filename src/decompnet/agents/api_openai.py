"""Translate the API helper's conversation to OpenAI Responses and back."""

NATIVE = "_openai_output"


def request(chat: dict) -> dict:
    items = []
    for message in chat["messages"]:
        role = message["role"]
        if NATIVE in message:
            # Stateless reasoning requires replaying the output items with their IDs and encrypted reasoning.
            items.extend(message[NATIVE])
        elif role == "tool":
            items.append({"type": "function_call_output", "call_id": message["tool_call_id"],
                          "output": message["content"]})
        else:
            if message.get("content"):
                items.append({"role": "developer" if role == "system" else role, "content": message["content"]})
            for call in message.get("tool_calls") or []:
                items.append({"type": "function_call", "call_id": call["id"], **call["function"]})

    body = {"model": chat["model"], "input": items, "store": False}
    if chat.get("tools"):
        body["tools"] = [{"type": "function", **tool["function"], "strict": False} for tool in chat["tools"]]
        body["tool_choice"] = chat["tool_choice"]
    if chat.get("reasoning_effort"):
        body["reasoning"] = {"effort": chat["reasoning_effort"]}
    if "max_tokens" in chat:
        body["max_output_tokens"] = chat["max_tokens"]
    return body


def reply(answer: dict) -> dict:
    output = answer["output"]
    text, calls, refusals = [], [], []
    for item in output:
        if item["type"] == "function_call":
            calls.append({"id": item["call_id"], "type": "function",
                          "function": {"name": item["name"], "arguments": item["arguments"]}})
        elif item["type"] == "message":
            for part in item["content"]:
                if part["type"] == "output_text":
                    text.append(part["text"])
                elif part["type"] == "refusal":
                    refusals.append(part["refusal"])
    status = answer.get("status")
    error = None
    if status == "incomplete":
        reason = (answer.get("incomplete_details") or {}).get("reason", "unknown reason")
        error = f"returned an incomplete reply ({reason})"
    elif status == "failed":
        error = (answer.get("error") or {}).get("message") or "failed to generate a reply"
    elif refusals and not calls:
        error = "refused: " + " ".join(refusals)
    msg = {"role": "assistant", "content": "\n".join(text), "tool_calls": calls, NATIVE: output}
    usage = answer.get("usage") or {}
    return {"choices": [{"message": msg, "responses_error": error}], "usage": {
        "prompt_tokens": usage.get("input_tokens", 0),
        "completion_tokens": usage.get("output_tokens", 0),
        "prompt_tokens_details": usage.get("input_tokens_details"),
    }}
