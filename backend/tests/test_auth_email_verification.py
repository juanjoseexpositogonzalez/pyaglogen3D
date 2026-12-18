"""Tests for email verification delivery responses."""

import logging
from datetime import timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.accounts.models import EmailVerificationToken

User = get_user_model()


class TestRegisterEmailVerification:
    """Tests for registration email delivery reporting."""

    def test_register_reports_sent_verification_email(
        self, api_client: Any, db: Any, mocker: Any, settings: Any
    ) -> None:
        settings.EMAIL_DELIVERY_STRICT = False
        settings.EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
        mock_send_mail = mocker.patch("apps.accounts.views.send_mail", return_value=1)

        response = api_client.post(
            "/api/v1/auth/register/",
            {
                "email": "new-user@example.com",
                "password": "StrongPassword123!",
                "password_confirm": "StrongPassword123!",
                "first_name": "New",
                "last_name": "User",
            },
            format="json",
        )

        assert response.status_code == 201, response.data
        assert response.data["verification_email_status"] == "sent"
        assert "Please check your email" in response.data["message"]
        assert mock_send_mail.called is True
        assert EmailVerificationToken.objects.filter(
            user__email="new-user@example.com"
        ).exists()

    def test_register_reports_failed_verification_email(
        self, api_client: Any, db: Any, mocker: Any, caplog: Any, settings: Any
    ) -> None:
        settings.EMAIL_DELIVERY_STRICT = False
        mocker.patch(
            "apps.accounts.views.send_mail",
            side_effect=RuntimeError("smtp unavailable"),
        )

        with caplog.at_level(logging.ERROR):
            response = api_client.post(
                "/api/v1/auth/register/",
                {
                    "email": "broken-mail@example.com",
                    "password": "StrongPassword123!",
                    "password_confirm": "StrongPassword123!",
                    "first_name": "Broken",
                    "last_name": "Mail",
                },
                format="json",
            )

        assert response.status_code == 201, response.data
        assert response.data["verification_email_status"] == "failed"
        assert "could not send the verification email" in response.data["message"]
        assert User.objects.filter(email="broken-mail@example.com").exists()
        assert "Failed to send verification email during registration" in caplog.text


class TestResendEmailVerification:
    """Tests for resend email delivery reporting."""

    def test_resend_reports_sent_verification_email(self, api_client, db, mocker):
        user = User.objects.create_user(
            email="pending@example.com",
            password="StrongPassword123!",
        )
        mock_send_mail = mocker.patch("apps.accounts.views.send_mail", return_value=1)

        response = api_client.post(
            "/api/v1/auth/resend-verification/",
            {"email": user.email},
            format="json",
        )

        assert response.status_code == 200, response.data
        assert response.data["verification_email_status"] == "sent"
        assert mock_send_mail.called is True
        assert EmailVerificationToken.objects.filter(user=user, used=False).count() == 1

    def test_resend_reports_failed_verification_email(
        self, api_client, db, mocker, caplog
    ):
        user = User.objects.create_user(
            email="resend-failure@example.com",
            password="StrongPassword123!",
        )
        mocker.patch(
            "apps.accounts.views.send_mail",
            side_effect=RuntimeError("smtp unavailable"),
        )

        with caplog.at_level(logging.ERROR):
            response = api_client.post(
                "/api/v1/auth/resend-verification/",
                {"email": user.email},
                format="json",
            )

        assert response.status_code == 503, response.data
        assert response.data["verification_email_status"] == "failed"
        assert "could not send the verification email" in response.data["message"]
        assert EmailVerificationToken.objects.filter(user=user, used=False).count() == 1
        assert "Failed to send verification email during resend" in caplog.text

    def test_resend_keeps_unknown_status_for_missing_email(self, api_client, db):
        response = api_client.post(
            "/api/v1/auth/resend-verification/",
            {"email": "missing@example.com"},
            format="json",
        )

        assert response.status_code == 200, response.data
        assert response.data["verification_email_status"] == "unknown"


class TestNonDeliveringBackendInProduction:
    """#464: a console/locmem backend must not report the mail as sent."""

    def test_register_fails_loud_when_backend_only_prints(
        self, api_client: Any, db: Any, mocker: Any, caplog: Any, settings: Any
    ) -> None:
        settings.EMAIL_DELIVERY_STRICT = True
        settings.EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
        mock_send_mail = mocker.patch("apps.accounts.views.send_mail", return_value=1)

        with caplog.at_level(logging.WARNING):
            response = api_client.post(
                "/api/v1/auth/register/",
                {
                    "email": "silent-fail@example.com",
                    "password": "StrongPassword123!",
                    "password_confirm": "StrongPassword123!",
                    "first_name": "Silent",
                    "last_name": "Fail",
                },
                format="json",
            )

        assert response.status_code == 201, response.data
        assert response.data["verification_email_status"] == "failed"
        assert "could not send the verification email" in response.data["message"]
        assert mock_send_mail.called is False
        assert (
            EmailVerificationToken.objects.filter(
                user__email="silent-fail@example.com"
            ).exists()
            is False
        )
        assert "does not deliver mail" in caplog.text

    def test_resend_fails_loud_when_backend_only_prints(
        self, api_client: Any, db: Any, mocker: Any, caplog: Any, settings: Any
    ) -> None:
        settings.EMAIL_DELIVERY_STRICT = True
        settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
        user = User.objects.create_user(
            email="resend-silent@example.com",
            password="StrongPassword123!",
        )
        token = EmailVerificationToken.objects.create(
            user=user,
            token="existing-token",
            expires_at=timezone.now() + timedelta(hours=24),
        )
        mock_send_mail = mocker.patch("apps.accounts.views.send_mail", return_value=1)

        with caplog.at_level(logging.WARNING):
            response = api_client.post(
                "/api/v1/auth/resend-verification/",
                {"email": user.email},
                format="json",
            )

        assert response.status_code == 503, response.data
        assert response.data["verification_email_status"] == "failed"
        assert "could not send the verification email" in response.data["message"]
        assert mock_send_mail.called is False
        # The existing token is NOT invalidated when nothing could be sent.
        token.refresh_from_db()
        assert token.used is False
        assert "does not deliver mail" in caplog.text

    def test_register_still_reports_sent_with_a_real_backend(
        self, api_client: Any, db: Any, mocker: Any, settings: Any
    ) -> None:
        settings.EMAIL_DELIVERY_STRICT = True
        settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
        mock_send_mail = mocker.patch("apps.accounts.views.send_mail", return_value=1)

        response = api_client.post(
            "/api/v1/auth/register/",
            {
                "email": "real-backend@example.com",
                "password": "StrongPassword123!",
                "password_confirm": "StrongPassword123!",
                "first_name": "Real",
                "last_name": "Backend",
            },
            format="json",
        )

        assert response.status_code == 201, response.data
        assert response.data["verification_email_status"] == "sent"
        assert mock_send_mail.called is True

    def test_resend_strict_with_smtp_stays_sent(
        self, api_client: Any, db: Any, mocker: Any, settings: Any
    ) -> None:
        settings.EMAIL_DELIVERY_STRICT = True
        settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
        user = User.objects.create_user(
            email="resend-smtp@example.com", password="StrongPassword123!"
        )
        mocker.patch("apps.accounts.views.send_mail", return_value=1)
        response = api_client.post(
            "/api/v1/auth/resend-verification/", {"email": user.email}, format="json"
        )
        assert response.status_code == 200, response.data
        assert response.data["verification_email_status"] == "sent"

    def test_resend_strict_with_verified_user_stays_not_required(
        self, api_client: Any, db: Any, settings: Any
    ) -> None:
        settings.EMAIL_DELIVERY_STRICT = True
        settings.EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
        user = User.objects.create_user(
            email="verified@example.com",
            password="StrongPassword123!",
            email_verified=True,
        )
        response = api_client.post(
            "/api/v1/auth/resend-verification/", {"email": user.email}, format="json"
        )
        assert response.status_code == 200, response.data
        assert response.data["verification_email_status"] == "not_required"
