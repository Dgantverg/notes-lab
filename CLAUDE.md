# Working in this repository

Work is described in `tickets/`. Start with `tickets/README.md`.

- **Writing a ticket:** copy `tickets/TEMPLATE.md` into `tickets/backlog/` or `tickets/todo/` and fill in its Security section with `tickets/SECURITY.md`. Then run `python3 tickets/board.py`, which updates the board in `tickets/README.md`.
- **Resolving a ticket:** stay within its acceptance criteria. Before committing, go through "Before committing a ticket" in `tickets/SECURITY.md` and report the result, including anything left open. In the same change, move the ticket to `tickets/done/` and run `python3 tickets/board.py`.
- Never read, print or commit `.env` files. This repository is public.
- Never weaken a test, check or permission to make a change pass.
