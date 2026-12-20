import re
import math
import sqlite3
from datetime import date, datetime
from flask import Flask, render_template, request, redirect, url_for, flash, g

app = Flask(__name__)
app.secret_key = "change-this-secret-key"
DATABASE = "db.sqlite"
PER_PAGE = 5

# Fare per seat, by bus type
BUS_FARES = {
    "Seater": 500,
    "Semi-Sleeper": 800,
    "Sleeper": 1100,
    "AC Sleeper": 1500,
}

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,49}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[6-9]\d{9}$")
CITY_RE = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,39}$")


# ---------- Database ----------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with sqlite3.connect(DATABASE) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                passenger_name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT NOT NULL,
                source TEXT NOT NULL,
                destination TEXT NOT NULL,
                bus_type TEXT NOT NULL,
                seats INTEGER NOT NULL,
                travel_date TEXT NOT NULL,
                total_cost REAL NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


# ---------- Validation + cost calculation ----------
def validate(form, is_new=True):
    errors = []
    data = {
        "passenger_name": form.get("passenger_name", "").strip(),
        "email": form.get("email", "").strip().lower(),
        "phone": form.get("phone", "").strip(),
        "source": form.get("source", "").strip().title(),
        "destination": form.get("destination", "").strip().title(),
        "bus_type": form.get("bus_type", "").strip(),
        "travel_date": form.get("travel_date", "").strip(),
    }

    if not NAME_RE.match(data["passenger_name"]):
        errors.append("Name must be 2-50 characters (letters, spaces, . ' - only).")
    if not EMAIL_RE.match(data["email"]):
        errors.append("Enter a valid email address.")
    if not PHONE_RE.match(data["phone"]):
        errors.append("Phone must be a 10-digit number starting with 6, 7, 8 or 9.")
    if not CITY_RE.match(data["source"]):
        errors.append("Source must be 2-40 characters (letters, spaces, . ' - only).")
    if not CITY_RE.match(data["destination"]):
        errors.append("Destination must be 2-40 characters (letters, spaces, . ' - only).")
    if data["source"] and data["source"].lower() == data["destination"].lower():
        errors.append("Source and destination cannot be the same.")
    if data["bus_type"] not in BUS_FARES:
        errors.append("Select a valid bus type.")

    try:
        seats = int(form.get("seats", ""))
        if not 1 <= seats <= 10:
            errors.append("Seats must be between 1 and 10.")
    except ValueError:
        seats = 0
        errors.append("Seats must be a whole number.")

    try:
        travel = datetime.strptime(data["travel_date"], "%Y-%m-%d").date()
        if is_new and travel < date.today():
            errors.append("Travel date cannot be in the past.")
    except ValueError:
        errors.append("Enter a valid travel date.")

    # Automatic total cost = fare per seat x number of seats
    total = 0
    if not errors:
        total = BUS_FARES[data["bus_type"]] * seats

    data["seats"] = seats
    data["total_cost"] = total
    return data, errors


# ---------- Routes ----------
def render_index(form=None, edit_id=None):
    db = get_db()
    q = request.args.get("q", "").strip()
    bus_filter = request.args.get("bus_type", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1

    where, params = [], []
    if q:
        where.append("(passenger_name LIKE ? OR email LIKE ? OR phone LIKE ? "
                     "OR source LIKE ? OR destination LIKE ?)")
        params += [f"%{q}%"] * 5
    if bus_filter in BUS_FARES:
        where.append("bus_type = ?")
        params.append(bus_filter)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    total_rows = db.execute(
        f"SELECT COUNT(*) FROM bookings {where_sql}", params
    ).fetchone()[0]
    pages = max(1, math.ceil(total_rows / PER_PAGE))
    page = min(page, pages)

    bookings = db.execute(
        f"SELECT * FROM bookings {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
        params + [PER_PAGE, (page - 1) * PER_PAGE],
    ).fetchall()

    if edit_id and form is None:
        row = db.execute("SELECT * FROM bookings WHERE id = ?", (edit_id,)).fetchone()
        if row is None:
            flash("Booking not found.", "danger")
            edit_id = None
        else:
            form = dict(row)

    return render_template(
        "index.html",
        bookings=bookings,
        form=form or {},
        edit_id=edit_id,
        q=q,
        bus_filter=bus_filter,
        page=page,
        pages=pages,
        total_rows=total_rows,
        fares=BUS_FARES,
    )


@app.route("/")
def index():
    edit_id = request.args.get("edit", type=int)
    return render_index(edit_id=edit_id)


@app.route("/add", methods=["POST"])
def add():
    data, errors = validate(request.form, is_new=True)
    if errors:
        for e in errors:
            flash(e, "danger")
        return render_index(form=request.form)
    db = get_db()
    db.execute(
        """INSERT INTO bookings
           (passenger_name, email, phone, source, destination, bus_type,
            seats, travel_date, total_cost)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (data["passenger_name"], data["email"], data["phone"], data["source"],
         data["destination"], data["bus_type"], data["seats"],
         data["travel_date"], data["total_cost"]),
    )
    db.commit()
    flash(f"Booking added. Total cost: ₹{data['total_cost']:,.0f} "
          f"({data['seats']} seat(s)).", "success")
    return redirect(url_for("index"))


@app.route("/update/<int:id>", methods=["POST"])
def update(id):
    data, errors = validate(request.form, is_new=False)
    if errors:
        for e in errors:
            flash(e, "danger")
        return render_index(form=request.form, edit_id=id)
    db = get_db()
    db.execute(
        """UPDATE bookings SET passenger_name=?, email=?, phone=?, source=?,
           destination=?, bus_type=?, seats=?, travel_date=?, total_cost=?
           WHERE id=?""",
        (data["passenger_name"], data["email"], data["phone"], data["source"],
         data["destination"], data["bus_type"], data["seats"],
         data["travel_date"], data["total_cost"], id),
    )
    db.commit()
    flash(f"Booking updated. New total: ₹{data['total_cost']:,.0f}.", "success")
    return redirect(url_for("index"))


@app.route("/delete/<int:id>", methods=["POST"])
def delete(id):
    db = get_db()
    db.execute("DELETE FROM bookings WHERE id = ?", (id,))
    db.commit()
    flash("Booking deleted.", "warning")
    return redirect(url_for("index"))


@app.route("/dashboard")
def dashboard():
    db = get_db()
    summary = db.execute(
        "SELECT COUNT(*) AS bookings, COALESCE(SUM(total_cost),0) AS revenue, "
        "COALESCE(SUM(seats),0) AS seats, COALESCE(AVG(total_cost),0) AS avg_cost "
        "FROM bookings"
    ).fetchone()

    by_bus = db.execute(
        "SELECT bus_type, COUNT(*) AS cnt, COALESCE(SUM(total_cost),0) AS revenue "
        "FROM bookings GROUP BY bus_type"
    ).fetchall()
    by_month = db.execute(
        "SELECT substr(travel_date,1,7) AS month, COALESCE(SUM(total_cost),0) AS revenue "
        "FROM bookings GROUP BY month ORDER BY month"
    ).fetchall()
    top_routes = db.execute(
        "SELECT source || ' to ' || destination AS route, COUNT(*) AS cnt "
        "FROM bookings GROUP BY route ORDER BY cnt DESC LIMIT 5"
    ).fetchall()

    return render_template(
        "dashboard.html",
        summary=summary,
        bus_labels=[r["bus_type"] for r in by_bus],
        bus_counts=[r["cnt"] for r in by_bus],
        bus_revenue=[r["revenue"] for r in by_bus],
        month_labels=[m["month"] for m in by_month],
        month_revenue=[m["revenue"] for m in by_month],
        route_labels=[r["route"] for r in top_routes],
        route_counts=[r["cnt"] for r in top_routes],
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True)