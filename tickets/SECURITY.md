# Security checklist

Used twice for every ticket: when it is written, and before it is committed. This repository is public, so assume attackers read the code.

## When writing a ticket

Add a **Security** section with a risk level and, unless the risk is low, what could go wrong. Every risk you name needs an acceptance criterion or a test.

- **High:** login, tokens, note ownership, secrets, stored data, uploads, anything an AI model reads or can call, agent permissions
- **Medium:** new dependencies, new API input, CI, Docker, network calls
- **Low:** display changes, documentation, tests

If a ticket fits several levels, use the highest.

## Before committing a ticket

Check the diff, not only the plan:

1. **Secrets:** no real secret, token or personal data in code, tests, logs or error messages. Example values are rejected at startup.
2. **Access:** every new route or tool requires login and checks who owns the note. A test tries it as another user.
3. **Input:** everything from outside is validated and has a size limit.
4. **Output:** presigned URLs, tokens and internal errors do not reach places that don't need them.
5. **AI:** note text is treated as data. No tool changes or deletes data unless a ticket asked for it.
6. **Dependencies:** each new one is needed and maintained, and `npm audit --omit=dev` shows nothing new.
7. **Permissions:** CI, Docker, AWS and agents get no more access than they need. No guardrail or test was weakened.

For medium and high risk, also run `/security-review` in Claude Code on the branch.

**Result:** fix high findings before committing. A medium or low finding is fixed or gets its own ticket. Write the result in the pull request: what was checked, what was found, what was left open.

Report a leaked secret as leaked: replace it. Removing it from the code is not enough, because the git history keeps it.
