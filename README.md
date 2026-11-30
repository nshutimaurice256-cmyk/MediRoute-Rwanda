# MediRoute Rwanda

**A healthcare-supply inventory and logistics coordination learning prototype.**

MediRoute Rwanda is a solo portfolio project exploring how a small digital workflow can connect stock visibility, facility supply requests, dispatch coordination, consumption records and basic replenishment estimates. It uses fictional demo records only and is not affiliated with a health organization, government agency or logistics company.

> **Status: v1.0.0-rc2 — Release Candidate 2.** This is a local learning prototype, not production healthcare software. Runtime, Android-device, migration and end-to-end acceptance testing remain to be completed by the project owner.

## Features

- Role-based sign-in for Administrator, Inventory Officer and Facility Staff.
- Inventory records with item codes, quantities, units, reorder thresholds and expiry months.
- Facility supply requests, priorities and status workflow.
- Dispatch assignment with transport-mode selection and simulated delivery status events.
- Activity/audit history and notifications.
- Consumption recording and rule-based replenishment estimates.
- CSV export for forecast/procurement review.
- SQLite persistence and JSON API built with Flask.

## Technology stack

| Layer | Technology |
|---|---|
| Front end | HTML5, CSS3, vanilla JavaScript |
| Back end | Python, Flask |
| Database | SQLite |
| API | JSON over local HTTP |
| Development target | Android phone using Pydroid 3 and a mobile browser |

## Run locally

1. Install Python 3 and Flask (`python -m pip install -r requirements.txt`).
2. Extract the project into a writable folder.
3. Open a terminal in that folder and run `python app.py`.
4. Open `http://127.0.0.1:5000/` in a browser on the same device.
5. On first launch, create the administrator account. On later launches, sign in.

### Android / Pydroid 3

1. Stop any older MediRoute Flask process.
2. Extract this release into a new folder. Do not overwrite your previous version.
3. Back up your existing `mediroute.db` before migration.
4. If preserving v0.9 records, copy that database into the new release folder only after backing it up.
5. Install Flask from Pydroid's Pip interface using `requirements.txt` or `Flask>=3.0,<4.0`.
6. Run this folder's `app.py` in Pydroid 3.
7. Open `http://127.0.0.1:5000/` in Chrome. Do not open `index.html` directly from a file manager.
8. Sign in with the existing account. If the session was invalidated, sign in again.

## Data and security

- SQLite database files are local runtime data and are excluded from Git by `.gitignore`.
- Back up `mediroute.db` before changing versions. Do not delete the old database until migration checks pass.
- Set `MEDIROUTE_SECRET_KEY` to a persistent, long random value if you need sessions to survive server restarts. Keep real secrets out of Git.
- Flask's automatic static-file serving is disabled. Only the public HTML, CSS and JavaScript assets are explicitly served; application source and local database files are not exposed through the static-file route.
- The server binds to `127.0.0.1` and uses local HTTP. Do not port-forward it or expose it to the public internet.
- Use fictional users, facilities, stock and consumption values only. Never enter patient information or confidential facility data.

## Forecast method

The forecast is arithmetic/rule-based, not machine learning or AI:

- Average daily use = consumption recorded in the preceding 30 days divided by 30.
- Estimated days remaining = current stock divided by average daily use, when usage history exists.
- Suggested order quantity = `max(0, reorder threshold + average daily use × supplier lead time − current stock)`.
- Expiry month is evaluated through its final calendar day.
- If there is no recent usage history, the application indicates insufficient usage data rather than inventing a rate.

These estimates are for software demonstration only. They must not be used as clinical, treatment, procurement or operational advice.

## API overview

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | API/database health and release version |
| GET | `/api/auth/status` | Check whether initial setup is required |
| POST | `/api/auth/setup` | Create the first administrator |
| POST | `/api/auth/login` | Sign in |
| POST | `/api/auth/logout` | Sign out |
| GET / POST | `/api/inventory` | List or add inventory items |
| PATCH | `/api/inventory/<code>/stock` | Adjust stock |
| GET / POST | `/api/requests` | List or create supply requests |
| PATCH | `/api/requests/<request_id>/status` | Update request status |
| GET / POST | `/api/deliveries` | List or assign simulated deliveries |
| PATCH | `/api/deliveries/<id>/status` | Update delivery status |
| GET | `/api/deliveries/<id>/events` | Read delivery event history |
| GET | `/api/audit` | Read activity history (authorized roles) |
| GET | `/api/notifications` | Read notifications |
| PATCH | `/api/notifications/<id>/read` | Mark a notification read |
| POST | `/api/consumption` | Record consumption |
| GET | `/api/forecast` | Generate rule-based stock estimates |
| GET | `/api/summary` | Read inventory/request summary |

## Testing and release evidence

See:
- `TESTING_GUIDE.md` — target-device acceptance checklist.
- `TEST_REPORT.md` — checks performed in this build environment and limitations.
- `ARCHITECTURE.md` — component and data-flow overview.
- `PORTFOLIO_OVERVIEW.md` — concise project summary.
- `CV_LINKEDIN_MATERIALS.md` — ready-to-adapt CV and LinkedIn descriptions.
- `CHANGELOG_v1.0.md` — release changes.

## Scope and limitations

No real-time GPS, drone control, live courier integration, external health-system integration, verified proof of delivery, patient records, clinical decision support, machine-learning prediction or production hosting is implemented. Delivery events are simulated. Forecasting is transparent arithmetic based on demo data.

## Authoring note

This repository is an independently developed learning/portfolio prototype. Feature descriptions should be read as implemented prototype functionality, not as evidence of deployment in a real healthcare network.
