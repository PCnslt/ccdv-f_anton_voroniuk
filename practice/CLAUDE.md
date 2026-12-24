#ShopAssist

A support assistant for an online store, built on the CLaude API.

## Conventions
- Tool functions return dicts and never raise exception. A failure is a structured error: isError, errorCategory, isRetryable, customerMessage, developerMessage.
- "Not found" is data, not an error: return found: false with a message
- Order IDs look like ORD-1234567 (ORD- and some digits).
- Run scripts with `python <file>.py` from this folder; the venv in PATH.