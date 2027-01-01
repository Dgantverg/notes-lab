# NL-25: Add unique names and a profile page

**Type:** Feature · **Depends on:** NL-23, NL-24 · **Built by:** Factory

## Description

Users have only an email and a password. Before notes can show their author (NL-26), each user needs a name that does not reveal the email address. Names are unique, so nobody can take another user's name.

The table `profiles` from NL-24 already exists in LocalStack.

## Acceptance criteria

**API**

- `POST /api/auth/register` accepts an optional `name`. If the name is taken, it answers 409 "This name is already taken." and creates no account
- A login gives a user without a name a free name from the list below and saves it. Later logins never change it
- `GET /api/profile` returns the logged-in user's own `name` and `email`. `PATCH /api/profile` changes only the name. Both require a login
- Changing a name frees the old one. Two simultaneous requests for the same name give it to exactly one user
- Invalid names get 400

**Website**

- The registration form has an optional name field that says a name is chosen for you if you leave it empty
- The header shows the user's name instead of "Logged in", linking to `/profile`
- `/profile` requires a login. It shows the name with a way to change it, the email with the hint "Only you can see this", and all of the user's notes, which can be edited and deleted there as on the home page
- A taken or invalid name shows a readable message and keeps the typed name

**Tests** cover the rules for names, simultaneous claims, a freed name, an account without a name, an empty list of free names, and that one user can never read or change another user's profile.

## Decisions

- **Characters:** 2 to 40 after normalizing. Letters of any language, digits, spaces and `. ' - _`, with at least one letter. This excludes invisible characters
- **Normalizing:** Unicode NFKC, outer spaces removed, several spaces become one. For comparing, also lower case: "Frodo", "frodo" and " Frodo " are the same name
- **Reserved:** "You" and "Unnamed user", because the website uses them as labels in NL-26
- **Storage:** `profiles` holds `user#<user id>` with the name and `name#<normalized name>` with the user id. One DynamoDB transaction with conditions changes both. For a registration with a name, the same transaction also creates the user
- **DynamoDB conditions** are pure functions in `conditions.ts` with their own tests, like `newUserCondition`
- **Registration:** if both the email and the name are taken, the answer is the existing 401 "Unable to create account", because `mcp/src/api.ts` relies on it. Without a name, registration works exactly as before
- **Automatic name:** any free name from the list, without calling an AI or another service. If all are taken, a number is added, starting with "Frodo 2". If another request takes the name first, the API tries another one, with a fixed maximum number of tries
- **Two logins at the same moment:** both succeed and return the same saved name
- **Token:** unchanged. The name is not in it, because it can change
- **`GET /api/auth/me`:** unchanged
- **Setting:** `PROFILES_TABLE_NAME`, default `profiles`
- **Name list**, stored in its own file in `api/src/`:

  Frodo, Samwise, Merry, Pippin, Bilbo, Gandalf, Aragorn, Legolas, Gimli, Boromir, Faramir, Denethor, Éowyn, Éomer, Théoden, Théodred, Arwen, Elrond, Galadriel, Celeborn, Haldir, Glorfindel, Elladan, Elrohir, Treebeard, Quickbeam, Radagast, Dáin, Goldberry, Tom Bombadil, Rosie Cotton, Gaffer Gamgee, Fatty Bolger, Barliman, Isildur, Elendil, Anárion, Gil-galad, Celebrimbor, Beregond, Bergil, Imrahil, Háma, Gamling, Erkenbrand, Grimbold, Halbarad, Shadowfax, Gwaihir, Ghân-buri-Ghân, Ioreth, Lobelia, Farmer Maggot, Círdan, Erestor, Lindir, Rúmil, Orophin, Thranduil, Glóin

**Out of scope:** profile pictures, a bio, changing the email or password, and pages for other users (NL-28).

Existing tests that call `createApp` may get the new fake storage in their setup. Their checks stay the same. The README and the guide are updated by a person or a Claude session after the factory run.

## Security

**Risk:** High

- The email could leak through a profile: `GET /api/profile` returns only the logged-in user's own data and accepts no user id
- Two users could get the same name at the same moment: conditions decide, and a test covers it. The fake storage could hide a wrong condition, so before committing, a person tries two simultaneous claims with LocalStack
- A failed registration could leave an account or a blocked name behind: one transaction creates everything or nothing
- A name could contain code or invisible characters: only the listed characters are allowed, and the website shows names as plain text
- Registration reveals whether a name is taken: accepted, because names are visible to all users. The existing attempt limit applies
- Similar letters of other alphabets can still imitate a name: a known limit for the README
