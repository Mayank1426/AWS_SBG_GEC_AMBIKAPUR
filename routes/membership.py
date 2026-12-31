"""Founding Member application blueprint (Phase 4: validated submission, duplicate checks, pending queue)."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from db import get_db, query_one
from routes.admin.common import log_activity
from routes.helpers import (
    BRANCH_CHOICES,
    EXPERIENCE_CHOICES,
    YEAR_CHOICES,
    clean_form_text,
    generate_application_code,
    get_site_settings,
    is_valid_email,
    is_valid_phone,
    is_valid_url,
    normalize_email,
    normalize_student_id,
)

membership_bp = Blueprint("membership", __name__)


@membership_bp.route("/join", methods=("GET", "POST"))
def join():
    settings = get_site_settings()
    applications_open = settings.get("applications_open", "1") == "1"
    google_form_url = (settings.get("founding_member_form_url") or "").strip()
    form_data = {}
    valid_experiences = {item[0] for item in EXPERIENCE_CHOICES}

    if request.method == "POST":
        if not applications_open:
            flash("Founding Member applications are currently closed.", "error")
            return redirect(url_for("membership.join"))
        if google_form_url:
            return redirect(google_form_url)
        flash("Applications are collected exclusively through the official Google Form.", "info")
        return redirect(url_for("membership.join"))

        full_name = " ".join(clean_form_text(request.form, "full_name", 120).split())
        college_email = normalize_email(clean_form_text(request.form, "email", 180))
        personal_email = normalize_email(clean_form_text(request.form, "personal_email", 180))
        phone = clean_form_text(request.form, "phone", 25)
        student_id = normalize_student_id(clean_form_text(request.form, "student_id", 40))
        branch = clean_form_text(request.form, "branch", 100)
        year_of_study = clean_form_text(request.form, "year_of_study", 20)
        aws_experience = clean_form_text(request.form, "aws_experience", 20).lower() or "beginner"
        skills = clean_form_text(request.form, "skills", 300)
        motivation = clean_form_text(request.form, "motivation", 1500)
        linkedin_url = clean_form_text(request.form, "linkedin_url", 300)
        github_url = clean_form_text(request.form, "github_url", 300)

        form_data = {
            "full_name": full_name,
            "email": college_email,
            "personal_email": personal_email,
            "phone": phone,
            "student_id": student_id,
            "branch": branch,
            "year_of_study": year_of_study,
            "aws_experience": aws_experience,
            "skills": skills,
            "motivation": motivation,
            "linkedin_url": linkedin_url,
            "github_url": github_url,
        }

        errors = []
        if len(full_name) < 2:
            errors.append("Please enter your full name.")
        if not is_valid_email(college_email):
            errors.append("Please enter a valid college email address.")
        if not is_valid_email(personal_email):
            errors.append("Please enter a valid personal email address.")
        if branch not in BRANCH_CHOICES:
            errors.append("Please select your branch.")
        if year_of_study not in YEAR_CHOICES:
            errors.append("Please select your current academic year.")
        if len(student_id) < 4:
            errors.append("Please enter a valid Student ID / Enrollment Number.")
        if not is_valid_phone(phone):
            errors.append("Please enter a valid 10 to 15 digit contact number.")
        if aws_experience not in valid_experiences:
            aws_experience = "beginner"
        if not is_valid_url(linkedin_url):
            errors.append("LinkedIn URL must start with https:// or http://.")
        if not is_valid_url(github_url):
            errors.append("GitHub URL must start with https:// or http://.")

        if not errors:
            # Duplicate protection across normalized college email, personal email, and enrollment ID.
            existing_member = query_one(
                """
                SELECT id FROM members
                WHERE member_type = 'founding'
                  AND (
                      LOWER(TRIM(email)) = ?
                      OR (personal_email != '' AND LOWER(TRIM(personal_email)) = ?)
                      OR (student_id IS NOT NULL AND UPPER(REPLACE(TRIM(student_id), ' ', '')) = ?)
                  )
                LIMIT 1
                """,
                (college_email, personal_email, student_id),
            )
            existing_app = query_one(
                """
                SELECT id, application_code, status FROM founding_member_applications
                WHERE status IN ('pending', 'approved')
                  AND (
                      LOWER(TRIM(email)) = ?
                      OR (personal_email != '' AND LOWER(TRIM(personal_email)) = ?)
                      OR (UPPER(REPLACE(TRIM(student_id), ' ', '')) = ?)
                  )
                LIMIT 1
                """,
                (college_email, personal_email, student_id),
            )

            if existing_member:
                errors.append(
                    "A Founding Member record already exists with this email address or enrollment number."
                )
            elif existing_app:
                ref = existing_app["application_code"] or f"#{existing_app['id']}"
                if existing_app["status"] == "approved":
                    errors.append(
                        f"Application {ref} matching your email or enrollment number is already approved."
                    )
                else:
                    errors.append(
                        f"An application ({ref}) matching your email or enrollment number is already pending review."
                    )

        if errors:
            for err in errors:
                flash(err, "error")
        else:
            conn = get_db()
            cur = conn.execute(
                """
                INSERT INTO founding_member_applications
                    (full_name, email, personal_email, phone, student_id, branch, year_of_study,
                     aws_experience, skills, motivation, linkedin_url, github_url, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (
                    full_name,
                    college_email,
                    personal_email,
                    phone,
                    student_id,
                    branch,
                    year_of_study,
                    aws_experience,
                    skills,
                    motivation or "Applied as Founding Member.",
                    linkedin_url,
                    github_url,
                ),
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
                f"New Founding Member application {app_code} submitted by {full_name} ({branch}).",
                admin=None,
            )
            flash(
                f"Application {app_code} submitted successfully! Status is Pending until reviewed by an authorized administrator.",
                "success",
            )
            return redirect(url_for("membership.join", submitted=1, ref=app_code))

    submitted = request.args.get("submitted") == "1"
    submitted_ref = clean_form_text(request.args, "ref", 30)
    return render_template(
        "pages/join.html",
        applications_open=applications_open,
        google_form_url=google_form_url,
        branches=BRANCH_CHOICES,
        years=YEAR_CHOICES,
        experience_choices=EXPERIENCE_CHOICES,
        form_data=form_data,
        submitted=submitted,
        submitted_ref=submitted_ref,
    )
