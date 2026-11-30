# MediRoute Rwanda — Architecture

## High-level structure

```text
Mobile / desktop browser
        |
        | HTTP requests + JSON
        v
Flask application (app.py)
        |
        | SQL queries / transactions
        v
SQLite database (mediroute.db)
```

The browser loads `index.html`, `styles.css` and `app.js` from explicit Flask routes. The JavaScript calls JSON endpoints on the same origin. Flask validates incoming data, checks the signed-in user's role, performs database operations and returns JSON responses. SQLite stores application records locally.

## Main data domains

- Users and roles: administrator, inventory officer and facility staff.
- Inventory: item code, name, quantity, unit, threshold and expiry month.
- Supply requests: requested item, facility, quantity, priority and workflow status.
- Deliveries: request association, assignee, transport mode, tracking code and simulated status.
- Delivery events: timestamped status history and notes.
- Consumption logs: recorded usage used by the arithmetic forecast.
- Audit logs and notifications: accountability and user-facing updates.

## Security boundaries

- Role checks are enforced by backend route decorators; hiding controls in the browser is not the security boundary.
- Passwords are stored as Werkzeug password hashes.
- Session cookies are HTTP-only and SameSite=Lax.
- The local server binds to loopback (`127.0.0.1`). It is not configured for public deployment.
- Flask's default static serving is disabled. Only `index.html`, `styles.css` and `app.js` are exposed through explicit routes.
- Local database and secret configuration files must not be committed.

## Data flow example: add inventory

1. An authorized user submits the inventory form.
2. Browser-side checks catch common input mistakes.
3. JavaScript sends JSON to `POST /api/inventory`.
4. Flask checks the session role and validates each field again.
5. SQLite stores the item and the application records activity/notification data where applicable.
6. The API returns the saved record; the browser updates the inventory view.

## Forecast logic

Consumption logs from the preceding 30 days feed a rule-based estimate. The system calculates average daily use, estimated days of stock and a suggested order quantity using the configured threshold and lead time. This is a deterministic calculation, not AI/ML.
