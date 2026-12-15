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
import uuid
import boto3
from botocore.exceptions import ClientError
from django.http import HttpResponseForbidden
from .models import Event, Payment, Photo, Subscription
from .tasks import process_event_photos
from .utils.photo_processing_monitor import get_unprocessed_photo_groups
import logging

logger = logging.getLogger(__name__)

rekognition = boto3.client(
    "rekognition",
    region_name="ap-south-1",
    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
)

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
    list_display = (
        "name",
        "photographer",
        "date",
        "event_id",
        "branding_enabled",
    )
    list_filter = ("photographer", "date")
    search_fields = ("name", "photographer__username")
    change_list_template = "admin/photoapp/event/change_list.html"

    def get_urls(self):
        urls = super().get_urls()

        custom_urls = [
            path(
                "rekognition-cleanup/",
                self.admin_site.admin_view(
                    self.rekognition_cleanup_view
                ),
                name="photoapp_event_rekognition_cleanup",
            ),
        ]

        return custom_urls + urls

    def rekognition_cleanup_view(self, request):
        if not request.user.is_superuser:
            return HttpResponseForbidden(
                "Only superusers can access Rekognition cleanup."
            )

        collections = []
        errors = []

        # Fetch all PhotoFlow Rekognition collections.
        try:
            paginator = rekognition.get_paginator("list_collections")

            for page in paginator.paginate():
                for collection_id in page.get("CollectionIds", []):
                    if not collection_id.startswith("event_"):
                        continue

                    event_uuid = collection_id[len("event_"):]

                    try:
                        uuid.UUID(event_uuid)
                    except ValueError:
                        continue

                    collections.append(collection_id)

        except Exception as exc:
            messages.error(
                request,
                f"Could not retrieve Rekognition collections: {exc}",
            )

        # Match AWS collections with Django events.
        event_ids = {
            str(event.event_id): event
            for event in Event.objects.all()
        }

        rows = []

        for collection_id in collections:
            event_id = collection_id[len("event_"):]
            event = event_ids.get(event_id)

            face_count = None

            try:
                details = rekognition.describe_collection(
                    CollectionId=collection_id
                )
                face_count = details.get("FaceCount", 0)

            except ClientError as exc:
                errors.append(
                    f"{collection_id}: {exc.response['Error']['Message']}"
                )

            rows.append({
                "collection_id": collection_id,
                "event": event,
                "event_name": event.name if event else "Deleted event",
                "event_date": event.date if event else None,
                "face_count": face_count,
                "is_orphan": event is None,
            })

        # Delete selected collections.
        if request.method == "POST":
            selected = request.POST.getlist("collection_ids")

            if not request.POST.get("confirm_delete"):
                messages.error(
                    request,
                    "Please confirm the deletion first.",
                )

            elif not selected:
                messages.warning(
                    request,
                    "No collections selected.",
                )

            else:
                # Validate selections against the freshly retrieved AWS list.
                valid_collections = set(collections)
                deleted_count = 0
                failed_count = 0

                for collection_id in selected:
                    if collection_id not in valid_collections:
                        failed_count += 1
                        continue

                    try:
                        rekognition.delete_collection(
                            CollectionId=collection_id
                        )

                        deleted_count += 1

                        logger.info(
                            "Admin %s deleted Rekognition collection %s",
                            request.user.username,
                            collection_id,
                        )

                    except Exception as exc:
                        failed_count += 1

                        logger.exception(
                            "Failed to delete Rekognition collection %s",
                            collection_id,
                        )

                if deleted_count:
                    messages.success(
                        request,
                        f"Successfully deleted {deleted_count} collection(s).",
                    )

                if failed_count:
                    messages.error(
                        request,
                        f"{failed_count} collection(s) could not be deleted.",
                    )

                return redirect(
                    "admin:photoapp_event_rekognition_cleanup"
                )

        context = self.admin_site.each_context(request)

        context.update({
            "title": "Rekognition Face Data Cleanup",
            "opts": self.model._meta,
            "rows": rows,
            "orphan_count": sum(r["is_orphan"] for r in rows),
            "existing_count": sum(not r["is_orphan"] for r in rows),
            "total_faces": sum(
                r["face_count"] or 0
                for r in rows
            ),
            "errors": errors,
        })

        return render(
            request,
            "admin/photoapp/rekognition_cleanup.html",
            context,
        )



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
