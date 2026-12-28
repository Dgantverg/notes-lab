# NL-23: Give the website a header, cards and consistent buttons

**Type:** Feature · **Depends on:** – · **Built by:** Factory

## Description

The website has no header, so you cannot see whether you are logged in. Edit looks the same as Delete, and the login page has almost no styles. This ticket polishes the current look and adds a header. Only `web/` changes.

It also fixes a loss of text: `NoteForm.vue` clears a new note as soon as it is submitted, even if saving fails.

## Acceptance criteria

- Every page has the same header. Left: "Notes lab", linking to the home page. Right, when logged in: "Logged in" and a "Log out" button. Right, when logged out: a "Sign in" link
- Until the browser has checked the login, the right side of the header stays empty, so it never shows a wrong status
- The "Log out" button exists only in the header and works as before
- The page is one centered column, and each note is its own card. At 360 pixels wide nothing is cut off or scrolls sideways
- All buttons use one of the four shared styles below, also on the login page
- Edit opens the form inside the note's card. Only one note is edited at a time, and Cancel restores the card
- Delete first asks "Delete this note?" inside the card. Only a second click on "Delete" deletes it; "Cancel" does nothing
- If any request to the API except login and registration answers 401, the header changes to "Sign in" and the page shows "Your login has expired. Sign in again."
- If saving a note fails for any reason, the typed title, text and chosen image stay in the form. The form is cleared only after a successful save
- Store tests cover the login status after a check, a login, a logout and a 401, and that a failed save is reported to the form as failed

## Decisions

- **Look:** keep the colors and the serif font in `assets/main.css`. No new package, web font or external file
- **Button styles**, defined once in `assets/main.css`:

  | Style | Look | Used for |
  | --- | --- | --- |
  | Primary | solid blue | Save note, Update note, Sign in, Create account |
  | Secondary | outlined | Edit, Cancel, Log out |
  | Danger | red outline | Delete, also in the confirmation |
  | Link | plain text | Switching between sign in and registration |

- **Every button** has a visible hover, keyboard focus and disabled state. Text has a contrast of at least 4.5:1
- **Login status:** lives in the store. It comes from the existing `GET /api/auth/me` and is checked again when the tab becomes visible. No timer: the website cannot read the login cookie, so an expired login shows at the next check or request
- **Expired login:** the page does not redirect by itself, so the user can copy unsaved text first
- **Headings:** each page has one `main` and one `h1`. Today the login page has two of each
- **No profile link yet:** NL-25 replaces "Logged in" with the user's name, linking to the profile

## Security

**Risk:** Medium

- The header could show a login that no longer exists: tests cover the status after a 401 and a logout
- Notes of an earlier user could stay visible after a logout: the existing logout tests must keep passing
- The header is only a display. The API still decides on every request
