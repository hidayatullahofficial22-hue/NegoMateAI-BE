# Client negotiation practice API

Base URL: `http://127.0.0.1:8000`

JSON in, JSON out. No authentication. The only chat endpoint is `POST /chat`.

Any browser origin can call this API. Responses include `Access-Control-Allow-Origin: *`.

`POST /chat` calls a model, so the response can take several seconds. Do not use a short client timeout.

Interactive schema: `http://127.0.0.1:8000/docs`

## Start a conversation

`POST /chat`

```json
{ "message": "I can do the redesign for $6,000." }
```

`message` is required, 1–8000 characters.

```json
{
  "session_id": "3f1c0a2e-6b4d-4e1a-9c77-0b2a9d8e4f11",
  "reply": "That is above what I had in mind..."
}
```

Store `session_id`. Send it on every later turn in that conversation. The server keeps the history for that id.

## Continue a conversation

`POST /chat`

```json
{
  "message": "I can start Monday if we agree on scope.",
  "session_id": "3f1c0a2e-6b4d-4e1a-9c77-0b2a9d8e4f11"
}
```

`session_id` is optional, max 128 characters. Omit it, or send a new one, to start a separate conversation.

The response shape is the same: `session_id` and `reply`.

## Errors

| Status | When | Body |
| --- | --- | --- |
| 422 | Missing `message`, blank `message`, or `message` / `session_id` over the length limit | `{"detail": "..."}` or a validation list |
| 502 | The model call failed | `{"detail": "The model request failed: ..."}` |
| 503 | The API is up but the agent is not ready (database or API key) | `{"detail": "..."}` |

## Other routes

`GET /health` returns `{"status": "ok"}` when the agent can accept chats. It returns 503 with `{"detail": "..."}` when it cannot.

`GET /` returns `{"message": "Client negotiation practice API"}`.
