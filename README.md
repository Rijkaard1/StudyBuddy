# StudyBuddy

Find the right classmate to study with at Kasem Bundit University, by major, free days, or name.

**Live demo:** https://rijkaard1.github.io/StudyBuddy/

> This is a **front-end prototype** with no backend. All data lives in memory and resets when the page reloads.

## Features

- Sign up with email verification, login, and forgot password
- Profile setup: gender, major, free days, class days, photo
- Search classmates by name or major, and filter by major and free day
- Add friends and chat: text, emoji, stickers, and voice messages
- Basic chat moderation: a banned-word filter with a 30-minute suspension after 3 violations
- Change password from the profile menu
- Responsive layout with an indigo and violet theme

## Try it

Open the live demo, or open `index.html` in a browser. No build step or server is needed.

**Demo accounts** (password `demo123`):

| Student ID | Name |
|---|---|
| 6511000001 | Ploy Sirisak |
| 6511000002 | Nat Anuwat |
| 6511000003 | Mint Chayapa |
| 6511000004 | Book Teerapat |
| 6511000005 | Fah Warisara |
| 6511000006 | Kong Pasin |

**Verification code:** every verification step uses the fixed code `555555`, since no email is actually sent.

## Project structure

```
index.html   Page markup and all screens
style.css    Design system and styles
app.js       App logic: auth, search, chat, moderation
logo/        Logo, white logo, and favicon (SVG)
```

## Limitations

- No real backend, database, or email service
- Passwords are stored in plain text in memory (demo only)
- Image moderation is a placeholder that always passes
- Stickers replace real GIF search; add a Giphy key in `app.js` to enable it
- Voice messages exist only for the current session

## Next steps

- Add a backend (for example FastAPI or Node) with hashed passwords
- Send real verification emails and replace the fixed `555555` code
- Persist users and messages, and add real-time chat over WebSocket
