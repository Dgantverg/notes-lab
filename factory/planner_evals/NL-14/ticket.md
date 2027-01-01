# NL-14: Protect login and registration

**Type:** Security · **Depends on:** – · **Built by:** Factory

## Description

Found in the security review of 24 December 2026. This matters before the API is reachable from the internet; it does not matter for local use.

- Login and registration have no attempt limit. Passwords can be guessed, and each attempt costs the server an Argon2 hash.
- Login answers an unknown email in about 0.4 ms and a known one in about 29 ms, so response time reveals who has an account.
- `register` checks for an existing email and then writes. Two requests at the same moment can overwrite each other's account.

## Acceptance criteria

- Repeated attempts per address and per account get HTTP 429 with a waiting time
- An unknown email costs the same password check as a known one
- Creating a user fails if the email already exists, enforced by a DynamoDB condition
- A user can log out, which clears the cookie
- Tests cover the limit, the unknown email and two simultaneous registrations

## Decisions

- **Limits:** per 60 seconds, 20 attempts per address and 5 per account (email). Login and registration share the counters
- **Counting:** every attempt with valid input counts, before the password is hashed, so parallel requests cannot slip through
- **Waiting:** a fixed window. Blocked attempts do not extend it, so the wait is at most 60 seconds
- **After a successful login:** the account counter is cleared, the address counter is not. Otherwise an attacker resets it with their own account
- **Answer:** 429 with a `Retry-After` header and the message "Too many attempts. Try again in N seconds.", the same for known and unknown emails
- **Counters:** in the API's memory, without a new package. Expired entries are removed and the number of entries is capped. IPv6 addresses are grouped by /64, and IPv4 addresses written as IPv6 count as IPv4
- **Proxy:** a new setting `TRUST_PROXY_HOPS`, a whole number from 0 to 5, default 0. Any other value stops the start. With 0, `X-Forwarded-For` is ignored
- **Unknown email:** exactly one Argon2 check, against a dummy hash made at startup with the same settings
- **Existing email:** a DynamoDB condition decides, in a pure function like `noteCondition`. The answer stays 401 "Unable to create account", because `mcp/src/api.ts` relies on it
- **Email length:** at most 254 characters
- **Logout:** `POST /api/auth/logout` requires a login, answers 204 and clears the cookie with the same attributes. The website gets a "Log out" button that also clears the notes and the search. A 401 counts as logged out
- **Messages:** the login page and the MCP server's login and registration show a readable text for 429. The website's logic goes into the store, where it is tested

Tests must also cover: expiry, the cap and address grouping; parallel attempts; a correct password refused while blocked; a forged `X-Forwarded-For` with 0 and 1 hops; logout with and without a login. No test may depend on measured response times. Tests that seed users may change only that code.

`api/.env.example`, the README and the guide are updated by a person or a Claude session after the factory run.

## Security

**Risk:** High

- A limit per account can be used to lock someone out: use a short waiting time, not a permanent lock
- Behind a proxy all users can appear to have one address: document which header is trusted
- The test storage could hide a wrong DynamoDB condition: before committing, try two simultaneous registrations with LocalStack
- Counters are per API instance and start again after a restart: document it
