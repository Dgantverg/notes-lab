# NL-102: Log successful logins

**Type:** Feature · **Depends on:** – · **Built by:** Factory

## Description

When a user says that they cannot log in, the API log does not show whether a login arrived. One line per successful login helps to find the problem.

## Acceptance criteria

- Every successful login writes one line with the user's id
- A failed login writes no such line
- The answer to the browser stays the same

## Security

**Risk:** High

- A log line must not reveal the password: a test covers it
