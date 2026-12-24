"""
Authentication views for PyAglogen3D.
"""

import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .models import EmailVerificationToken
from .serializers import (
    AdminUserSerializer,
    ChangePasswordSerializer,
    EmailVerificationSerializer,
    LoginSerializer,
    RegisterSerializer,
    ResendVerificationSerializer,
    UserSerializer,
)

User = get_user_model()
logger = logging.getLogger(__name__)


# Shared failure copy for the verification email (registration + resend), used by
# both the non-delivering-backend gate and the delivery-exception path (#464).
VERIFICATION_EMAIL_FAILED_MESSAGE = (
    "Registration successful, but we could not send the verification email. "
    "Please try resending it shortly."
)
RESEND_FAILED_MESSAGE = (
    "We could not send the verification email. Please try again shortly."
)


class VerificationEmailDeliveryError(Exception):
    """Raised when a verification email could not be delivered."""

# #464: backends that accept a message and return success without sending
# anything. With EMAIL_DELIVERY_STRICT (production) a registration answered
# "sent" through one of these is the silent failure the issue was filed for.
_NON_DELIVERING_EMAIL_BACKENDS = (
    "console.EmailBackend",
    "locmem.EmailBackend",
    "filebased.EmailBackend",
    "dummy.EmailBackend",
)


def email_delivery_is_configured() -> bool:
    """Whether the configured email backend actually delivers mail (#464).

    ``console``/``locmem``/``filebased``/``dummy`` accept a message and
    return success without sending it. When ``EMAIL_DELIVERY_STRICT`` is on
    (production, #464) the callers must answer
    ``verification_email_status: "failed"`` instead of pretending it was sent.
    """
    if not getattr(settings, "EMAIL_DELIVERY_STRICT", False):
        return True
    backend = str(getattr(settings, "EMAIL_BACKEND", "")).strip()
    if not backend:
        return False
    return not backend.endswith(_NON_DELIVERING_EMAIL_BACKENDS)



def get_tokens_for_user(user) -> dict:
    """Generate JWT tokens for a user."""
    refresh = RefreshToken.for_user(user)
    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }


class RegisterView(generics.CreateAPIView):
    """
    Register a new user account.

    Sends verification email after registration.
    """

    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]

    def create(self, request: Request, *args, **kwargs) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        verification_email_sent = True
        message = "Registration successful. Please check your email to verify your account."

        if not email_delivery_is_configured():
            logger.warning(
                "Verification email not sent: EMAIL_BACKEND=%r does not deliver mail "
                "with EMAIL_DELIVERY_STRICT on (#464)",
                getattr(settings, "EMAIL_BACKEND", ""),
                extra={"user_id": str(user.id), "email": user.email},
            )
            verification_email_sent = False
            message = VERIFICATION_EMAIL_FAILED_MESSAGE
        else:
            try:
                self._send_verification_email(user)
            except VerificationEmailDeliveryError:
                verification_email_sent = False
                message = VERIFICATION_EMAIL_FAILED_MESSAGE

        tokens = get_tokens_for_user(user)
        return Response(
            {
                "user": UserSerializer(user).data,
                "tokens": tokens,
                "message": message,
                "verification_email_status": "sent" if verification_email_sent else "failed",
            },
            status=status.HTTP_201_CREATED,
        )

    def _send_verification_email(self, user) -> None:
        """Send email verification link to user."""
        # Create verification token
        token = secrets.token_urlsafe(32)
        EmailVerificationToken.objects.create(
            user=user,
            token=token,
            expires_at=timezone.now() + timedelta(hours=24),
        )

        # Build verification URL
        frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:3000")
        verify_url = f"{frontend_url}/auth/verify-email?token={token}"

        # Send email
        try:
            send_mail(
                subject="Verify your PyAglogen3D account",
                message=f"Click this link to verify your email: {verify_url}",
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=False,
            )
        except Exception as exc:
            logger.exception(
                "Failed to send verification email during registration",
                extra={"user_id": str(user.id), "email": user.email},
            )
            raise VerificationEmailDeliveryError from exc


class LoginView(APIView):
    """
    Authenticate user and return JWT tokens.
    """

    permission_classes = [AllowAny]
    serializer_class = LoginSerializer

    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = authenticate(
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )

        if not user:
            return Response(
                {"error": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active:
            return Response(
                {"error": "This account has been deactivated."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        tokens = get_tokens_for_user(user)
        return Response(
            {
                "user": UserSerializer(user).data,
                "tokens": tokens,
            }
        )


class LogoutAnonThrottle(AnonRateThrottle):  # type: ignore[misc]
    """Hygiene for an unauthenticated endpoint (#164).

    Guessing a JWT is computationally infeasible, so this is not a real
    defense — it keeps the endpoint from being hammerable the way any
    open endpoint should not be.
    """

    rate = "30/min"


class LogoutView(APIView):
    """
    Blacklist the refresh token to log out (#164: by possession).

    The endpoint used to require a valid ACCESS token to accept the
    revocation — but the access lives 15 minutes and the refresh 7 days,
    so there was a window in which the user had a practical session they
    COULD NOT revoke: the logout went out, the server answered 401, and
    the refresh stayed alive for whoever held it while the client had
    already wiped its credentials.

    Revocation by possession: whoever holds the refresh token has the
    authority to revoke it. Possession IS the authority model (the same
    one as revoking an API key by presenting the API key):

    - Without the token, nobody can revoke anything: a JWT cannot be
      guessed, so there is no vector against other sessions.
    - With the token, the holder already owns the session entirely —
      revoking it is the LEAST harmful thing they can do, and rotation's
      blacklisting detects reuse of a rotated token: revoking a stolen
      token HELPS the victim.

    The presented refresh is validated locally (signature + blacklist
    state), blacklisted when live, and the answer is honest —
    ``revoked: true/false`` — with an idempotent 200: an invalid,
    expired or already-blacklisted token satisfies the logout's own
    postcondition (your session does not work), there is nothing left
    to revoke, and no validity information leaks that the refresh
    endpoint does not already publish. The refresh endpoint is a
    complete validity oracle by design; this one adds nothing to it.
    """

    permission_classes = [AllowAny]
    throttle_classes = [LogoutAnonThrottle]
    # Round-1 row JD-A-001 (ledger aad7c1e8): possession travels in the
    # BODY, and no authenticator may run before it. DRF executes
    # perform_authentication() BEFORE check_permissions(), so with the
    # default JWTAuthentication still active, an EXPIRED access token in
    # the Authorization header (which the frontend always sends while it
    # has one in memory) raised 401 before this view body ever ran — the
    # issue's own laptop case, unfixed by AllowAny alone. No authenticator
    # on this endpoint: the refresh token in the body is the credential.
    authentication_classes: list[type] = []

    def post(self, request: Request) -> Response:
        refresh_token = request.data.get("refresh")
        revoked = False
        if refresh_token:
            try:
                # Constructing RefreshToken from an already-blacklisted
                # token RAISES TokenError inside the constructor (verify()
                # checks the blacklist), and an invalid or expired one
                # raises too — the except branch below is what answers the
                # double logout and the visitor cases, not a blacklist()
                # no-op (round-1 row JD-A-004).
                token: RefreshToken = RefreshToken(refresh_token)
                token.blacklist()
                revoked = True
            except TokenError:
                # Invalid, expired, or already blacklisted: the logout's
                # postcondition (this session does not work) already
                # holds. revoked stays false — the honest answer.
                pass
            except Exception:
                # Round-1 rows JD-A-005/JD-B-001: an infrastructure
                # failure inside token.blacklist() (DB down, constraint
                # error) leaves the token LIVE — answering 200 here would
                # silently reproduce the exact #164 harm this view exists
                # to remove. Log it and surface it: the client (whose
                # credentials were about to be wiped) must know the
                # revocation did not happen.
                logger.exception(
                    "Logout revocation failed for a presented refresh token"
                )
                return Response(
                    {"revoked": False, "detail": "Revocation failed"},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        return Response({"revoked": revoked})


class MeView(generics.RetrieveUpdateAPIView):
    """
    Get or update the current user's profile.
    """

    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


class ChangePasswordView(APIView):
    """
    Change the current user's password.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save()

        return Response({"message": "Password changed successfully."})


class VerifyEmailView(APIView):
    """
    Verify user's email address using token.
    """

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        serializer = EmailVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        token = serializer.validated_data["token"]

        try:
            verification = EmailVerificationToken.objects.get(token=token, used=False)
        except EmailVerificationToken.DoesNotExist:
            return Response(
                {"error": "Invalid or expired verification token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if timezone.now() > verification.expires_at:
            return Response(
                {"error": "Verification token has expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Mark user as verified
        user = verification.user
        user.email_verified = True
        user.save()

        # Mark token as used
        verification.used = True
        verification.save()

        return Response({"message": "Email verified successfully."})


class ResendVerificationView(APIView):
    """
    Resend verification email to user.
    """

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        serializer = ResendVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            # Don't reveal if email exists
            return Response(
                {
                    "message": "If this email exists, a verification link will be sent.",
                    "verification_email_status": "unknown",
                }
            )

        if user.email_verified:
            return Response(
                {
                    "message": "Email is already verified.",
                    "verification_email_status": "not_required",
                }
            )

        if not email_delivery_is_configured():
            logger.warning(
                "Verification email not sent on resend: EMAIL_BACKEND=%r does not "
                "deliver mail with EMAIL_DELIVERY_STRICT on (#464)",
                getattr(settings, "EMAIL_BACKEND", ""),
                extra={"user_id": str(user.id), "email": user.email},
            )
            return Response(
                {
                    "message": RESEND_FAILED_MESSAGE,
                    "verification_email_status": "failed",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # Invalidate old tokens
        EmailVerificationToken.objects.filter(user=user, used=False).update(used=True)

        # Create new token and send email
        token = secrets.token_urlsafe(32)
        EmailVerificationToken.objects.create(
            user=user,
            token=token,
            expires_at=timezone.now() + timedelta(hours=24),
        )

        frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:3000")
        verify_url = f"{frontend_url}/auth/verify-email?token={token}"

        try:
            send_mail(
                subject="Verify your PyAglogen3D account",
                message=f"Click this link to verify your email: {verify_url}",
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception(
                "Failed to send verification email during resend",
                extra={"user_id": str(user.id), "email": user.email},
            )
            return Response(
                {
                    "message": RESEND_FAILED_MESSAGE,
                    "verification_email_status": "failed",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {
                "message": "If this email exists, a verification link will be sent.",
                "verification_email_status": "sent",
            }
        )


class OAuthCallbackView(APIView):
    """
    Handle OAuth callback and return JWT tokens.

    After successful OAuth login, this endpoint generates JWT tokens
    and redirects to the frontend with tokens in URL parameters.
    """

    # Allow session auth so we can read the session created by allauth
    from rest_framework.authentication import SessionAuthentication
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request: Request) -> Response:
        """
        Called by frontend to get JWT tokens after OAuth redirect.
        The user should be authenticated via session from allauth.
        """
        from django.shortcuts import redirect
        from urllib.parse import urlencode

        user = request.user
        frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:3000")

        if not user.is_authenticated:
            # Redirect to login with error
            return redirect(f"{frontend_url}/auth/login?error=oauth_failed")

        # Generate JWT tokens
        tokens = get_tokens_for_user(user)

        # Redirect to frontend with tokens, in the URL **fragment** (#249).
        # A fragment is never sent to a server, so the tokens stop appearing in
        # access logs and in the `Referer` of any third-party resource loaded
        # before the redirect. The query string stays for non-secrets: see the
        # `?error=` redirect above.
        params = urlencode({
            "access": tokens["access"],
            "refresh": tokens["refresh"],
        })
        return redirect(f"{frontend_url}/auth/oauth-callback#{params}")


class AdminDashboardView(APIView):
    """
    Admin dashboard: list all users with their projects.

    Only accessible by staff/superuser.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """Get all users with project counts and details."""
        from django.db.models import Count

        # Check admin permission
        if not request.user.is_staff and not request.user.is_superuser:
            return Response(
                {"error": "Admin access required."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Get all users with project and simulation counts
        users = User.objects.annotate(
            project_count=Count("owned_projects", distinct=True),
            simulation_count=Count("owned_projects__simulations", distinct=True),
        ).order_by("-created_at")

        serializer = AdminUserSerializer(users, many=True)

        # Also include summary stats
        total_users = users.count()
        total_projects = sum(u.project_count for u in users)
        total_simulations = sum(u.simulation_count for u in users)

        return Response({
            "summary": {
                "total_users": total_users,
                "total_projects": total_projects,
                "total_simulations": total_simulations,
            },
            "users": serializer.data,
        })


class AdminUserDetailView(APIView):
    """
    Admin user management: get, update, delete individual users.

    Only accessible by staff/superuser.
    """

    permission_classes = [IsAuthenticated]

    def _check_admin(self, request: Request) -> Response | None:
        """Check if user is admin. Returns error response if not."""
        if not request.user.is_staff and not request.user.is_superuser:
            return Response(
                {"error": "Admin access required."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return None

    def _get_user(self, user_id: str) -> User | None:
        """Get user by ID."""
        try:
            return User.objects.get(id=user_id)
        except User.DoesNotExist:
            return None

    def get(self, request: Request, user_id: str) -> Response:
        """Get user details."""
        if error := self._check_admin(request):
            return error

        user = self._get_user(user_id)
        if not user:
            return Response(
                {"error": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = AdminUserSerializer(user)
        return Response(serializer.data)

    def patch(self, request: Request, user_id: str) -> Response:
        """
        Update user details.

        Allowed fields: first_name, last_name, is_staff, is_active,
        email_verified (boolean, #473) and has_ai_access (boolean, stored on
        the AIUserProfile).
        """
        if error := self._check_admin(request):
            return error

        user = self._get_user(user_id)
        if not user:
            return Response(
                {"error": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Boolean flags are validated before anything is written: Django's
        # BooleanField would coerce the string "false" to True at save time,
        # silently doing the opposite of what the caller asked (JD473-A-003).
        boolean_fields = ["is_staff", "is_active", "email_verified", "has_ai_access"]
        for field in boolean_fields:
            if field in request.data and not isinstance(request.data[field], bool):
                return Response(
                    {"error": f"{field} must be a boolean."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Prevent self-demotion from admin
        if user.id == request.user.id and "is_staff" in request.data:
            if not request.data["is_staff"]:
                return Response(
                    {"error": "Cannot remove your own admin privileges."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Update allowed fields on User model
        # email_verified is here so staff can unblock an account when the
        # verification email never arrives (#473). No extra self-account
        # guard: unlike is_staff, marking your own email verified cannot
        # lock you out of the panel.
        allowed_fields = ["first_name", "last_name", "is_staff", "is_active", "email_verified"]
        verified_before = user.email_verified
        for field in allowed_fields:
            if field in request.data:
                setattr(user, field, request.data[field])

        user.save()

        if user.email_verified != verified_before:
            logger.info(
                "Admin %s set email_verified=%s for user %s (#473)",
                request.user.email,
                user.email_verified,
                user.email,
                extra={"admin_id": str(request.user.id), "user_id": str(user.id)},
            )

        # Handle AI access separately via AIUserProfile
        if "has_ai_access" in request.data:
            from apps.ai_assistant.models import AIUserProfile

            has_ai_access = request.data["has_ai_access"]
            ai_profile, created = AIUserProfile.objects.get_or_create(user=user)

            if has_ai_access and not ai_profile.has_ai_access:
                # Granting access
                ai_profile.has_ai_access = True
                ai_profile.access_granted_by = request.user
                ai_profile.access_granted_at = timezone.now()
                ai_profile.save()
            elif not has_ai_access and ai_profile.has_ai_access:
                # Revoking access
                ai_profile.has_ai_access = False
                ai_profile.access_granted_by = None
                ai_profile.access_granted_at = None
                ai_profile.save()

        serializer = AdminUserSerializer(user)
        return Response(serializer.data)

    def delete(self, request: Request, user_id: str) -> Response:
        """Delete a user and all their data."""
        if error := self._check_admin(request):
            return error

        user = self._get_user(user_id)
        if not user:
            return Response(
                {"error": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Prevent self-deletion
        if user.id == request.user.id:
            return Response(
                {"error": "Cannot delete your own account."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Delete user (cascades to projects, simulations, etc.)
        email = user.email
        user.delete()

        return Response({
            "message": f"User {email} and all associated data deleted.",
        })
