# 0007. Undo records by idempotency key

Status: accepted, 2026-12-23

## Context

When the ERP does not answer, the agent cannot know whether the record exists. An undo that needs the record's id cannot work without an answer.

## Decision

Every create carries the key `<run id>:<service>`, and undo names the key. The service remembers keys that were voided before their create arrived and refuses the late create.

## Consequences

- The workflow can undo the step that failed as well as the ones before it.
- An undo may run twice without harm.
- A real CRM or ERP may not offer this. Then the undo step has to search for the record first.
