"""Idempotently create reusable built-in templates (Evolvus 360 blue/white theme)."""

from sqlalchemy import select

from app.database.session import get_session_factory
from app.models.email import EmailTemplate

BLUE = "#2563EB"
GREEN = "#5BAA2D"
INK = "#0F172A"
MUTED = "#64748B"
BG = "#F3F6FC"
BORDER = "#E2E8F0"
FONT = "'Poppins','Segoe UI',Helvetica,Arial,sans-serif"


def _button(label: str, url_var: str) -> str:
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'style="margin:24px 0;"><tr><td align="center" bgcolor="' + BLUE + '" '
        'style="border-radius:8px;">'
        '<a href="' + url_var + '" target="_blank" style="display:inline-block;'
        "padding:13px 30px;font-family:" + FONT + ";font-size:15px;font-weight:600;"
        'color:#FFFFFF;text-decoration:none;border-radius:8px;">'
        + label
        + "</a></td></tr></table>"
    )


def _fallback_link(url_var: str) -> str:
    return (
        '<p style="margin:0;font-size:12px;line-height:18px;color:' + MUTED + ';">'
        "If the button doesn't work, copy and paste this link into your browser:<br>"
        '<a href="' + url_var + '" style="color:' + BLUE + ';word-break:break-all;">'
        + url_var
        + "</a></p>"
    )


def _p(text: str) -> str:
    return (
        '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;">'
        + text
        + "</p>"
    )


def _h1(text: str) -> str:
    return (
        '<h1 style="margin:0 0 16px;font-size:22px;line-height:30px;'
        "font-weight:600;color:" + INK + ';">' + text + "</h1>"
    )


def _note(text: str) -> str:
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" style="margin:8px 0 18px;"><tr><td style="background:#EFF6FF;'
        "border-left:4px solid " + BLUE + ";border-radius:6px;padding:12px 16px;"
        "font-size:13px;line-height:20px;color:#1E3A8A;font-family:" + FONT + ';">'
        + text
        + "</td></tr></table>"
    )


def _layout(preheader: str, content: str) -> str:
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Evolvus 360</title></head>"
        '<body style="margin:0;padding:0;background:' + BG + ';">'
        '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
        + preheader
        + "</div>"
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" bgcolor="' + BG + '"><tr><td align="center" '
        'style="padding:32px 12px;">'
        '<table role="presentation" width="560" cellpadding="0" cellspacing="0" '
        'border="0" style="width:100%;max-width:560px;background:#FFFFFF;'
        "border:1px solid " + BORDER + ";border-top:4px solid " + BLUE + ";"
        'border-radius:12px;">'
        # header
        '<tr><td style="padding:26px 36px 18px;border-bottom:1px solid ' + BORDER + ';'
        "font-family:" + FONT + ';font-size:24px;font-weight:600;color:' + INK + ';">'
        'evolvus <span style="color:' + GREEN + ';">360</span></td></tr>'
        # body
        '<tr><td style="padding:30px 36px 20px;font-family:' + FONT + ';">'
        + content
        + "</td></tr>"
        # footer
        '<tr><td style="padding:18px 36px 26px;border-top:1px solid ' + BORDER + ";"
        "background:#F8FAFC;border-radius:0 0 12px 12px;font-family:" + FONT + ";"
        "font-size:12px;line-height:18px;color:" + MUTED + ';">'
        "This is an automated message from Evolvus 360. Please do not reply to "
        "this email.<br>&copy; Evolvus 360. All rights reserved."
        "</td></tr></table></td></tr></table></body></html>"
    )


INVITATION_HTML = _layout(
    "Action required: complete your Evolvus 360 profile.",
    _h1("Complete your profile")
    + _p("Dear $employee_name,")
    + _p(
        "Welcome to Evolvus 360. Your account has been created, and you have "
        "been invited to complete your employee profile."
    )
    + _p(
        "Please use the secure button below to submit your personal and "
        "professional details."
    )
    + _button("Complete your profile", "$invitation_link")
    + _note(
        "For security reasons, this link will expire in "
        "<strong>$expiry_hours hours</strong>. If it expires, please contact "
        "your HR team to request a new invitation."
    )
    + _fallback_link("$invitation_link")
    + '<p style="margin:18px 0 0;font-size:13px;line-height:20px;color:' + MUTED + ';">'
    "If you were not expecting this email, please notify your HR administrator.</p>",
)

PASSWORD_RESET_HTML = _layout(
    "Reset your Evolvus 360 password.",
    _h1("Reset your password")
    + _p("Hello,")
    + _p(
        "We received a request to reset the password for your Evolvus 360 "
        "account. Please use the secure button below to set a new password."
    )
    + _button("Reset password", "$reset_link")
    + _note(
        "This link can be used only once. If you did not request a password "
        "reset, no action is needed and your password will remain unchanged. "
        "If you are concerned about your account security, please contact your "
        "system administrator."
    )
    + _fallback_link("$reset_link"),
)

WELCOME_HTML = _layout(
    "Welcome to $company_name.",
    _h1("Welcome to $company_name")
    + _p("Dear $employee_name,")
    + _p(
        "Welcome to <strong>$company_name</strong>. We are pleased to have you "
        "on board."
    )
    + _p(
        "Your Evolvus 360 account is now active, and you can sign in to access "
        "your workspace. If you need any assistance getting started, please "
        "reach out to your HR team."
    )
    + _p("We wish you a great start and a successful journey with us."),
)

PROFILE_SUBMITTED_HTML = _layout(
    "A new employee profile is waiting for your review.",
    _h1("Profile submitted for review")
    + _p("Hello,")
    + _p(
        "<strong>$employee_name</strong> has completed and submitted their "
        "employee profile."
    )
    + _p(
        "Please review the submitted details in the Approval Hub and approve "
        "the profile or request changes at your earliest convenience."
    )
    + _note("Action required: review and approve, or request changes."),
)



PROFILE_APPROVED_HTML = _layout(
    "Your Evolvus 360 employee account is approved!",
    _h1("Your Evolvus 360 employee account is approved!")
    + _p("Hello $employee_name,")
    + _p(
        "Your profile has been approved and your Evolvus 360 account is "
        "ready. Use the credentials below to sign in and set your "
        "permanent password."
    )

    # Login ID and Temporary Password
    + '<table role="presentation" width="100%" cellpadding="0" '
    'cellspacing="0" border="0" style="margin:18px 0;">'

    # Login ID
    + '<tr><td style="padding:12px 14px;background:#F8FAFC;'
    'border:1px solid ' + BORDER + ';border-radius:8px;'
    'font-family:' + FONT + ';">'
    '<div style="font-size:10px;font-weight:600;letter-spacing:1px;'
    'color:' + MUTED + ';margin-bottom:8px;">LOGIN ID</div>'
    '<div style="font-size:13px;color:' + INK + ';'
    'word-break:break-all;">$employee_email</div>'
    '</td></tr>'

    + '<tr><td height="12" style="font-size:0;line-height:0;">&nbsp;</td></tr>'

    # Temporary Password
    + '<tr><td style="padding:12px 14px;background:#F8FAFC;'
    'border:1px solid ' + BORDER + ';border-radius:8px;'
    'font-family:' + FONT + ';">'
    '<div style="font-size:10px;font-weight:600;letter-spacing:1px;'
    'color:' + MUTED + ';margin-bottom:8px;">TEMPORARY PASSWORD</div>'
    '<div style="font-size:13px;color:' + INK + ';'
    'word-break:break-all;">$temporary_password</div>'
    '</td></tr>'
    '</table>'

    + _p(
        '<span style="font-size:12px;color:' + MUTED + ';">'
        'Please copy or select the password carefully to avoid '
        'extra spaces.</span>'
    )

    # Direct Login URL
    + _p(
        '<strong style="font-size:13px;color:' + INK + ';">'
        'Direct Link:</strong><br>'
        '<a href="$login_url" target="_blank" '
        'style="color:' + BLUE + ';font-size:13px;'
        'word-break:break-all;">$login_url</a>'
    )

    # Important Notice
    + _note(
        '<strong>Sign in within 24 hours</strong> and change your '
        'temporary password before using your account.'
    )

    # Login Button
    + _button("Sign in to Evolvus360", "$login_url")

    + _p(
        "Thanks,<br>"
        "<strong style='color:" + BLUE + ";'>Evolvus Team</strong>"
    ),
)


PROFILE_REJECTED_HTML = _layout(
    "Your Evolvus 360 onboarding request requires corrections.",
    _h1("Onboarding Request Requires Corrections")
    + _p("Hello $employee_name,")
    + _p(
        "Your onboarding request has been reviewed by the HR team. "
        "Unfortunately, your profile could not be approved at this time."
    )
    + _p(
        "Please review the feedback provided below, make the necessary "
        "corrections to your employee profile, and resubmit it for HR review."
    )
    # Rejection Reason
    + _note(
        "<strong>Reason for Rejection:</strong><br><br>"
        "$rejection_reason"
    )
  
    # Resubmission Button
    + _button("Update Your Profile", "$invitation_link")
    + _fallback_link("$invitation_link")
    + _p(
        "If you need any assistance or clarification regarding the "
        "requested corrections, please contact your HR team."
    )
    + _p(
        "Best Regards,<br>"
        "<strong>Evolvus 360 HR Team</strong>"
    ),
)



GENERAL_HTML = _layout(
    "$subject_line",
    _h1("$subject_line")
    + _p("Hello,")
    + '<p style="margin:0 0 14px;font-size:15px;line-height:24px;color:#334155;'
    'white-space:pre-line;">$message_text</p>',
)

LEAVE_REQUEST_MANAGER_HTML = _layout(
    "A leave request from $employee_name is waiting for your review.",
    _h1("Leave request submitted")
    + _p("Hello $manager_name,")
    + _p("$employee_name ($employee_id) has submitted a leave request for your review.")
    + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:18px 0;border:1px solid ' + BORDER + ';border-radius:8px;">'
    + '<tr><td style="padding:14px 16px;font-size:14px;line-height:22px;color:#334155;font-family:' + FONT + ';">'
    + '<strong>Project:</strong> $project_name<br>'
    + '<strong>Leave type:</strong> $leave_type<br>'
    + '<strong>Dates:</strong> $from_date to $to_date<br>'
    + '<strong>Duration:</strong> $days day(s)<br>'
    + '<strong>Reason:</strong> $leave_reason'
    + '</td></tr></table>'
    + _note("Please review this request in the Evolvus 360 Approval Hub."),
)

LEAVE_REQUEST_REJECTED_HTML = _layout(
    "Your leave request was not approved.",
    _h1("Your leave request was rejected")
    + _p("Hello $employee_name,")
    + _p("$manager_name has rejected your leave request. Please contact your manager if you need more information.")
    + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:18px 0;border:1px solid ' + BORDER + ';border-radius:8px;">'
    + '<tr><td style="padding:14px 16px;font-size:14px;line-height:22px;color:#334155;font-family:' + FONT + ';">'
    + '<strong>Employee ID:</strong> $employee_id<br>'
    + '<strong>Project:</strong> $project_name<br>'
    + '<strong>Leave type:</strong> $leave_type<br>'
    + '<strong>Dates:</strong> $from_date to $to_date<br>'
    + '<strong>Duration:</strong> $days day(s)'
    + '</td></tr></table>'
    + _note("This is an automated update about your leave request."),
)

NOTICE_BOARD_PUBLISHED_HTML = _layout(
    "New Notice – $notice_title",
    _h1("$notice_title")
    + _p("Dear $recipient_name,")
    + _p("A new notice has been published on Evolvus 360.")
    + '<div style="margin:14px 0 18px;padding:16px 18px;background:#F8FAFC;'
    'border:1px solid ' + BORDER + ';border-radius:8px;font-size:14px;'
    'line-height:22px;color:#334155;white-space:pre-line;">$notice_message</div>'
    + _note(
        "<strong>Published By:</strong> $published_by<br>"
        "<strong>Published On:</strong> $published_at<br>"
        "<strong>Attachments:</strong> $attachment_list"
    )
    + _p(
        "Please log in to Evolvus 360 to view the complete notice and its "
        "attachments."
    )
    + _button("View Notice", "$notice_url")
    + _fallback_link("$notice_url")
    + _p("Regards,<br><strong>$company_name</strong>"),
)

DEFAULT_TEMPLATES = (
    {
        "template_key": "LEAVE_REQUEST_MANAGER",
        "name": "Leave request submitted to manager",
        "subject": "Leave Request: $employee_name ($employee_id)",
        "body_text": (
            "Hello $manager_name,\n\n"
            "$employee_name ($employee_id) has submitted a leave request for your review.\n\n"
            "Project: $project_name\nLeave type: $leave_type\n"
            "Dates: $from_date to $to_date\nDuration: $days day(s)\n"
            "Reason: $leave_reason\n\n"
            "Please review this request in the Evolvus 360 Approval Hub.\n\n"
            "Regards,\nEvolvus 360 Team"
        ),
        "body_html": LEAVE_REQUEST_MANAGER_HTML,
        "description": "Notifies assigned project and reporting managers about a submitted leave request.",
        "required_variables": ["manager_name", "employee_name", "employee_id", "project_name", "leave_type", "from_date", "to_date", "days", "leave_reason"],
    },
    {
        "template_key": "LEAVE_REQUEST_REJECTED",
        "name": "Leave request rejected",
        "subject": "Update on your leave request",
        "body_text": (
            "Hello $employee_name,\n\n"
            "$manager_name has rejected your leave request.\n\n"
            "Employee ID: $employee_id\nProject: $project_name\n"
            "Leave type: $leave_type\nDates: $from_date to $to_date\n"
            "Duration: $days day(s)\n\n"
            "Please contact your manager if you need more information.\n\n"
            "Regards,\nEvolvus 360 Team"
        ),
        "body_html": LEAVE_REQUEST_REJECTED_HTML,
        "description": "Notifies an employee when their leave request is rejected.",
        "required_variables": ["employee_name", "manager_name", "employee_id", "project_name", "leave_type", "from_date", "to_date", "days"],
    },
    {
        "template_key": "EMPLOYEE_INVITATION",
        "name": "Employee invitation",
        "subject": "Action required: Complete your Evolvus 360 profile",
        "body_text": (
            "Dear $employee_name,\n\n"
            "Welcome to Evolvus 360. Your account has been created, and you "
            "have been invited to complete your employee profile.\n\n"
            "Please use the secure link below to submit your personal and "
            "professional details:\n\n$invitation_link\n\n"
            "For security reasons, this link will expire in $expiry_hours "
            "hours. If it expires, please contact your HR team to request a "
            "new invitation.\n\n"
            "If you were not expecting this email, please notify your HR "
            "administrator.\n\n"
            "Regards,\nEvolvus 360 Team"
        ),
        "body_html": INVITATION_HTML,
        "description": "Invitation link for employee onboarding.",
        "required_variables": [
            "employee_name",
            "invitation_link",
            "expiry_hours",
        ],
    },
    {
        "template_key": "PASSWORD_RESET",
        "name": "Password reset",
        "subject": "Reset your Evolvus 360 password",
        "body_text": (
            "Hello,\n\n"
            "We received a request to reset the password for your Evolvus 360 "
            "account.\n\n"
            "Please use the secure link below to set a new password:\n\n"
            "$reset_link\n\n"
            "This link can be used only once. If you did not request a "
            "password reset, no action is needed and your password will remain "
            "unchanged. If you are concerned about your account security, "
            "please contact your system administrator.\n\n"
            "Regards,\nEvolvus 360 Team"
        ),
        "body_html": PASSWORD_RESET_HTML,
        "description": "Single-use password reset email.",
        "required_variables": ["reset_link"],
    },
    {
        "template_key": "WELCOME_EMAIL",
        "name": "Welcome",
        "subject": "Welcome to $company_name, $employee_name",
        "body_text": (
            "Dear $employee_name,\n\n"
            "Welcome to $company_name. We are pleased to have you on board.\n\n"
            "Your Evolvus 360 account is now active, and you can sign in to "
            "access your workspace. If you need any assistance getting "
            "started, please reach out to your HR team.\n\n"
            "We wish you a great start and a successful journey with us.\n\n"
            "Regards,\n$company_name Team"
        ),
        "body_html": WELCOME_HTML,
        "description": "Welcome email for newly onboarded employees.",
        "required_variables": ["employee_name", "company_name"],
    },
    {
        "template_key": "EMPLOYEE_PROFILE_SUBMITTED",
        "name": "Employee profile submitted",
        "subject": "Profile submitted for review: $employee_name",
        "body_text": (
            "Hello,\n\n"
            "$employee_name has completed and submitted their employee "
            "profile.\n\n"
            "Please review the submitted details in the Approval Hub and "
            "approve the profile or request changes at your earliest "
            "convenience.\n\n"
            "Regards,\nEvolvus 360 Team"
        ),
        "body_html": PROFILE_SUBMITTED_HTML,
        "description": "HR notification when employee onboarding is submitted.",
        "required_variables": ["employee_name"],
    },
   
{
    "template_key": "EMPLOYEE_PROFILE_APPROVED",
    "name": "Employee profile approved",
    "subject": "Your Evolvus 360 Employee Account Has Been Approved",
    "body_text": (
        "Hello $employee_name,\n\n"
        "We are pleased to inform you that your onboarding request "
        "has been successfully approved by the HR team.\n\n"
        "Your Evolvus 360 employee account is now active.\n\n"
        "Login Details:\n"
        "Login ID: $employee_email\n"
        "Temporary Password: $temporary_password\n"
        "Login URL: $login_url\n\n"
        "Please sign in within 24 hours using your temporary "
        "password and change your password immediately after "
        "your first login.\n\n"
        "Welcome to Evolvus 360!\n\n"
        "Best Regards,\n"
        "Evolvus 360 Team"
    ),
    "body_html": PROFILE_APPROVED_HTML,
    "description": "Employee account approval notification with login credentials.",
    "required_variables": [
    "employee_name",
    "employee_email",
    "temporary_password",
    "login_url",
],
},

   
{
    "template_key": "EMPLOYEE_PROFILE_REJECTED",
    "name": "Employee profile rejected",
    "subject": "Action Required: Corrections Needed in Your Evolvus 360 Profile",
    "body_text": (
        "Hello $employee_name,\n\n"
        "Your onboarding request has been reviewed by the HR team. "
        "Unfortunately, your profile could not be approved at this time.\n\n"
        "Reason for Rejection:\n"
        "$rejection_reason\n\n"
        "Please review the feedback, make the necessary corrections, "
        "and resubmit your profile using your active onboarding link:\n\n"
        "$invitation_link\n\n"
        "If you need assistance, please contact your HR team.\n\n"
        "Best Regards,\n"
        "Evolvus 360 HR Team"
    ),
    "body_html": PROFILE_REJECTED_HTML,
    "description": "Employee onboarding rejection notification with correction reason and profile resubmission link.",
    "required_variables": [
        "employee_name",
        "rejection_reason",
        "invitation_link",
    ],
},

    {
        "template_key": "GENERAL_NOTIFICATION",
        "name": "General notification",
        "subject": "$subject_line",
        "body_text": "Hello,\n\n$message_text\n\nRegards,\nEvolvus 360 Team",
        "body_html": GENERAL_HTML,
        "description": "Generic text-only internal notification.",
        "required_variables": ["subject_line", "message_text"],
        "allow_custom_subject": True,
    },
    {
        "template_key": "NOTICE_BOARD_PUBLISHED",
        "name": "Notice board published",
        "subject": "New Notice – $notice_title",
        "body_text": (
            "Dear $recipient_name,\n\n"
            "A new notice has been published on Evolvus 360.\n\n"
            "Notice Title: $notice_title\n\n"
            "$notice_message\n\n"
            "Published By: $published_by\n"
            "Published On: $published_at\n"
            "Attachments: $attachment_list\n\n"
            "Please log in to Evolvus 360 to view the complete notice and its attachments.\n\n"
            "View Notice: $notice_url\n\n"
            "Regards,\n$company_name"
        ),
        "body_html": NOTICE_BOARD_PUBLISHED_HTML,
        "description": "Notification sent when an HR or Admin notice is published.",
        "required_variables": [
            "recipient_name",
            "notice_title",
            "notice_message",
            "published_by",
            "published_at",
            "company_name",
            "notice_url",
            "attachment_list",
        ],
        "allow_custom_subject": True,
    },
)


def seed_missing_defaults() -> int:
    """Insert any missing built-in email templates without overwriting customized ones."""
    from sqlalchemy import inspect

    with get_session_factory()() as db:
        if not inspect(db.connection()).has_table("email_templates"):
            return 0
        existing_keys = set(db.scalars(select(EmailTemplate.template_key)).all())
        inserted = 0
        try:
            for data in DEFAULT_TEMPLATES:
                if data["template_key"] not in existing_keys:
                    db.add(EmailTemplate(**data))
                    inserted += 1
            if inserted:
                db.commit()
        except BaseException:
            db.rollback()
            raise
    return inserted


def main() -> int:
    with get_session_factory()() as db:
        try:
            for data in DEFAULT_TEMPLATES:
                existing = db.scalar(
                    select(EmailTemplate).where(
                        EmailTemplate.template_key == data["template_key"]
                    )
                )
                if existing is None:
                    db.add(EmailTemplate(**data))
                else:
                    # update ALL built-ins so the new design reaches existing DBs
                    for field, value in data.items():
                        setattr(existing, field, value)
            db.commit()
        except BaseException:
            db.rollback()
            raise
    print(f"Seeded or confirmed {len(DEFAULT_TEMPLATES)} templates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
