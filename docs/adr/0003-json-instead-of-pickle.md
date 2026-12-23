# 0003. Store history as JSON

Status: accepted, 2026-12-23

## Context

DBOS stores step results with pickle by default. Loading a pickle can run code, so anyone who can write to the database could run code in every worker. The stored text is also unreadable for people.

## Decision

Use the JSON serializer that ships with DBOS. Everything that crosses a step is a string, number, list or dictionary.

## Consequences

- A stored exception comes back as a generic error, not as its original class. Code that branches on the class would behave differently after a replay. So a refusal by the CRM or ERP is a normal return value, and the workflow catches `Exception` for everything else.
