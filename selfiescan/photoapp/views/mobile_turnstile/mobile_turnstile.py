from django.conf import settings
from django.shortcuts import render


def mobile_turnstile(request):
    return render(
        request,
        "mobile_turnstile/mobile_turnstile.html",
        {
            "TURNSTILE_SITE_KEY": settings.TURNSTILE_SITE_KEY,
        },
    )