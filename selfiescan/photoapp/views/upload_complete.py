import logging

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from allauth.headless.contrib.rest_framework.authentication import (
    XSessionTokenAuthentication,
)

from ..models import Event, Photo, SubEvent, Subscription

logger = logging.getLogger(__name__)


@api_view(["POST"])
@authentication_classes([XSessionTokenAuthentication, SessionAuthentication])
@permission_classes([IsAuthenticated])
def upload_complete(request, event_id):
    event = Event.objects.filter(
        event_id=event_id,
        photographer=request.user,
    ).first()

    if event is None:
        return Response(
            {"error": "Event not found or unauthorized"},
            status=status.HTTP_404_NOT_FOUND,
        )

    file_key = request.data.get("file_key")
    session_id = request.data.get("session_id")

    if not file_key:
        return Response(
            {"error": "Missing file_key"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    expected_prefix = (
        f"photos/photographer_{event.photographer_id}/"
        f"event_{event.event_id}/originals/"
    )

    if (
        not isinstance(file_key, str)
        or not file_key.startswith(expected_prefix)
    ):
        return Response(
            {"error": "Invalid file_key for this event"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    session = None

    if session_id is not None:
        session = SubEvent.objects.filter(
            id=session_id,
            event=event,
        ).first()

        if session is None:
            return Response(
                {"error": "Invalid session for this event"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # Verify that the uploaded object exists in S3.
    try:
        s3 = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_S3_REGION_NAME,
        )


        s3.head_object(
            Bucket=settings.AWS_STORAGE_BUCKET_NAME,
            Key=file_key,
        )

    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "")
        http_status = error.response.get(
            "ResponseMetadata", {}
        ).get("HTTPStatusCode")

        if error_code in ("404", "NoSuchKey", "NotFound") or http_status == 404:
            return Response(
                {"error": "Uploaded object was not found in storage"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        logger.exception(
            "S3 verification failed for event %s",
            event_id,
        )
        return Response(
            {"error": "Could not verify uploaded object in storage"},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    except BotoCoreError:
        logger.exception(
            "S3 connection failed for event %s",
            event_id,
        )
        return Response(
            {"error": "Storage service is temporarily unavailable"},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    try:
        with transaction.atomic():

            # Make retries idempotent, even if the quota is now full.
            photo = Photo.objects.filter(
                event=event,
                image=file_key,
            ).first()

            if photo is not None:
                return Response(
                    {
                        "success": True,
                        "photo_id": photo.id,
                        "already_registered": True,
                    },
                    status=status.HTTP_200_OK,
                )

            # Serialize uploads for this photographer.
            sub = (
                Subscription.objects.select_for_update()
                .filter(photographer=request.user)
                .first()
            )

            sub, created = (
                Subscription.objects.select_for_update().get_or_create(
                    photographer=request.user,
                    defaults={
                        'subscription_type': 'FREE',
                        'photo_count': 0,
                    }
                )
            )

            # Check again after acquiring the subscription lock.
            # This helps prevent duplicate registration from concurrent retries.
            photo = Photo.objects.filter(
                event=event,
                image=file_key,
            ).first()

            if photo is not None:
                return Response(
                    {
                        "success": True,
                        "photo_id": photo.id,
                        "already_registered": True,
                    },
                    status=status.HTTP_200_OK,
                )

            if sub.subscription_type == "FREE":
                if sub.photo_count >= 100:
                    return Response(
                        {
                            "error": "Subscription limit reached",
                            "message": "Subscription limit reached",
                            "redirect": "/billing/",
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )

            elif sub.subscription_type in ("MONTHLY", "YEARLY"):
                if not sub.end_date or sub.end_date < timezone.now():
                    return Response(
                        {
                            "error": "Subscription expired",
                            "message": "Subscription expired",
                            "redirect": "/billing/",
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )

            else:
                return Response(
                    {
                        "error": "Uploads are not allowed for this subscription",
                        "redirect": "/billing/",
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            photo = Photo.objects.create(
                event=event,
                image=file_key,
                subevent=session,
            )

            if sub.subscription_type == "FREE":
                sub.photo_count += 1
                sub.save(update_fields=["photo_count"])

        return Response(
            {
                "success": True,
                "photo_id": photo.id,
            },
            status=status.HTTP_201_CREATED,
        )

    except Exception:
        logger.exception(
            "Upload completion failed for event %s",
            event_id,
        )
        return Response(
            {"error": "Failed to save uploaded photo"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

# import json
# from django.contrib.auth.decorators import login_required
# from django.db import transaction
# from django.db.models import F
# from ..models import Event, Photo, SubEvent, Subscription
# from django.http import JsonResponse
# from django.shortcuts import get_object_or_404
# import logging

# logger = logging.getLogger(__name__)

# @login_required
# def upload_complete(request, event_id):
#     if request.method != "POST":
#         return JsonResponse({"error": "Invalid method"}, status=405)

#     event = get_object_or_404(Event, event_id=event_id)
    
#     if event.photographer != request.user:
#         return JsonResponse({"error": "Unauthorized"}, status=403)

#     try:
#         data = json.loads(request.body)
#         file_key = data.get("file_key")
#         session_id = data.get("session_id")

#         if not file_key:
#             return JsonResponse({"error": "Missing file_key"}, status=400)

#         session = None
#         if session_id:
#             session = SubEvent.objects.filter(
#                 id=session_id,
#                 event=event
#             ).first()

#         from django.utils import timezone

#         with transaction.atomic():

#             sub = Subscription.objects.select_for_update().filter(
#                 photographer=request.user
#             ).first()

#             # --- VALIDATION ---
#             if sub:
#                 if sub.subscription_type == "FREE":
#                     if sub.photo_count >= 100:
#                         return JsonResponse({
#                             "message": "Subscription limit reached",
#                             "redirect": "/billing/"
#                         }, status=403)

#                 elif sub.subscription_type in ["MONTHLY", "YEARLY"]:
#                     if not sub.end_date or sub.end_date < timezone.now():
#                         return JsonResponse({
#                             "message": "Subscription expired",
#                             "redirect": "/billing/"
#                         }, status=403)

#             else:
#                 return JsonResponse({
#                     "message": "No subscription found",
#                     "redirect": "/billing/"
#                 }, status=403)

#             # --- CREATE PHOTO ---
#             photo = Photo.objects.create(
#                 event=event,
#                 image=file_key,
#                 subevent=session
#             )

#             # --- UPDATE COUNT ---
#             if sub.subscription_type == "FREE":
#                 sub.photo_count += 1
#                 sub.save(update_fields=["photo_count"])
        
#         logger.info(f"""
#                 User: {request.user}
#                 Type: {sub.subscription_type}
#                 End date: {sub.end_date}
#                 Now: {timezone.now()}
#                 Photo count: {sub.photo_count}
#                 """)
#         return JsonResponse({
#             "success": True,
#             "photo_id": photo.id
#         })
#     except Exception as e:
       
#         logger.exception("Upload complete failed")

#         return JsonResponse({"error": "Failed to save"}, status=500)