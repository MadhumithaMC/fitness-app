from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
import json
import os

app = Flask(__name__)
# In production, set this via environment variable
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///fitness.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# -------------------- Models --------------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    name = db.Column(db.String(80), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    workouts = db.relationship("Workout", backref="user", lazy=True)
    logs = db.relationship("WorkoutLog", backref="user", lazy=True)

class Workout(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(50), nullable=True)  # e.g., Strength, Cardio, Flexibility
    target = db.Column(db.String(50), nullable=True)    # e.g., "5x5", "30 min", "10,000 steps"
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    logs = db.relationship("WorkoutLog", backref="workout", lazy=True, cascade="all, delete")

class WorkoutLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    workout_id = db.Column(db.Integer, db.ForeignKey("workout.id"), nullable=False)
    date = db.Column(db.Date, default=datetime.utcnow)
    sets = db.Column(db.Integer, nullable=True)
    reps = db.Column(db.Integer, nullable=True)
    duration_min = db.Column(db.Float, nullable=True)
    distance_km = db.Column(db.Float, nullable=True)
    calories = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)

# -------------------- Helpers --------------------
def current_user():
    uid = session.get("user_id")
    if uid is None:
        return None
    return db.session.get(User, uid)

def login_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

@app.template_filter("fmtdate")
def fmtdate(value, fmt="%b %d, %Y"):
    if not value:
        return ""
    if isinstance(value, datetime):
        value = value.date()
    return value.strftime(fmt)

# -------------------- Routes --------------------
@app.route("/")
def home():
    if current_user():
        return redirect(url_for("dashboard"))
    return render_template("home.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or not password:
            flash("All fields are required.", "danger")
            return redirect(url_for("register"))
        if User.query.filter_by(email=email).first():
            flash("Email already registered.", "warning")
            return redirect(url_for("register"))
        user = User(
            name=name,
            email=email,
            password_hash=generate_password_hash(password)
        )
        db.session.add(user)
        db.session.commit()
        session["user_id"] = user.id
        flash("Welcome! Your account has been created.", "success")
        return redirect(url_for("dashboard"))
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if not user or not check_password_hash(user.password_hash, password):
            flash("Invalid credentials.", "danger")
            return redirect(url_for("login"))
        session["user_id"] = user.id
        flash("Logged in successfully.", "success")
        return redirect(url_for("dashboard"))
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))

@app.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    today = datetime.utcnow().date()
    start7 = today - timedelta(days=6)
    start30 = today - timedelta(days=29)

    # Recent logs
    recent_logs = (WorkoutLog.query
                   .filter_by(user_id=user.id)
                   .order_by(WorkoutLog.date.desc())
                   .limit(10)
                   .all())

    # Today summary
    today_logs = WorkoutLog.query.filter_by(user_id=user.id, date=today).all()

    # Aggregates
    def aggregates(since):
        logs = (WorkoutLog.query
                .filter(WorkoutLog.user_id == user.id, WorkoutLog.date >= since)
                .all())
        total_sessions = len(logs)
        total_minutes = sum([l.duration_min or 0 for l in logs])
        total_cal = sum([l.calories or 0 for l in logs])
        distance = sum([l.distance_km or 0 for l in logs])
        return dict(sessions=total_sessions, minutes=total_minutes, calories=total_cal, distance=distance)

    agg7 = aggregates(start7)
    agg30 = aggregates(start30)

    # Chart data: last 14 days sessions per day
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    sessions_per_day = []
    for d in days:
        count = WorkoutLog.query.filter_by(user_id=user.id, date=d).count()
        sessions_per_day.append(dict(date=d.strftime("%Y-%m-%d"), count=count))

    chart_labels = [d["date"] for d in sessions_per_day]
    chart_values = [d["count"] for d in sessions_per_day]

    return render_template("dashboard.html",
                           user=user,
                           recent_logs=recent_logs,
                           today_logs=today_logs,
                           agg7=agg7, agg30=agg30,
                           chart_labels=json.dumps(chart_labels),
                           chart_values=json.dumps(chart_values))

@app.route("/workouts")
@login_required
def workouts():
    user = current_user()
    items = Workout.query.filter_by(user_id=user.id).order_by(Workout.created_at.desc()).all()
    return render_template("workouts.html", workouts=items)

@app.route("/workouts/new", methods=["GET", "POST"])
@login_required
def new_workout():
    user = current_user()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip()
        target = request.form.get("target", "").strip()
        if not name:
            flash("Workout name is required.", "danger")
            return redirect(url_for("new_workout"))
        w = Workout(user_id=user.id, name=name, category=category or None, target=target or None)
        db.session.add(w)
        db.session.commit()
        flash("Workout added!", "success")
        return redirect(url_for("workouts"))
    return render_template("new_workout.html")

@app.route("/logs/new", methods=["GET", "POST"])
@login_required
def new_log():
    user = current_user()
    workouts = Workout.query.filter_by(user_id=user.id).order_by(Workout.name.asc()).all()
    if not workouts:
        flash("Create a workout first.", "warning")
        return redirect(url_for("new_workout"))
    if request.method == "POST":
        workout_id = int(request.form.get("workout_id"))
        date = request.form.get("date") or datetime.utcnow().date().isoformat()
        date = datetime.strptime(date, "%Y-%m-%d").date()
        sets = request.form.get("sets") or None
        reps = request.form.get("reps") or None
        duration_min = request.form.get("duration_min") or None
        distance_km = request.form.get("distance_km") or None
        calories = request.form.get("calories") or None
        notes = request.form.get("notes") or None

        log = WorkoutLog(
            user_id=user.id, workout_id=workout_id, date=date,
            sets=int(sets) if sets else None,
            reps=int(reps) if reps else None,
            duration_min=float(duration_min) if duration_min else None,
            distance_km=float(distance_km) if distance_km else None,
            calories=int(calories) if calories else None,
            notes=notes
        )
        db.session.add(log)
        db.session.commit()
        flash("Log added!", "success")
        return redirect(url_for("dashboard"))
    return render_template("new_log.html", workouts=workouts, today=datetime.utcnow().date().isoformat())

@app.route("/analytics")
@login_required
def analytics():
    user = current_user()
    today = datetime.utcnow().date()
    start = today - timedelta(days=30)
    logs = (WorkoutLog.query
            .filter(WorkoutLog.user_id == user.id, WorkoutLog.date >= start)
            .order_by(WorkoutLog.date.asc())
            .all())

    # Build series by metric
    days = [start + timedelta(days=i) for i in range(31)]
    def series(metric):
        vals = []
        for d in days:
            filtered = [l for l in logs if l.date == d]
            s = sum([getattr(l, metric) or 0 for l in filtered])
            vals.append(s)
        return vals

    data = {
        "labels": [d.strftime("%Y-%m-%d") for d in days],
        "minutes": series("duration_min"),
        "calories": series("calories"),
        "distance": series("distance_km"),
        "sessions": [len([l for l in logs if l.date == d]) for d in days],
    }

    return render_template("analytics.html", data=json.dumps(data))

# CLI: init db
@app.cli.command("init-db")
def init_db():
    db.create_all()
    print("Initialized the database.")

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(host="0.0.0.0", port=5000, debug=True)