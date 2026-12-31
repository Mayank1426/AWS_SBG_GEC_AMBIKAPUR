"""Founding Member application blueprint (built-in validated form, duplicate check, pending queue)."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from db import get_db, query_one
from routes.admin.common import log_activity
from routes.helpers import (
    clean_form_text,
    generate_application_code,
    get_site_settings,
    is_valid_email,
    is_valid_phone,
    normalize_email,
)

membership_bp = Blueprint("membership", __name__)

DEFAULT_COLLEGE_NAME = "Government Engineering College Ambikapur, Chhattisgarh"
YEAR_OPTIONS = ("1st Year", "2nd Year", "3rd Year", "4th Year", "Other")
COURSE_SUGGESTIONS = (
    "B.Tech – Computer Science & Engineering (CSE)",
    "B.Tech – Electronics & Telecommunication (ETC)",
    "B.Tech – Electrical Engineering (EE)",
    "B.Tech – Mechanical Engineering (ME)",
    "B.Tech – Civil Engineering (CE)",
    "B.Tech – Mining Engineering",
    "M.Tech",
    "BCA",
    "MCA",
    "B.Sc (Computer Science / IT)",
    "M.Sc (Computer Science / IT)",
    "Diploma",
)


@membership_bp.route("/join", methods=("GET", "POST"))
def join():
    settings = get_site_settings()
    applications_open = settings.get("applications_open", "1") == "1"
    form_data = {
        "full_name": "",
        "email": "",
        "phone": "",
        "year_of_study": "",
        "course": "",
        "college_option": "gec_ambikapur",
        "other_college_name": "",
        "confirmation": "",
    }

    if request.method == "POST":
        if not applications_open:
            flash("Founding Member applications are currently closed.", "error")
            return redirect(url_for("membership.join"))

        full_name = " ".join(clean_form_text(request.form, "full_name", 120).split())
        email = normalize_email(clean_form_text(request.form, "email", 180))
        phone = clean_form_text(request.form, "phone", 25)
        year_of_study = clean_form_text(request.form, "year_of_study", 30)
        course = " ".join(clean_form_text(request.form, "course", 120).split())
        college_option = clean_form_text(request.form, "college_option", 30).lower()
        other_college_name = " ".join(clean_form_text(request.form, "other_college_name", 200).split())
        confirmation = request.form.get("confirmation") == "1"

        form_data = {
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "year_of_study": year_of_study if year_of_study in YEAR_OPTIONS else "",
            "course": course,
            "college_option": college_option if college_option in ("gec_ambikapur", "other") else "",
            "other_college_name": other_college_name,
            "confirmation": "1" if confirmation else "",
        }

        errors = []
        if len(full_name) < 2:
            errors.append("Please enter your full name.")
        if not is_valid_email(email):
            errors.append("Please enter a valid email address.")
        if not is_valid_phone(phone):
            errors.append("Please enter a valid WhatsApp number (10 to 15 digits).")
        if year_of_study not in YEAR_OPTIONS:
            errors.append("Please select your college year.")
        if len(course) < 2:
            errors.append("Please enter or select your course.")

        college_name = ""
        if college_option == "gec_ambikapur":
            college_name = DEFAULT_COLLEGE_NAME
        elif college_option == "other":
            if len(other_college_name) < 3:
                errors.append("Please enter your college name.")
            else:
                college_name = other_college_name
        else:
            errors.append("Please select your college.")

        if not confirmation:
            errors.append("Please tick the confirmation checkbox before submitting.")

        if not errors:
            # Duplicate protection using normalized email address only (never matches empty strings).
            existing_member = query_one(
                """
                SELECT id FROM members
                WHERE member_type = 'founding'
                  AND (
                      LOWER(TRIM(email)) = ?
                      OR (personal_email != '' AND LOWER(TRIM(personal_email)) = ?)
                  )
                LIMIT 1
                """,
                (email, email),
            )
            existing_app = query_one(
                """
                SELECT id, application_code, status FROM founding_member_applications
                WHERE status IN ('pending', 'approved')
                  AND (
                      LOWER(TRIM(email)) = ?
                      OR (personal_email != '' AND LOWER(TRIM(personal_email)) = ?)
                  )
                LIMIT 1
                """,
                (email, email),
            )

            if existing_member:
                errors.append(
                    "A Founding Member record already exists with this email address."
                )
            elif existing_app:
                ref = existing_app["application_code"] or f"#{existing_app['id']}"
                if existing_app["status"] == "approved":
                    errors.append(
                        f"Application {ref} with this email address is already approved."
                    )
                else:
                    errors.append(
                        f"An application ({ref}) with this email address is already pending review."
                    )

        if errors:
            for err in errors:
                flash(err, "error")
        else:
            conn = get_db()
            cur = conn.execute(
                """
                INSERT INTO founding_member_applications
                    (full_name, email, personal_email, phone, student_id, college_name,
                     branch, year_of_study, aws_experience, skills, motivation,
                     linkedin_url, github_url, status)
                VALUES (?, ?, '', ?, '', ?, ?, ?,
                        'beginner', '', 'Applied as Founding Member (confirmed accurate details).',
                        '', '', 'pending')
                """,
                (full_name, email, phone, college_name, course, year_of_study),
            )
            app_id = cur.lastrowid
            app_code = generate_application_code(app_id)
            conn.execute(
                "UPDATE founding_member_applications SET application_code = ? WHERE id = ?",
                (app_code, app_id),
            )
            conn.commit()

            log_activity(
                "application_submitted",
                "applications",
                f"New Founding Member application {app_code} submitted by {full_name} ({course}, {year_of_study}, {college_name}).",
                admin=None,
            )
            flash(
                f"Application {app_code} submitted successfully! Status is Pending until reviewed by an administrator.",
                "success",
            )
            return redirect(url_for("membership.join", submitted=1, ref=app_code))

    submitted = request.args.get("submitted") == "1"
    submitted_ref = clean_form_text(request.args, "ref", 30)
    return render_template(
        "pages/join.html",
        applications_open=applications_open,
        default_college_name=DEFAULT_COLLEGE_NAME,
        year_options=YEAR_OPTIONS,
        course_suggestions=COURSE_SUGGESTIONS,
        form_data=form_data,
        submitted=submitted,
        submitted_ref=submitted_ref,
    )
