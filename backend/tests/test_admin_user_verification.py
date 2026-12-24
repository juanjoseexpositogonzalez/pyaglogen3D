"""Admin panel can verify an account's email by hand (#473)."""

import logging
from typing import Any
from uuid import uuid4

import pytest

from apps.accounts.models import User


@pytest.fixture
def staff(db: Any) -> Any:
    return User.objects.create_user(
        email="staff-473@example.com",
        password="StrongPassword123!",
        is_staff=True,
        email_verified=True,
    )


@pytest.fixture
def target(db: Any) -> Any:
    return User.objects.create_user(
        email="unverified-473@example.com",
        password="StrongPassword123!",
        email_verified=False,
    )


class TestAdminVerifyEmailPatch:
    """PATCH /api/v1/auth/admin/users/<id>/ accepts email_verified from staff."""

    def test_staff_verifies_an_unverified_account(
        self, api_client: Any, staff: Any, target: Any, caplog: Any
    ) -> None:
        api_client.force_authenticate(user=staff)
        with caplog.at_level(logging.INFO):
            response = api_client.patch(
                f"/api/v1/auth/admin/users/{target.id}/",
                {"email_verified": True},
                format="json",
            )
        assert response.status_code == 200, response.data
        assert response.data["email_verified"] is True
        target.refresh_from_db()
        assert target.email_verified is True
        assert any(
            "set email_verified=True" in r.getMessage()
            and target.email in r.getMessage()
            and staff.email in r.getMessage()
            for r in caplog.records
        )

    def test_staff_unverifies_a_verified_account(
        self, api_client: Any, staff: Any, target: Any
    ) -> None:
        target.email_verified = True
        target.save(update_fields=["email_verified"])
        api_client.force_authenticate(user=staff)
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{target.id}/",
            {"email_verified": False},
            format="json",
        )
        assert response.status_code == 200, response.data
        assert response.data["email_verified"] is False
        target.refresh_from_db()
        assert target.email_verified is False

    def test_staff_verifies_own_account(
        self, api_client: Any, staff: Any, caplog: Any
    ) -> None:
        """No self-account guard: verifying yourself cannot lock you out."""
        staff.email_verified = False
        staff.save(update_fields=["email_verified"])
        api_client.force_authenticate(user=staff)
        with caplog.at_level(logging.INFO):
            response = api_client.patch(
                f"/api/v1/auth/admin/users/{staff.id}/",
                {"email_verified": True},
                format="json",
            )
        assert response.status_code == 200, response.data
        staff.refresh_from_db()
        assert staff.email_verified is True

    def test_patch_without_email_verified_leaves_it_untouched(
        self, api_client: Any, staff: Any, target: Any
    ) -> None:
        api_client.force_authenticate(user=staff)
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{target.id}/",
            {"first_name": "Renamed"},
            format="json",
        )
        assert response.status_code == 200, response.data
        target.refresh_from_db()
        assert target.first_name == "Renamed"
        assert target.email_verified is False

    def test_verifying_does_not_touch_the_other_flags(
        self, api_client: Any, staff: Any, target: Any
    ) -> None:
        api_client.force_authenticate(user=staff)
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{target.id}/",
            {"email_verified": True},
            format="json",
        )
        assert response.status_code == 200
        target.refresh_from_db()
        assert target.is_staff is False
        assert target.is_active is True

    def test_non_staff_cannot_verify(
        self, api_client: Any, target: Any, db: Any
    ) -> None:
        intruder = User.objects.create_user(
            email="intruder-473@example.com",
            password="StrongPassword123!",
        )
        api_client.force_authenticate(user=intruder)
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{target.id}/",
            {"email_verified": True},
            format="json",
        )
        assert response.status_code == 403, response.data
        target.refresh_from_db()
        assert target.email_verified is False

    def test_anonymous_cannot_verify(self, api_client: Any, target: Any) -> None:
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{target.id}/",
            {"email_verified": True},
            format="json",
        )
        # The test settings drop the authenticator's WWW-Authenticate header,
        # so DRF downgrades NotAuthenticated to 403 here (production JWT
        # answers 401). Pinned to this settings' concrete value rather than
        # accepting both (JD473-B-004).
        assert response.status_code == 403, response.data
        target.refresh_from_db()
        assert target.email_verified is False

    def test_non_boolean_flag_is_400_and_writes_nothing(
        self, api_client: Any, staff: Any, target: Any
    ) -> None:
        """A string "false" must not be coerced to True by BooleanField."""
        api_client.force_authenticate(user=staff)
        for payload in (
            {"email_verified": "false"},
            {"email_verified": None},
            {"is_staff": "yes"},
            {"has_ai_access": 1},
        ):
            response = api_client.patch(
                f"/api/v1/auth/admin/users/{target.id}/",
                payload,
                format="json",
            )
            assert response.status_code == 400, (payload, response.data)
        target.refresh_from_db()
        assert target.email_verified is False
        assert target.is_staff is False

    def test_fields_outside_the_allowlist_are_ignored(
        self, api_client: Any, staff: Any, target: Any
    ) -> None:
        """The allowlist is the mass-assignment defence (JD473-A-004)."""
        original_email = target.email
        original_password = target.password
        api_client.force_authenticate(user=staff)
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{target.id}/",
            {
                "is_superuser": True,
                "email": "attacker@example.com",
                "password": "hijacked",
                "email_verified": True,
            },
            format="json",
        )
        assert response.status_code == 200, response.data
        target.refresh_from_db()
        assert target.is_superuser is False
        assert target.email == original_email
        assert target.password == original_password
        assert target.email_verified is True

    def test_unknown_user_is_404(self, api_client: Any, staff: Any) -> None:
        api_client.force_authenticate(user=staff)
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{uuid4()}/",
            {"email_verified": True},
            format="json",
        )
        assert response.status_code == 404, response.data

    def test_self_demotion_guard_still_refuses(
        self, api_client: Any, staff: Any
    ) -> None:
        """The existing is_staff self-demotion guard is untouched."""
        api_client.force_authenticate(user=staff)
        response = api_client.patch(
            f"/api/v1/auth/admin/users/{staff.id}/",
            {"is_staff": False},
            format="json",
        )
        assert response.status_code == 400, response.data
        staff.refresh_from_db()
        assert staff.is_staff is True
