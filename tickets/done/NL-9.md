# NL-9: Correct outdated README facts

**Type:** Docs · **Depends on:** – · **Built by:** Claude session

## Description

The README describes an earlier version of the project.

## Acceptance criteria

- "No authentication" is removed from the known limits; login exists
- The Scan limitation is checked against `api/src/aws.ts` and corrected
- The number of API tests is correct or no longer stated
- Exercises that are already implemented are marked or removed
- The API is described as NestJS

## Security

**Risk:** Low

- The README must not suggest that the project is ready for the internet while NL-14 is open
