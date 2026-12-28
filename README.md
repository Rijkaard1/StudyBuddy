# StudyBuddy

Find the right classmate to study with at Kasem Bundit University, by subject, major, free days, or name.

**Live site:** https://rijkaard1.github.io/StudyBuddy/
**Admin page:** https://rijkaard1.github.io/StudyBuddy/admin.html (admins only)

The frontend is a static site on GitHub Pages. User accounts are stored by a FastAPI backend on Render, which uses a PostgreSQL database.

> The free Render tier sleeps after about 15 minutes of no use, so the first request after a quiet period can take over a minute. Opening the login page starts the service in the background. If reconnecting fails, students can retry without losing their saved login.

## Features

**Students**
- Select **Install app** on the login screen or in Profile. On iPhone or iPad, use Safari’s Share menu to add StudyBuddy to the Home Screen, then open the installed app.
- In Profile, select **Enable notifications** to opt in on this device. The browser asks permission only when you choose this. Alerts cover new direct messages, friend requests, study invitations and room messages. The alert omits student names and message content.
- Turn notifications off in Profile or sign out to disconnect this device. After the first online visit, the public interface can open offline. Signing in and accessing classmates, messages and rooms require connectivity.
- Light and dark themes follow the device setting until you choose one. The theme button saves that choice in this browser and applies it to the privacy notice too.
- On phones and smaller tablets, use Find, Study, Chats and Profile in the bottom bar. Inside a conversation, use the back arrow to return to the chat list.
- Sign up with email verification, login, forgot password, and change password
- Login attempts are limited: 5 wrong passwords lock that person out for 5 minutes (longer if repeated); the login screen shows the attempts left and a countdown
- Verification codes are emailed (Brevo): random 6 digits, valid for 10 minutes, 5 guesses, one resend every 30 seconds
- Profile setup: gender, major, optional subjects, free days, class days, photo
- **Block** a student (you are hidden from each other; chat history is kept; unblock from your profile) and **report** them (reason, note and the last 10 messages go to the administrator)
- Delete your account yourself from the profile popup (password required). Everything personal is erased; messages you sent stay for the people you sent them to, shown as "Deleted student"
- Privacy notice (`privacy.html`) that students must accept at sign-up; the acceptance and its version are recorded
- Edit your profile any time from the profile popup: name, gender, major, optional subjects, free days, class days, and photo (with live preview and a Remove photo button)
- Search classmates by name, subject or major. Combine subject, major and free-day filters.
- Open Study to schedule a session or create an ongoing group room. Invite 1–11 accepted friends. The time picker uses your device time zone and the server stores UTC. The app warns about overlapping sessions.
- Invited students can accept or decline. Members see the latest 100 text messages, refreshed every four seconds while the room is visible. Members can leave. Hosts can close a room and delete its history. A scheduled room remains accessible after the session ends.
- Add up to eight subjects (60 characters each) in Edit profile. Subject matching ignores case and extra spaces. Use the same course name or code as your classmates.
- The match percentage shows how much of your profile a classmate matches. Shared subjects account for 45 points, shared free days for 40, and the same major for 15. Subjects and days earn proportional credit. A category you skip is excluded from the denominator. A major alone does not generate a percentage.
- Existing accounts start with no subjects. Startup creates the separate `study_subjects` table. Older clients can edit profiles without clearing subjects.
- Send and accept friend requests before chatting. Chat supports text, emoji, stickers, and voice messages (up to about 30 seconds)
- Friends and messages are saved in the database, so chats are still there after a reload or on another device
- Chat refreshes every 3 seconds. The search screen checks for updates every 8 seconds while visible.
- The Messages badge totals incoming friend requests and unread messages. Individual chats show unread counts that sync across devices. Opening a visible chat marks incoming messages through the latest loaded message as read.
- On backend startup, `create_all` adds the `unread_messages` table. Only messages sent after the update count as unread.
- Server-side chat moderation: a banned-word filter, with a 30-minute chat suspension after 3 violations

**Admin**
- See every user with their status, email, join date, and last active time
- See who is online now (active in the last 5 minutes)
- Suspend a user for 1, 7, or 30 days, or until lifted
- See who is locked out after too many wrong passwords, and unlock them early
- Terminate a user, and reactivate suspended or terminated users
- Search users and filter by status
- Delete an account (type the Student ID to confirm); chats stay for friends as "Deleted student"
- **Reports** tab: open / handled reports with the attached messages, how many students reported the same person, and buttons to Dismiss, Mark resolved, Suspend or Terminate
- **Activity log** tab: admin actions (suspend, reactivate, terminate, unlock, delete), admin sign-ins (including failed ones), lockouts and self-deletions. Filterable, newest first, kept for 1 year. A deleted student's name and ID are scrubbed from it too
- Suspended and terminated users cannot log in, and are blocked on their next action if already logged in

## Project structure

```
index.html, style.css, app.js, study.js     Student app
admin.html, admin.css, admin.js   Admin dashboard
privacy.html                      Privacy notice
config.js                         Backend URL (local or Render)
logo/                             Logo and favicon (SVG)
backend/                          FastAPI backend
  app/main.py                     App setup, demo data, admin account creation
  app/push.py                    Web Push subscriptions and delivery
  app/rooms.py                   Private study sessions, invitations and group messages
  app/routes.py                   Signup, login, password, profile, user list
  app/chat.py, moderation.py      Friends, messages, polling, chat moderation
  app/codes.py, emailer.py        Verification codes and sending them by email
  app/throttle.py, netutil.py     Login attempt limits and finding the visitor's real IP
  app/account.py                  Deleting an account (erase + anonymise)
  app/activity.py                 Activity log (admin actions and security events)
  app/safety.py                   Blocking and reporting students
  app/admin.py                    Admin endpoints
  app/deps.py                     Login checks, suspension rules, admin guard
  app/models.py, schemas.py       Database table and request validation
  app/database.py, security.py    Database connection, password hashing, tokens
  test_api.py, test_admin.py, test_chat.py, test_email.py, test_throttle.py, test_throttle_unit.py, test_profile.py, test_delete.py, test_activity.py, test_safety.py, test_rooms.py   Smoke tests
render.yaml                       Render deployment settings
```

## Run it locally

Requires Python 3.12 or newer.

```powershell
cd backend
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Then serve the site from the project root, in a second terminal, and open http://localhost:5500:

```powershell
python -m http.server 5500
```

`config.js` points to `http://127.0.0.1:8000` when the site is opened from `localhost`.

Locally the database is a SQLite file (`backend/studybuddy.db`). The first start adds six demo students (IDs `6511000001` to `6511000006`, password `demo123`).

To create an admin locally, set the two variables before starting the server:

```powershell
$env:ADMIN_ID = "your-admin-id"
$env:ADMIN_PASSWORD = "a-strong-password"
```

**Verification code:** with no email settings and a local SQLite database, the backend skips email and accepts the fixed code `555555` (the site shows a hint). This fallback is disabled automatically when a PostgreSQL database is used, so a misconfigured production server can never accept it.

## Tests

With a server running on a throwaway database:

```powershell
cd backend
venv\Scripts\python test_api.py        # accounts, login, profile, passwords
venv\Scripts\python test_admin.py http://127.0.0.1:8001   # admin features, needs ADMIN_ID=admintest and ADMIN_PASSWORD=testpass123
venv\Scripts\python test_chat.py http://127.0.0.1:8002    # friends and chat, same admin variables
venv\Scripts\python test_email.py   # email codes against a fake Brevo server (see the header of the file for the server settings)
venv\Scripts\python test_throttle.py http://127.0.0.1:8004   # login limits, same admin variables
venv\Scripts\python test_throttle_unit.py   # limit rules that need many IP addresses
venv\Scripts\python test_profile.py http://127.0.0.1:8005   # profile editing, needs a throwaway database
venv\Scripts\python test_delete.py http://127.0.0.1:8006 test_delete.db   # account deletion and privacy consent (throwaway database + test admin)
venv\Scripts\python test_activity.py http://127.0.0.1:8007 test_activity.db   # admin delete + activity log (throwaway database + test admin)
venv\Scripts\python test_safety.py http://127.0.0.1:8008 test_safety.db   # block + report (throwaway database + test admin)
```

## Deployment

**Backend (Render + a free hosted PostgreSQL such as Neon)**

1. Create a PostgreSQL database and copy its connection string.
2. In Render, create a **Blueprint** from this repo. It reads `render.yaml`.
3. Set these environment variables on the service:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `VAPID_SUBJECT` | Optional push contact. Defaults to `https://rijkaard1.github.io`. Use an HTTPS origin without a path or a `mailto:` address. |
| `SECRET_KEY` | Signs login tokens (Render generates it) |
| `CORS_ORIGINS` | Allowed website origin, `https://rijkaard1.github.io` |
| `ADMIN_ID` | Student ID of the admin account |
| `ADMIN_PASSWORD` | Admin password (changing it and redeploying changes the password) |
| `BREVO_API_KEY` | API key from Brevo, used to send verification emails |
| `MAIL_FROM` | Sender address verified in Brevo |
| `MAIL_FROM_NAME` | Sender name, defaults to `StudyBuddy` |
| `TRUSTED_PUBLIC_PROXIES` | How many public proxy addresses (a CDN such as Cloudflare) sit in front of the app; default `1`. Check `/whoami` after deploying |

4. Put the service address in `config.js`.

The admin account is created from `ADMIN_ID` and `ADMIN_PASSWORD`. Never put these values in the code or in the repo.

**Frontend:** push to `main`. GitHub Pages publishes the root folder.

## Installation and notification maintenance

Use HTTPS or localhost. The manifest, service worker and app routes use relative paths for GitHub Pages. When changing a cached file, update its version in the HTML, the asset list and the cache version in `sw.js`. Run `node --test tools/test_pwa.cjs` from the repository root to check offline files and notification routing.

The backend creates a VAPID signing key on first use and keeps it in the database across deployments. Protect the database and its backups. Only the public key is returned to clients. Losing the signing key requires devices to re-subscribe. Push delivery is best effort. A background task sends the alert after the corresponding action succeeds. There is no persistent delivery queue or scheduled reminder service.

Run `python -m unittest test_push` from `backend` with its virtual environment active. It uses an isolated database and a simulated provider. For a device check, install on a supported device, opt in, background the app and use another test account to send a message. Check the notification opens Chats, then disable alerts and confirm they stop.

## Limitations

- Login limits depend on the server seeing each visitor's real IP address. Open `https://YOUR-SERVICE.onrender.com/whoami` in your browser: it should show your own public IP. If it shows something else, change `TRUSTED_PUBLIC_PROXIES`.

- Chat uses polling (every 3 seconds), not real-time WebSockets, so messages can take a few seconds to appear.
- Voice messages are stored in the database and limited to about 30 seconds.
- Emails are sent from a single verified address (no custom domain), so some may land in spam. A custom domain with SPF/DKIM would improve delivery.
- If Brevo is down or the settings are missing, signup and password resets fail with an error instead of falling back.
- Image moderation is a placeholder that always passes.
- Stickers replace real GIF search; add a Giphy key in `app.js` to enable it.
- Profile photos are stored in the database as small images (under 400 KB).
- The admin sign-in form is on a public page. It is hidden from search engines but not secret, so use a strong admin password.

## Next steps

- Real-time chat over WebSockets
- Send emails from a custom domain for better delivery
