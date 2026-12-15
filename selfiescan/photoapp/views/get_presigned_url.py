import os
import re
import uuid

import boto3
from botocore.exceptions import ClientError
from django.conf import settings
from django.utils import timezone
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from allauth.headless.contrib.rest_framework.authentication import XSessionTokenAuthentication

from ..models import Event, Subscription



def _subscription_error(user):
    """Check whether the photographer is allowed to upload."""

    # Create a FREE subscription automatically if missing.
    sub, created = Subscription.objects.get_or_create(
        photographer=user,
        defaults={
            'subscription_type': 'FREE',
            'photo_count': 0,
        }
    )

    if sub.subscription_type == "FREE":
        if sub.photo_count >= 100:
            return ("Subscription limit reached", status.HTTP_403_FORBIDDEN)
        return None

    if sub.subscription_type in ("MONTHLY", "YEARLY"):
        if not sub.end_date or sub.end_date < timezone.now():
            return ("Subscription expired", status.HTTP_403_FORBIDDEN)
        return None

    return (
        "Uploads are not allowed for this subscription",
        status.HTTP_403_FORBIDDEN
    )



def _sanitize_filename(name: str) -> str:
    name = name.strip()
    name = re.sub(r"\s+", "_", name)
    return re.sub(r"[^\w\-.]", "", name) or "photo"


@api_view(["GET"])
@authentication_classes([XSessionTokenAuthentication, SessionAuthentication])
@permission_classes([IsAuthenticated])
def get_presigned_url(request, event_id):
    event = Event.objects.filter(event_id=event_id, photographer=request.user).first()
    if event is None:
        return Response({"error": "Event not found or unauthorized"}, status=status.HTTP_404_NOT_FOUND)

    subscription_error = _subscription_error(request.user)
    if subscription_error:
        message, code = subscription_error
        return Response({"error": message, "message": message, "redirect": "/billing/"}, status=code)

    file_name = request.query_params.get("file_name")
    file_type = request.query_params.get("file_type")
    if not file_name or not file_type:
        return Response({"error": "Missing parameters: file_name and file_type are required"}, status=status.HTTP_400_BAD_REQUEST)

    if not file_type.startswith("image/"):
        return Response({"error": "Only image files can be uploaded"}, status=status.HTTP_400_BAD_REQUEST)

    name, ext = os.path.splitext(os.path.basename(file_name))
    safe_name = _sanitize_filename(name)
    safe_ext = re.sub(r"[^a-zA-Z0-9.]", "", ext).lower()
    if not safe_ext:
        safe_ext = ".jpg" if file_type == "image/jpeg" else ".img"
    
    upload_id = request.query_params.get("upload_id")

    if upload_id:
        try:
            # Normalize and validate the ID supplied by Flutter.
            upload_uuid = uuid.UUID(upload_id)
        except (ValueError, AttributeError):
            return Response(
                {"error": "Invalid upload_id"},
                status=status.HTTP_400_BAD_REQUEST,
            )
    else:
        # Backward compatibility for the existing website.
        upload_uuid = uuid.uuid4()

    unique_name = f"{safe_name}_{upload_uuid.hex}{safe_ext}"

    file_key = (
        f"photos/photographer_{event.photographer_id}/event_{event.event_id}/"
        f"originals/{unique_name}"
    )

    try:
        s3 = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_S3_REGION_NAME,
        )
        url = s3.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": settings.AWS_STORAGE_BUCKET_NAME,
                "Key": file_key,
                "ContentType": file_type,
            },
            ExpiresIn=3600,
        )
        return Response({"url": url, "file_key": file_key})
    except Exception:
        # Avoid returning cloud credentials or internal exception details.
        return Response({"error": "Could not create upload URL"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)




# import boto3
# from django.conf import settings
# from django.http import JsonResponse
# from django.contrib.auth.decorators import login_required
# from django.shortcuts import get_object_or_404
# from ..models import Event
# import uuid
# import os, re

# import re

# def sanitize_filename(name: str) -> str:
#     name = name.strip()
#     name = re.sub(r'\s+', '_', name)        # spaces → underscores
#     name = re.sub(r'[^\w\-.]', '', name)    # remove special chars
#     return name



# @login_required
# def get_presigned_url(request, event_id):
#     event = get_object_or_404(Event, event_id=event_id)

#     file_name = request.GET.get("file_name")
#     file_type = request.GET.get("file_type")

#     if not file_name or not file_type:
#         return JsonResponse({"error": "Missing parameters"}, status=400)

#     s3 = boto3.client(
#         "s3",
#         aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
#         aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
#         region_name=settings.AWS_S3_REGION_NAME,
#     )

    
#     name, ext = os.path.splitext(file_name)
#     safe_name = sanitize_filename(name)
#     unique_name = f"{safe_name}_{uuid.uuid4().hex[:8]}{ext.lower()}"

#     file_key = f"photos/photographer_{event.photographer.id}/event_{event.event_id}/originals/{unique_name}"

#     try:
#         url = s3.generate_presigned_url(
#             ClientMethod="put_object",
#             Params={
#                 "Bucket": settings.AWS_STORAGE_BUCKET_NAME,
#                 "Key": file_key,
#                 "ContentType": file_type,
#             },
#             ExpiresIn=3600,
#         )

#         return JsonResponse({
#             "url": url,
#             "file_key": file_key
#         })

#     except Exception as e:
#         return JsonResponse({"error": str(e)}, status=500)