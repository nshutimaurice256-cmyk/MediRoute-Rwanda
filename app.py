"""MediRoute Rwanda v1.0.0-rc2 API. Fictional data only; not for clinical use."""
from pathlib import Path
from datetime import datetime
import os
import re
import sqlite3
import math
import calendar
from datetime import date, timedelta
from flask import Flask, jsonify, request, send_from_directory, session
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import secrets

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("MEDIROUTE_DB", str(BASE_DIR / "mediroute.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
app = Flask(__name__, static_folder=None)
app.config["JSON_SORT_KEYS"] = False
app.secret_key = os.environ.get("MEDIROUTE_SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=False, PERMANENT_SESSION_LIFETIME=60*60*8)

DEMO_ITEMS = [
    ("EG", "Examination gloves", 18, "boxes", 25, "2027-04"),
    ("RT", "Rapid diagnostic tests", 64, "kits", 20, "2027-02"),
    ("GB", "Gauze bandages", 12, "packs", 20, "2027-08"),
    ("PM", "Protective masks", 86, "boxes", 25, "2027-06"),
    ("HS", "Hand sanitizer", 9, "bottles", 15, "2026-12"),
]
DEMO_REQUESTS = [
    ("MR-104", "Examination gloves", "Demo Health Centre A", 40, "High", "Review needed"),
    ("MR-103", "Gauze bandages", "Demo Health Centre B", 25, "Standard", "Pending"),
    ("MR-102", "Rapid diagnostic tests", "Demo Health Centre C", 30, "Standard", "Delivered"),
]
STATUSES = {"Review needed", "Pending", "Approved", "In Transit", "Delivered"}
PRIORITIES = {"High", "Standard"}
CODE_RE = re.compile(r"^[A-Z]{2,4}$")
EXPIRY_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def connect():
    con = sqlite3.connect(str(DB_PATH), timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 10000")
    return con


def init_db():
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS inventory (
            code TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
            quantity INTEGER NOT NULL CHECK(quantity >= 0),
            unit TEXT NOT NULL, threshold INTEGER NOT NULL CHECK(threshold >= 1),
            expiry TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS supply_requests (
            id TEXT PRIMARY KEY, item TEXT NOT NULL, facility TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity >= 1), priority TEXT NOT NULL,
            status TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_requests_created ON supply_requests(created_at);
        CREATE INDEX IF NOT EXISTS idx_inventory_name ON inventory(name);
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_user_id INTEGER,
            actor_username TEXT NOT NULL DEFAULT 'system',
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL DEFAULT '',
            details TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            audience_role TEXT NOT NULL DEFAULT '',
            audience_user_id INTEGER,
            notification_type TEXT NOT NULL,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            read_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications(created_at);
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin','inventory_officer','facility_staff')),
            facility TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id TEXT NOT NULL UNIQUE REFERENCES supply_requests(id),
            assigned_username TEXT NOT NULL,
            transport_mode TEXT NOT NULL,
            tracking_code TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'Assigned',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_deliveries_status ON deliveries(status);
        CREATE TABLE IF NOT EXISTS delivery_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            delivery_id INTEGER NOT NULL REFERENCES deliveries(id) ON DELETE CASCADE,
            event_status TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            actor_username TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_delivery_events_delivery ON delivery_events(delivery_id, id);
        CREATE TABLE IF NOT EXISTS consumption_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inventory_code TEXT NOT NULL REFERENCES inventory(code),
            quantity_used INTEGER NOT NULL CHECK(quantity_used >= 1),
            note TEXT NOT NULL DEFAULT '',
            actor_username TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_consumption_code_date ON consumption_logs(inventory_code, created_at);
        """)
        # Backward-compatible migration: keep all existing supply request rows.
        request_columns = {row[1] for row in con.execute("PRAGMA table_info(supply_requests)").fetchall()}
        if "created_by" not in request_columns:
            con.execute("ALTER TABLE supply_requests ADD COLUMN created_by INTEGER REFERENCES users(id)")
        if con.execute("SELECT COUNT(*) FROM inventory").fetchone()[0] == 0:
            con.executemany("INSERT INTO inventory(code,name,quantity,unit,threshold,expiry) VALUES(?,?,?,?,?,?)", DEMO_ITEMS)
        if con.execute("SELECT COUNT(*) FROM supply_requests").fetchone()[0] == 0:
            con.executemany("INSERT INTO supply_requests(id,item,facility,quantity,priority,status) VALUES(?,?,?,?,?,?)", DEMO_REQUESTS)


ROLE_NAMES = {"admin": "Administrator", "inventory_officer": "Inventory Officer", "facility_staff": "Facility Staff"}


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    with connect() as con:
        row = con.execute("SELECT id,full_name,username,role,facility,active FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not row["active"]:
        session.clear()
        return None
    return row_dict(row)


def login_required(*roles):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                return error("Please log in to continue", 401)
            if roles and user["role"] not in roles:
                return error("You do not have permission to perform this action", 403)
            return fn(*args, **kwargs)
        return wrapped
    return decorate


def valid_password(value):
    return isinstance(value, str) and len(value) >= 10 and len(value) <= 128


def error(message, status):
    return jsonify({"error": message}), status


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    return data


def clean_text(value, field, maximum=100):
    if not isinstance(value, str):
        return None, f"{field} must be text"
    value = value.strip()
    if not value:
        return None, f"{field} is required"
    if len(value) > maximum:
        return None, f"{field} must be {maximum} characters or fewer"
    if any(ord(ch) < 32 for ch in value):
        return None, f"{field} contains invalid control characters"
    return value, None


def whole_number(value, field, minimum, maximum=10000000):
    # Reject booleans, decimal strings and floats rather than silently rounding.
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None, f"{field} must be a whole number"
    if isinstance(value, str) and not re.fullmatch(r"-?\d+", value.strip()):
        return None, f"{field} must be a whole number"
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None, f"{field} must be a whole number"
    if number < minimum or number > maximum:
        return None, f"{field} must be between {minimum} and {maximum}"
    return number, None


def row_dict(row):
    return dict(row) if row else None


def record_activity(action, entity_type, entity_id="", details=""):
    """Persist a minimal audit event. Never store passwords or sensitive health data."""
    user_id = session.get("user_id")
    username = "system"
    if user_id:
        try:
            with connect() as con:
                row = con.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
                if row: username = row["username"]
        except sqlite3.Error:
            pass
    with connect() as con:
        con.execute("INSERT INTO audit_logs(actor_user_id,actor_username,action,entity_type,entity_id,details) VALUES(?,?,?,?,?,?)",
                    (user_id, username, action, entity_type, str(entity_id)[:80], str(details)[:240]))


def create_notification(title, message, notification_type="info", audience_role="", audience_user_id=None):
    with connect() as con:
        con.execute("INSERT INTO notifications(audience_role,audience_user_id,notification_type,title,message) VALUES(?,?,?,?,?)",
                    (audience_role, audience_user_id, notification_type, title[:100], message[:240]))


@app.errorhandler(404)
def not_found(_exc):
    if request.path.startswith("/api/"):
        return error("API endpoint or record not found", 404)
    return "Page not found", 404


@app.errorhandler(sqlite3.OperationalError)
def database_busy(_exc):
    app.logger.exception("Database operation failed")
    return error("Database is temporarily unavailable. Please retry.", 503)


@app.errorhandler(sqlite3.DatabaseError)
def database_error(_exc):
    app.logger.exception("Database error")
    return error("A database error occurred. Existing records were not intentionally cleared.", 500)


@app.get("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/styles.css")
def stylesheet():
    return send_from_directory(BASE_DIR, "styles.css", mimetype="text/css")


@app.get("/app.js")
def frontend_script():
    return send_from_directory(BASE_DIR, "app.js", mimetype="application/javascript")


@app.get("/api/health")
def health():
    try:
        with connect() as con:
            con.execute("SELECT 1").fetchone()
        return jsonify({"status": "ok", "database": "connected", "project": "MediRoute Rwanda", "version": "1.0.0-rc2"})
    except sqlite3.Error:
        app.logger.exception("Health check database failure")
        return error("Database connection failed", 503)


@app.get("/api/auth/status")
def auth_status():
    with connect() as con:
        count = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return jsonify({"setup_required": count == 0, "user": current_user()})


@app.post("/api/auth/setup")
def setup_admin():
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    full_name, err = clean_text(data.get("full_name"), "full_name", 80)
    if err: return error(err, 400)
    username, err = clean_text(data.get("username"), "username", 40)
    if err: return error(err, 400)
    password = data.get("password")
    if not valid_password(password): return error("Password must be 10–128 characters", 400)
    try:
        with connect() as con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT COUNT(*) FROM users").fetchone()[0] != 0:
                return error("Administrator setup has already been completed", 409)
            cur = con.execute("INSERT INTO users(full_name,username,password_hash,role) VALUES(?,?,?, 'admin')",
                              (full_name, username, generate_password_hash(password)))
            user_id = cur.lastrowid
        session.clear(); session["user_id"] = user_id; session.permanent = True
        record_activity("admin_setup", "user", user_id, "Initial administrator account created")
        return jsonify({"message":"Administrator account created", "user":current_user()}), 201
    except sqlite3.IntegrityError:
        return error("That username is already in use", 409)


@app.post("/api/auth/login")
def login():
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    username = data.get("username"); password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str): return error("Username and password are required", 400)
    with connect() as con:
        user = con.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE", (username.strip(),)).fetchone()
    if not user or not user["active"] or not check_password_hash(user["password_hash"], password):
        return error("Incorrect username or password, or account disabled", 401)
    session.clear(); session["user_id"] = user["id"]; session.permanent = True
    record_activity("login", "user", user["id"], "User signed in")
    return jsonify({"message":"Login successful", "user":current_user()})


@app.post("/api/auth/logout")
def logout():
    user_id = session.get("user_id")
    if user_id:
        record_activity("logout", "user", user_id, "User signed out")
    session.clear()
    return jsonify({"message":"Logged out"})


@app.get("/api/auth/me")
@login_required()
def auth_me():
    return jsonify(current_user())


@app.get("/api/users")
@login_required("admin")
def list_users():
    with connect() as con:
        rows = con.execute("SELECT id,full_name,username,role,facility,active,created_at FROM users ORDER BY id").fetchall()
    return jsonify([row_dict(row) for row in rows])


@app.post("/api/users")
@login_required("admin")
def create_user():
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    full_name, err = clean_text(data.get("full_name"), "full_name", 80)
    if err: return error(err, 400)
    username, err = clean_text(data.get("username"), "username", 40)
    if err: return error(err, 400)
    password = data.get("password")
    if not valid_password(password): return error("Password must be 10–128 characters", 400)
    role = data.get("role")
    if role not in ROLE_NAMES: return error("Choose a valid user role", 400)
    facility = data.get("facility", "")
    if not isinstance(facility, str) or len(facility.strip()) > 100: return error("Facility must be 100 characters or fewer", 400)
    if role == "facility_staff" and not facility.strip(): return error("Facility Staff must be assigned a demo facility", 400)
    try:
        with connect() as con:
            cur = con.execute("INSERT INTO users(full_name,username,password_hash,role,facility) VALUES(?,?,?,?,?)",
                              (full_name, username, generate_password_hash(password), role, facility.strip()))
            row = con.execute("SELECT id,full_name,username,role,facility,active,created_at FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
        record_activity("user_created", "user", cur.lastrowid, f"Created {role} account: {username}")
        return jsonify(row_dict(row)), 201
    except sqlite3.IntegrityError:
        return error("That username is already in use", 409)


@app.patch("/api/users/<int:user_id>/active")
@login_required("admin")
def set_user_active(user_id):
    data = json_object()
    if data is None or not isinstance(data.get("active"), bool): return error("active must be true or false", 400)
    if user_id == session.get("user_id") and not data["active"]: return error("You cannot disable your own account", 400)
    with connect() as con:
        cur = con.execute("UPDATE users SET active=? WHERE id=?", (1 if data["active"] else 0, user_id))
        if cur.rowcount == 0: return error("User not found", 404)
    record_activity("user_access_changed", "user", user_id, "Enabled account" if data["active"] else "Disabled account")
    return jsonify({"message":"User access updated"})


@app.get("/api/inventory")
@login_required()
def list_inventory():
    with connect() as con:
        rows = con.execute("SELECT * FROM inventory ORDER BY name").fetchall()
    return jsonify([row_dict(row) for row in rows])


@app.post("/api/inventory")
@login_required("admin", "inventory_officer")
def add_inventory():
    data = json_object()
    if data is None:
        return error("Send a valid JSON object", 400)
    code, err = clean_text(data.get("code"), "code", 4)
    if err: return error(err, 400)
    code = code.upper()
    if not CODE_RE.fullmatch(code): return error("code must contain 2–4 letters", 400)
    name, err = clean_text(data.get("name"), "name", 80)
    if err: return error(err, 400)
    unit, err = clean_text(data.get("unit"), "unit", 24)
    if err: return error(err, 400)
    quantity, err = whole_number(data.get("quantity"), "quantity", 0)
    if err: return error(err, 400)
    threshold, err = whole_number(data.get("threshold"), "threshold", 1)
    if err: return error(err, 400)
    expiry = data.get("expiry", "")
    if not isinstance(expiry, str): return error("expiry must be text in YYYY-MM format", 400)
    expiry = expiry.strip()
    if expiry and not EXPIRY_RE.fullmatch(expiry): return error("expiry must use YYYY-MM format", 400)
    try:
        with connect() as con:
            con.execute("INSERT INTO inventory(code,name,quantity,unit,threshold,expiry) VALUES(?,?,?,?,?,?)",
                        (code, name, quantity, unit, threshold, expiry))
            row = con.execute("SELECT * FROM inventory WHERE code=?", (code,)).fetchone()
        record_activity("inventory_item_created", "inventory", code, f"Added {name}")
        if quantity <= threshold:
            create_notification("Low stock detected", f"{name} ({code}) is at or below its demo threshold.", "warning", audience_role="admin")
        return jsonify(row_dict(row)), 201
    except sqlite3.IntegrityError:
        return error("An inventory item with that code or name already exists", 409)


@app.patch("/api/inventory/<code>/stock")
@login_required("admin", "inventory_officer")
def adjust_stock(code):
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    change, err = whole_number(data.get("change"), "change", -10000000, 10000000)
    if err: return error(err, 400)
    code = code.strip().upper()
    if not CODE_RE.fullmatch(code): return error("Invalid inventory code", 400)
    with connect() as con:
        cur = con.execute("UPDATE inventory SET quantity=quantity+?, updated_at=CURRENT_TIMESTAMP WHERE code=? AND quantity+?>=0",
                          (change, code, change))
        if cur.rowcount == 0:
            exists = con.execute("SELECT 1 FROM inventory WHERE code=?", (code,)).fetchone()
            if not exists: return error("Inventory item not found", 404)
            return error("Stock quantity cannot become negative", 400)
        row = con.execute("SELECT * FROM inventory WHERE code=?", (code,)).fetchone()
    record_activity("stock_adjusted", "inventory", code, f"Quantity changed by {change}; new quantity {row['quantity']}")
    if row["quantity"] <= row["threshold"]:
        create_notification("Low stock alert", f"{row['name']} ({code}) is at or below its demo threshold.", "warning", audience_role="admin")
    return jsonify(row_dict(row))


@app.get("/api/requests")
@login_required()
def list_requests():
    user = current_user()
    with connect() as con:
        if user["role"] == "facility_staff":
            rows = con.execute("SELECT * FROM supply_requests WHERE facility=? ORDER BY created_at DESC, id DESC", (user["facility"],)).fetchall()
        else:
            rows = con.execute("SELECT * FROM supply_requests ORDER BY created_at DESC, id DESC").fetchall()
    return jsonify([row_dict(row) for row in rows])


@app.post("/api/requests")
@login_required("admin", "facility_staff")
def create_request():
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    item, err = clean_text(data.get("item"), "item", 80)
    if err: return error(err, 400)
    user = current_user()
    if user["role"] == "facility_staff":
        facility = user["facility"]
    else:
        facility, err = clean_text(data.get("facility"), "facility", 100)
        if err: return error(err, 400)
    quantity, err = whole_number(data.get("quantity"), "quantity", 1)
    if err: return error(err, 400)
    priority = data.get("priority", "Standard")
    if not isinstance(priority, str) or priority not in PRIORITIES: return error("priority must be High or Standard", 400)
    try:
        with connect() as con:
            con.execute("BEGIN IMMEDIATE")
            number = con.execute("SELECT COALESCE(MAX(CAST(SUBSTR(id,4) AS INTEGER)),100)+1 FROM supply_requests").fetchone()[0]
            request_id = f"MR-{number}"
            status = "Review needed" if priority == "High" else "Pending"
            con.execute("INSERT INTO supply_requests(id,item,facility,quantity,priority,status,created_by) VALUES(?,?,?,?,?,?,?)",
                        (request_id, item, facility, quantity, priority, status, user["id"]))
            row = con.execute("SELECT * FROM supply_requests WHERE id=?", (request_id,)).fetchone()
        record_activity("supply_request_created", "supply_request", request_id, f"{item} requested by {facility}; quantity {quantity}")
        create_notification("New supply request", f"{request_id}: {item} requested by {facility}.", "request", audience_role="admin")
        return jsonify(row_dict(row)), 201
    except sqlite3.IntegrityError:
        return error("Could not create request because of a data conflict", 409)


@app.patch("/api/requests/<request_id>/status")
@login_required("admin")
def update_request_status(request_id):
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    status = data.get("status")
    if not isinstance(status, str) or status.strip() not in STATUSES:
        return error("status must be Review needed, Pending, Approved, In Transit or Delivered", 400)
    status = status.strip()
    with connect() as con:
        cur = con.execute("UPDATE supply_requests SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (status, request_id.strip().upper()))
        if cur.rowcount == 0: return error("Supply request not found", 404)
        row = con.execute("SELECT * FROM supply_requests WHERE id=?", (request_id.strip().upper(),)).fetchone()
    record_activity("request_status_changed", "supply_request", request_id, f"Status changed to {status}")
    if row["created_by"]:
        create_notification("Supply request updated", f"{request_id} is now {status}.", "status", audience_user_id=row["created_by"])
    return jsonify(row_dict(row))


DELIVERY_STATUSES = {"Assigned", "Picked Up", "In Transit", "Delivered", "Exception"}
DELIVERY_TRANSITIONS = {
    "Assigned": {"Picked Up", "Exception"},
    "Picked Up": {"In Transit", "Exception"},
    "In Transit": {"Delivered", "Exception"},
    "Exception": {"Assigned", "Picked Up", "In Transit"},
    "Delivered": set(),
}
TRANSPORT_MODES = {"Motorcycle", "Vehicle", "Drone (simulation)", "Other"}


@app.get("/api/deliveries")
@login_required()
def list_deliveries():
    user = current_user()
    with connect() as con:
        if user["role"] == "facility_staff":
            rows = con.execute("""SELECT d.*, r.item, r.facility, r.quantity, r.priority
                FROM deliveries d JOIN supply_requests r ON r.id=d.request_id
                WHERE r.facility=? ORDER BY d.id DESC""", (user["facility"],)).fetchall()
        else:
            rows = con.execute("""SELECT d.*, r.item, r.facility, r.quantity, r.priority
                FROM deliveries d JOIN supply_requests r ON r.id=d.request_id
                ORDER BY d.id DESC""").fetchall()
    return jsonify([row_dict(row) for row in rows])


@app.post("/api/deliveries")
@login_required("admin", "inventory_officer")
def create_delivery():
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    request_id, err = clean_text(data.get("request_id"), "request_id", 20)
    if err: return error(err, 400)
    request_id = request_id.upper()
    assigned_username, err = clean_text(data.get("assigned_username"), "assigned_username", 40)
    if err: return error(err, 400)
    mode = data.get("transport_mode")
    if not isinstance(mode, str) or mode not in TRANSPORT_MODES:
        return error("Choose a valid transport mode", 400)
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        req = con.execute("SELECT * FROM supply_requests WHERE id=?", (request_id,)).fetchone()
        if not req: return error("Supply request not found", 404)
        if req["status"] != "Approved": return error("Only approved requests can be assigned for delivery", 409)
        staff = con.execute("SELECT username FROM users WHERE username=? COLLATE NOCASE AND active=1 AND role='inventory_officer'", (assigned_username,)).fetchone()
        if not staff: return error("Assigned username must belong to an active Inventory Officer", 400)
        try:
            cur = con.execute("INSERT INTO deliveries(request_id,assigned_username,transport_mode,tracking_code,status) VALUES(?,?,?,?, 'Assigned')",
                              (request_id, staff["username"], mode, "MRD-" + request_id))
        except sqlite3.IntegrityError:
            return error("A delivery has already been created for this request", 409)
        delivery_id = cur.lastrowid
        con.execute("INSERT INTO delivery_events(delivery_id,event_status,note,actor_username) VALUES(?,?,?,?)",
                    (delivery_id, "Assigned", "Delivery assigned and prepared for dispatch", (current_user() or {}).get("username", "user")))
        row = con.execute("SELECT * FROM deliveries WHERE id=?", (delivery_id,)).fetchone()
    record_activity("delivery_assigned", "delivery", row["tracking_code"], f"{request_id} assigned to {staff['username']} via {mode}")
    create_notification("Delivery assigned", f"{request_id} has been assigned to {staff['username']}.", "delivery", audience_role="admin")
    with connect() as con:
        req = con.execute("SELECT created_by FROM supply_requests WHERE id=?", (request_id,)).fetchone()
    if req and req["created_by"]:
        create_notification("Delivery assigned", f"Your request {request_id} has been assigned for delivery.", "delivery", audience_user_id=req["created_by"])
    return jsonify(row_dict(row)), 201


@app.patch("/api/deliveries/<int:delivery_id>/status")
@login_required("admin", "inventory_officer")
def update_delivery_status(delivery_id):
    data = json_object()
    if data is None: return error("Send a valid JSON object", 400)
    status = data.get("status")
    if not isinstance(status, str) or status not in DELIVERY_STATUSES:
        return error("Choose a valid delivery status", 400)
    note = data.get("note", "")
    if not isinstance(note, str) or len(note.strip()) > 240:
        return error("Note must be 240 characters or fewer", 400)
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        delivery = con.execute("SELECT * FROM deliveries WHERE id=?", (delivery_id,)).fetchone()
        if not delivery: return error("Delivery not found", 404)
        if status not in DELIVERY_TRANSITIONS[delivery["status"]]:
            return error(f"Cannot change delivery from {delivery['status']} to {status}", 409)
        con.execute("UPDATE deliveries SET status=?, notes=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (status, note.strip(), delivery_id))
        con.execute("INSERT INTO delivery_events(delivery_id,event_status,note,actor_username) VALUES(?,?,?,?)",
                    (delivery_id, status, note.strip(), (current_user() or {}).get("username", "user")))
        request_status = "In Transit" if status == "In Transit" else "Delivered" if status == "Delivered" else None
        if request_status:
            con.execute("UPDATE supply_requests SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        (request_status, delivery["request_id"]))
        row = con.execute("SELECT * FROM deliveries WHERE id=?", (delivery_id,)).fetchone()
        req = con.execute("SELECT created_by FROM supply_requests WHERE id=?", (delivery["request_id"],)).fetchone()
    record_activity("delivery_status_changed", "delivery", delivery["tracking_code"], f"Status changed to {status}")
    if req and req["created_by"]:
        create_notification("Delivery progress updated", f"{delivery['request_id']} is now {status}.", "delivery", audience_user_id=req["created_by"])
    return jsonify(row_dict(row))


@app.get("/api/deliveries/<int:delivery_id>/events")
@login_required()
def delivery_events(delivery_id):
    user = current_user()
    with connect() as con:
        delivery = con.execute("SELECT d.id, r.facility FROM deliveries d JOIN supply_requests r ON r.id=d.request_id WHERE d.id=?", (delivery_id,)).fetchone()
        if not delivery: return error("Delivery not found", 404)
        if user["role"] == "facility_staff" and delivery["facility"] != user["facility"]:
            return error("You do not have permission to view this delivery", 403)
        rows = con.execute("SELECT event_status,note,actor_username,created_at FROM delivery_events WHERE delivery_id=? ORDER BY id", (delivery_id,)).fetchall()
    return jsonify([row_dict(row) for row in rows])


@app.get("/api/audit")
@login_required("admin")
def get_audit_logs():
    limit = request.args.get("limit", "100")
    try: limit = max(1, min(200, int(limit)))
    except ValueError: return error("limit must be a number", 400)
    with connect() as con:
        rows = con.execute("SELECT id,actor_username,action,entity_type,entity_id,details,created_at FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return jsonify([row_dict(row) for row in rows])


@app.get("/api/notifications")
@login_required()
def get_notifications():
    user = current_user()
    with connect() as con:
        rows = con.execute("SELECT id,notification_type,title,message,read_at,created_at FROM notifications WHERE (audience_role='' OR audience_role=?) AND (audience_user_id IS NULL OR audience_user_id=?) ORDER BY id DESC LIMIT 100", (user["role"], user["id"])).fetchall()
    return jsonify([row_dict(row) for row in rows])


@app.patch("/api/notifications/<int:notification_id>/read")
@login_required()
def mark_notification_read(notification_id):
    user = current_user()
    with connect() as con:
        cur = con.execute("UPDATE notifications SET read_at=CURRENT_TIMESTAMP WHERE id=? AND (audience_role='' OR audience_role=?) AND (audience_user_id IS NULL OR audience_user_id=?)", (notification_id, user["role"], user["id"]))
        if cur.rowcount == 0: return error("Notification not found", 404)
    return jsonify({"message":"Notification marked as read"})



@app.post("/api/consumption")
@login_required("admin", "inventory_officer")
def record_consumption():
    """Record a fictional stock-use event and deduct it from on-hand inventory."""
    data = json_object()
    if data is None:
        return error("Send a valid JSON object", 400)
    code, err = clean_text(data.get("code"), "code", 4)
    if err:
        return error(err, 400)
    code = code.upper()
    if not CODE_RE.fullmatch(code):
        return error("Invalid inventory code", 400)
    quantity, err = whole_number(data.get("quantity_used"), "quantity_used", 1, 10000000)
    if err:
        return error(err, 400)
    note = data.get("note", "")
    if not isinstance(note, str) or len(note.strip()) > 160:
        return error("note must be 160 characters or fewer", 400)
    user = current_user()
    try:
        with connect() as con:
            con.execute("BEGIN IMMEDIATE")
            item = con.execute("SELECT * FROM inventory WHERE code=?", (code,)).fetchone()
            if not item:
                return error("Inventory item not found", 404)
            if item["quantity"] < quantity:
                return error("Usage quantity exceeds available stock", 400)
            con.execute("UPDATE inventory SET quantity=quantity-?, updated_at=CURRENT_TIMESTAMP WHERE code=?", (quantity, code))
            cur = con.execute("INSERT INTO consumption_logs(inventory_code,quantity_used,note,actor_username) VALUES(?,?,?,?)",
                              (code, quantity, note.strip(), user["username"]))
            updated = con.execute("SELECT * FROM inventory WHERE code=?", (code,)).fetchone()
        record_activity("consumption_recorded", "inventory", code, f"Used {quantity} {item['unit']} of {item['name']}")
        if updated["quantity"] <= updated["threshold"]:
            create_notification("Low stock after usage", f"{updated['name']} ({code}) is now at or below its demo threshold.", "warning", audience_role="admin")
        return jsonify({"message": "Consumption recorded", "inventory": row_dict(updated), "consumption_id": cur.lastrowid}), 201
    except sqlite3.IntegrityError:
        return error("Could not record usage because of a data conflict", 409)


@app.get("/api/forecast")
@login_required("admin", "inventory_officer")
def inventory_forecast():
    """Rule-based stock outlook using recorded usage over the previous 30 days."""
    try:
        lead_time = int(request.args.get("lead_time_days", "14"))
    except (TypeError, ValueError):
        return error("lead_time_days must be a whole number", 400)
    if lead_time < 1 or lead_time > 180:
        return error("lead_time_days must be between 1 and 180", 400)
    today = date.today()
    window_start = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    with connect() as con:
        items = con.execute("SELECT * FROM inventory ORDER BY name").fetchall()
        usage = con.execute("""SELECT inventory_code, SUM(quantity_used) AS used
            FROM consumption_logs WHERE created_at >= ? GROUP BY inventory_code""", (window_start,)).fetchall()
    usage_by_code = {row["inventory_code"]: int(row["used"] or 0) for row in usage}
    results = []
    for item in items:
        used = usage_by_code.get(item["code"], 0)
        has_history = used > 0
        avg_daily = used / 30.0 if has_history else None
        days_remaining = (item["quantity"] / avg_daily) if avg_daily and item["quantity"] > 0 else (0 if avg_daily else None)
        if has_history:
            target_stock = item["threshold"] + (avg_daily * lead_time)
            reorder_qty = max(0, math.ceil(target_stock - item["quantity"]))
            if item["quantity"] <= item["threshold"]:
                risk = "Low stock"
            elif days_remaining is not None and days_remaining <= lead_time:
                risk = "Stockout risk"
            else:
                risk = "Monitor"
        else:
            reorder_qty = max(0, item["threshold"] - item["quantity"])
            risk = "Low stock" if item["quantity"] <= item["threshold"] else "Insufficient usage data"
        expiry_days = None
        expiry_status = "Not set"
        if item["expiry"]:
            year, month = map(int, item["expiry"].split("-"))
            expiry_date = date(year, month, calendar.monthrange(year, month)[1])
            expiry_days = (expiry_date - today).days
            expiry_status = "Expired" if expiry_days < 0 else ("Expiring soon" if expiry_days <= 90 else "OK")
        results.append({
            "code": item["code"], "name": item["name"], "quantity": item["quantity"],
            "unit": item["unit"], "threshold": item["threshold"], "expiry": item["expiry"],
            "consumed_30d": used, "average_daily_use": round(avg_daily, 2) if avg_daily is not None else None,
            "estimated_days_remaining": round(days_remaining, 1) if days_remaining is not None else None,
            "recommended_order_qty": reorder_qty, "risk": risk,
            "expiry_days_remaining": expiry_days, "expiry_status": expiry_status,
            "lead_time_days": lead_time, "forecast_window_days": 30
        })
    return jsonify({"lead_time_days": lead_time, "forecast_window_days": 30, "generated_on": today.isoformat(), "items": results})


@app.get("/api/summary")
@login_required("admin", "inventory_officer")
def summary():
    with connect() as con:
        inventory = con.execute("SELECT COUNT(*) total, SUM(CASE WHEN quantity <= threshold THEN 1 ELSE 0 END) low FROM inventory").fetchone()
        requests = con.execute("SELECT COUNT(*) total, SUM(CASE WHEN status='Delivered' THEN 1 ELSE 0 END) delivered FROM supply_requests").fetchone()
    return jsonify({"inventory_items": inventory["total"], "low_stock_items": inventory["low"] or 0,
                    "total_requests": requests["total"], "delivered_requests": requests["delivered"] or 0})


init_db()

if __name__ == "__main__":
    # Local phone-only development. Do not expose this unauthenticated demo server to the internet.
    app.run(host="127.0.0.1", port=5000, debug=False)
