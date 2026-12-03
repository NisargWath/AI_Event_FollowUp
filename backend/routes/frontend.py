from flask import Blueprint, render_template

frontend_bp = Blueprint("frontend", __name__)


@frontend_bp.get("/")
def dashboard():
    return render_template("dashboard.html")


@frontend_bp.get("/events")
def events():
    return render_template("events.html")


@frontend_bp.get("/events/<int:event_id>")
def event_detail(event_id):
    return render_template("event_detail.html", event_id=event_id)


@frontend_bp.get("/conversations")
def conversations():
    return render_template("conversations.html")


@frontend_bp.get("/reviews")
def reviews():
    return render_template("reviews.html")


@frontend_bp.get("/drafts")
def drafts():
    return render_template("drafts.html")
