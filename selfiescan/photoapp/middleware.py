
import json
from io import BytesIO

import requests
from django.conf import settings
from django.http import JsonResponse


class MobileSignupTurnstileMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def _error(self, message, status=400):
        return JsonResponse(
            {
                "status": status,
                "errors": [
                    {
                        "message": message,
                        "code": "turnstile_failed",
                        "param": "turnstile_token",
                    }
                ],
            },
            status=status,
        )
    print(">>> MobileSignupTurnstileMiddleware EXECUTED")
    def __call__(self, request):

        signup_path = "/_allauth/app/v1/auth/signup"

        if (
            request.method != "POST"
            or request.path.rstrip("/") != signup_path
        ):
            return self.get_response(request)

        # Read the Flutter signup request.
        try:
            payload = json.loads(request.body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self._error("Invalid signup request.")

        if not isinstance(payload, dict):
            return self._error("Invalid signup request.")

        # Extract the Turnstile token.
        token = payload.pop("turnstile_token", None)

        if not isinstance(token, str) or not token.strip():
            return self._error(
                "Please complete the security verification."
            )

        # Verify the token directly with Cloudflare.
        try:
            print(">>> Calling Cloudflare Siteverify")
            response = requests.post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={
                    "secret": settings.TURNSTILE_SECRET_KEY,
                    "response": token.strip(),
                },
                timeout=10,
            )

            response.raise_for_status()
            result = response.json()
            print(">>> Cloudflare Siteverify response:", result)

        except (requests.RequestException, ValueError):
            return self._error(
                "Security verification is temporarily unavailable. Please try again.",
                status=503,
            )

        # Validate success, hostname and action.
        allowed_hostnames = set(
            settings.TURNSTILE_ALLOWED_HOSTNAMES
        )

        if settings.DEBUG:
            allowed_hostnames.update({
                "127.0.0.1",
                "localhost",
            })

        if (
            not result.get("success")
            or result.get("hostname") not in allowed_hostnames
            or result.get("action") != "mobile_signup"
        ):
            return self._error(
                "Security verification failed. Please try again."
            )

        # Remove the Turnstile token before passing the request
        # to django-allauth.
        new_body = json.dumps(payload).encode("utf-8")

        request._body = new_body
        request._stream = BytesIO(new_body)
        request.META["CONTENT_LENGTH"] = str(len(new_body))

        return self.get_response(request)
