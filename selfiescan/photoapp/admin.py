from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import path
from django.utils.html import strip_tags

from .models import Event, Payment, Photo, Subscription
from .tasks import process_event_photos
from .utils.photo_processing_monitor import get_unprocessed_photo_groups


def send_bulk_email(subject, message, recipients, from_email=None):
    valid_recipients = []

    for recipient in recipients or []:
        if not recipient:
            continue

        try:
            validate_email(recipient)
            valid_recipients.append(recipient)
        except ValidationError:
            continue

    if not valid_recipients:
        return 0

    html_content = render_to_string(
        "emails/bulk_email.html",
        {
            "subject": subject,
            "message": message,
        },
    )

    text_content = strip_tags(html_content)

    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=from_email or settings.DEFAULT_FROM_EMAIL,
        to=valid_recipients,
    )

    email.attach_alternative(html_content, "text/html")
    email.send(fail_silently=False)

    return len(valid_recipients)


class BulkEmailForm(forms.Form):
    
    recipient_scope = forms.ChoiceField(
    label="Recipients",
    choices=[
    ("active", "Active users with email"),
    ("all", "All users with email"),
    ],
    initial="active",
    required=False,
    )


    send_test_email = forms.BooleanField(
        required=False,
        label="Send only test email",
    )

    test_email = forms.EmailField(
        required=False,
        label="Test email address",
        help_text="If provided, email will be sent only to this address.",
    )

    subject = forms.CharField(
        max_length=255,
        required=True,
    )

    message = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 8}),
        required=True,
    )

    from_email = forms.EmailField(
        required=False,
        initial=settings.DEFAULT_FROM_EMAIL,
    )

    def clean(self):
        cleaned_data = super().clean()

        send_test_email = cleaned_data.get("send_test_email")
        test_email = cleaned_data.get("test_email")

        if send_test_email and not test_email:
            raise forms.ValidationError(
                "Please provide a test email address."
            )

        return cleaned_data



@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("name", "photographer", "date", "event_id", "branding_enabled")
    list_filter = ("photographer", "date")
    search_fields = ("name", "photographer__username")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        "photographer",
        "subscription_type",
        "end_date",
        "unsubscribed",
        "last_notified",
    )
    list_filter = ("subscription_type", "unsubscribed")
    search_fields = ("photographer__username",)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("photographer", "amount", "payment_id", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("photographer__username", "payment_id")


class PhotoProcessingAdmin(admin.ModelAdmin):
    change_list_template = "admin/photo_processing_monitor.html"

    def get_urls(self):
        urls = super().get_urls()

        custom = [
            path(
                "rerun/<int:event_id>/",
                self.admin_site.admin_view(self.rerun_processing),
                name="rerun_processing",
            ),
        ]

        return custom + urls

    def changelist_view(self, request, extra_context=None):
        extra = extra_context or {}
        extra["groups"] = get_unprocessed_photo_groups()
        return super().changelist_view(request, extra)

    def rerun_processing(self, request, event_id):
        process_event_photos.delay(event_id)
        messages.success(request, "Processing re-triggered successfully!")
        return redirect("admin:photoapp_photo_changelist")


admin.site.register(Photo, PhotoProcessingAdmin)


class CustomUserAdmin(UserAdmin):
    list_display = ("id", "username", "email", "is_staff", "is_active")
    search_fields = ("id", "username", "email")
    change_list_template = "admin/auth/user/change_list.html"

    def get_urls(self):
        urls = super().get_urls()

        custom_urls = [
            path(
                "send-email/",
                self.admin_site.admin_view(self.send_email_view),
                name="auth_user_send_bulk_email",
            ),
        ]

        return custom_urls + urls

    def send_email_view(self, request):
        if request.method == "POST":
            form = BulkEmailForm(request.POST)

            if form.is_valid():
                scope = form.cleaned_data["recipient_scope"]
                send_test_email = form.cleaned_data.get("send_test_email")
                test_email = form.cleaned_data.get("test_email")

                if send_test_email:
                    recipients = [test_email]
                else:
                    users = (
                        User.objects.filter(is_active=True)
                        if scope == "active"
                        else User.objects.all()
                    )

                    recipients = list(
                        users.exclude(email__isnull=True)
                        .exclude(email="")
                        .values_list("email", flat=True)
                        .distinct()
                    )

                sent_count = send_bulk_email(
                    form.cleaned_data["subject"],
                    form.cleaned_data["message"],
                    recipients,
                    form.cleaned_data.get("from_email"),
                )

                if sent_count:
                    if send_test_email:
                        messages.success(
                            request,
                            f"Test email sent successfully to {test_email}.",
                        )
                    else:
                        messages.success(
                            request,
                            f"Email sent to {sent_count} user(s).",
                        )
                else:
                    messages.error(
                        request,
                        "No valid email recipients were found.",
                    )

                return redirect("admin:auth_user_changelist")
        else:
            form = BulkEmailForm()

        context = self.admin_site.each_context(request)

        context.update(
            {
                "title": "Send email to users",
                "form": form,
                "opts": self.model._meta,
            }
        )

        return render(
            request,
            "admin/auth/user/send_email.html",
            context,
        )



admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)
