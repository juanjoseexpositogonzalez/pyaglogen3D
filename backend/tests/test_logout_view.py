"""Logout revokes by possession (#164).

The logout endpoint required a VALID ACCESS TOKEN to accept the revocation
of the refresh token. The access token lives 15 minutes; the refresh, 7
days — a window in which the user has a practical session (the refresh
serves) but CANNOT revoke it: the logout went out, the server answered
401, and token.blacklist() never ran, while the client had already wiped
its credentials — the user believes they signed out, and the token stays
alive for up to seven days for whoever holds it.

The owner's decision (option A): revocation by possession — whoever holds
the refresh token has the authority to revoke it. The endpoint validates
the presented refresh (signature + blacklist state), blacklists it when
live, and answers honestly (revoked: true/false) with an idempotent 200:
an invalid, expired or already-blacklisted token satisfies the logout's
postcondition (your session does not work) — there is nothing to revoke
and nothing to leak. Throttled for hygiene.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

import pytest
from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response as DRFResponse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import User


def _make_user() -> User:
    return User.objects.create_user(
        email=f"t164-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _logout(client: APIClient, body: dict[str, Any]) -> DRFResponse:
    # The cast is for the stricter static checkers only: DRF's test client
    # returns the response the view built, and the annotation is the truth.
    return cast(
        DRFResponse, client.post(reverse("auth-logout"), body, format="json")
    )


@pytest.mark.django_db
class TestLogoutByPossession:
    def test_refresh_without_access_revokes(self) -> None:
        """The issue's own case: a live refresh token, NO access token —
        the 7-day window. The logout must revoke it."""
        user = _make_user()
        refresh = RefreshToken.for_user(user)
        client = APIClient()  # unauthenticated: no Authorization header at all

        response = _logout(client, {"refresh": str(refresh)})

        assert response.status_code == 200
        assert response.json()["revoked"] is True
        # The end-to-end measurement the issue set: the SAME token no
        # longer refreshes.
        refresh_client = APIClient()
        refresh_response = refresh_client.post(
            reverse("token-refresh"), {"refresh": str(refresh)}, format="json"
        )
        assert refresh_response.status_code == 401

    def test_refresh_with_access_still_revokes(self) -> None:
        """Today's working path unchanged: a valid access + its refresh."""
        user = _make_user()
        refresh = RefreshToken.for_user(user)
        access = str(refresh.access_token)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        response = _logout(client, {"refresh": str(refresh)})

        assert response.status_code == 200
        assert response.json()["revoked"] is True

    def test_garbage_token_is_idempotent_200(self) -> None:
        """An invalid token satisfies the postcondition (nothing to revoke):
        200, revoked false, no error surfaced, no session affected."""
        client = APIClient()

        response = _logout(client, {"refresh": "not-a-jwt"})

        assert response.status_code == 200
        assert response.json()["revoked"] is False

    def test_no_body_is_idempotent_200(self) -> None:
        """A visitor with no session logs out of nothing: 200, revoked false."""
        client = APIClient()

        response = _logout(client, {})

        assert response.status_code == 200
        assert response.json()["revoked"] is False

    def test_already_blacklisted_is_idempotent_200(self) -> None:
        """A double logout (or a second tab) finds nothing left to revoke."""
        user = _make_user()
        refresh = RefreshToken.for_user(user)
        refresh.blacklist()
        client = APIClient()

        response = _logout(client, {"refresh": str(refresh)})

        assert response.status_code == 200
        assert response.json()["revoked"] is False

    def test_another_users_token_is_untouched(self) -> None:
        """The refusal contract: a logout with one token never touches
        another session's tokens."""
        alice = _make_user()
        bob = _make_user()
        alice_refresh = RefreshToken.for_user(alice)
        bob_refresh = RefreshToken.for_user(bob)
        client = APIClient()

        response = _logout(client, {"refresh": str(alice_refresh)})

        assert response.status_code == 200
        # Bob's session is untouched.
        refresh_client = APIClient()
        bob_response = refresh_client.post(
            reverse("token-refresh"), {"refresh": str(bob_refresh)}, format="json"
        )
        assert bob_response.status_code == 200


@pytest.mark.django_db
class TestLogoutExpiredAccessHeader:
    """
    Round-1 row JD-A-001 (ledger aad7c1e8): the CRITICAL blind spot. The
    test settings replace DEFAULT_AUTHENTICATION_CLASSES with Session
    Authentication, so no witness in this suite ever runs the JWT
    authenticator that produced the production 401 — the frontend always
    sends an (expired) Bearer header while it has a token in memory, and
    DRF authenticates BEFORE it checks permissions. These witnesses force
    the production authenticator and pin the contract: the logout must
    succeed with an EXPIRED access token in the header, because
    possession travels in the body and the endpoint runs no authenticator.
    """

    @override_settings(
        REST_FRAMEWORK={
            "DEFAULT_AUTHENTICATION_CLASSES": [
                "rest_framework_simplejwt.authentication.JWTAuthentication",
            ],
        }
    )
    def test_expired_access_header_still_revokes(self) -> None:
        """The issue's own laptop case, end to end with the production
        authenticator active: an EXPIRED access in the header must not
        stop the revocation."""
        user = _make_user()
        # An EXPIRED access token: zero lifetime at issue time, so it is
        # expired the moment it exists — the exact artifact an expired
        # session produces.
        from datetime import timedelta

        from rest_framework_simplejwt.settings import api_settings

        original = api_settings.ACCESS_TOKEN_LIFETIME
        api_settings.ACCESS_TOKEN_LIFETIME = timedelta(seconds=0)
        try:
            refresh = RefreshToken.for_user(user)
            expired_access = str(refresh.access_token)
        finally:
            api_settings.ACCESS_TOKEN_LIFETIME = original
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {expired_access}")

        response = _logout(client, {"refresh": str(refresh)})

        assert response.status_code == 200
        assert response.json()["revoked"] is True
        refresh_client = APIClient()
        refresh_response = refresh_client.post(
            reverse("token-refresh"), {"refresh": str(refresh)}, format="json"
        )
        assert refresh_response.status_code == 401


@pytest.mark.django_db
class TestLogoutInfraFailureShape:
    """#426: the 503 answer is the contract the client consumes.

    The #424 wave made an infrastructure failure inside token.blacklist()
    answer 503 {"revoked": false} — but no client code read it: the frontend
    dropped the answer and wiped anyway, and the user saw a completed sign-out
    while the refresh token stayed live for up to seven days (#426, found by
    the release review of PR #425 as convergent JD-A-001/JD-B-001 of frozen
    ledger 3d93360a). These witnesses pin the SHAPE the client's honesty
    depends on: a 503 whose body says revoked:false, with the token still
    live afterwards — the exact harm the persistent login notice names.
    """

    def test_blacklist_infra_failure_answers_503_revoked_false(self) -> None:
        """A DB failure inside token.blacklist() must surface, not pass: the
        503 with {"revoked": false} is the honest answer the client reads."""
        user = _make_user()
        refresh = RefreshToken.for_user(user)
        client = APIClient()

        from unittest.mock import patch

        with patch(
            "apps.accounts.views.RefreshToken.blacklist",
            side_effect=Exception("relation \"blacklisted_token\" does not exist"),
        ):
            response = _logout(client, {"refresh": str(refresh)})

        assert response.status_code == 503
        body = response.json()
        assert body["revoked"] is False
        assert body["detail"] == "Revocation failed"

        # The harm the 503 exists to name: the token was NOT revoked, and it
        # still refreshes. The client will say exactly this on the login
        # screen — this witness keeps that sentence true.
        refresh_client = APIClient()
        refresh_response = refresh_client.post(
            reverse("token-refresh"), {"refresh": str(refresh)}, format="json"
        )
        assert refresh_response.status_code == 200
