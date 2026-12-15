# find_photos.py (modified)
from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from ..models import Event, Photo, SiteStats
import logging
import boto3
from botocore.exceptions import ClientError, NoCredentialsError
from django.conf import settings
from PIL import Image
from io import BytesIO
from django.db.models import F
from photoapp.utils.concurrency import try_acquire_slot, release_slot
from photoapp.utils.s3_download import generate_presigned_download

# Initialize Rekognition client
rekognition = boto3.client(
    'rekognition',
    region_name='ap-south-1',
    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY
)

logger = logging.getLogger(__name__)



def load_resize_for_rekognition_selfie(file_obj, max_side=1600):
    img = Image.open(file_obj).convert("RGB")

    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)

    buffer = BytesIO()
    img.save(
        buffer,
        format="JPEG",
        quality=90,
        optimize=True,
        progressive=False
    )
    buffer.seek(0)
    return buffer.getvalue()



def find_matches(selfie_file, event_id):
    image_bytes = load_resize_for_rekognition_selfie(selfie_file)

    collection_id = f"event_{event_id}"

    response = rekognition.search_faces_by_image(
        CollectionId=collection_id,
        Image={"Bytes": image_bytes},
        FaceMatchThreshold=90
    )

    matched_photos = []

    for match in response.get("FaceMatches", []):
        photo_id = int(match["Face"]["ExternalImageId"])
        similarity = match["Similarity"]

        matched_photos.append((photo_id, similarity))

    # Highest similarity first
    matched_photos.sort(key=lambda x: x[1], reverse=True)

    return matched_photos



def get_variant_urls(photo, event):
    """
    Decide branded vs normal and return variant URLs.
    """

    image_for_download = (
    photo.branded_image
    if photo.branded_image
    else photo.large_image
    if photo.large_image
    else photo.image
)
    if event.branding_enabled and photo.is_branded and photo.branded_image:
        image_for_download = photo.branded_image
        return {
            "thumb": photo.thumb_image.url if photo.thumb_image else photo.branded_image.url,
            "medium": photo.medium_image.url if photo.medium_image else photo.branded_image.url,
            "download": generate_presigned_download(image_for_download),
        }

    return {
        "thumb": photo.thumb_image.url if photo.thumb_image else photo.image.url,
        "medium": photo.medium_image.url if photo.medium_image else photo.image.url,
        "download": generate_presigned_download(image_for_download),
    }



#from django.views.decorators.csrf import csrf_exempt
#@csrf_exempt
def process_selfie(request, event_id):
    
    event = get_object_or_404(Event, event_id=event_id)
    
    if not event.is_find_photos_enabled:
        return render(request, "feature_disabled.html", {
        "message": "Photo search is currently disabled for this event."
    })
    
    unprocessed_photos = Photo.objects.filter(event__event_id=event_id, is_processed = False)
    
    
    if unprocessed_photos.exists():
        return render(request, 'find_photos.html', {
            'message': f'Kindly wait for some time, {unprocessed_photos.count()} photos are still being processed.',
            'pending_count': unprocessed_photos.count(),
            'event':event,
            "studio_name": event.studio_name,
        }, status=202)
    
    # Check for unbranded photos if branding is enabled
    if event.branding_enabled:
        unbranded_photos = Photo.objects.filter(event__event_id=event_id, is_branded=False)
        if unbranded_photos.exists():
            return render(request, 'find_photos.html',{
                'message': f'Kindly wait for some time, {unbranded_photos.count()} photos are still being branded.',
                'pending_count': unbranded_photos.count(),
                'event':event,
                "studio_name": event.studio_name,
            }, status=202)
        
    if request.method == 'POST':
        if not try_acquire_slot():
            print("Please wait for a while, server is busy. Try again shortly.")
            return JsonResponse({
            "message": "Please wait for a while, server is busy. Try again shortly."
        }, status=429)
        
        #if number_of_photos < 1:
            #return JsonResponse({'message': 'Event Photos Not Uploaded Yet! Wait While Photos Are Ready.'})
            
        print("FILES received:", request.FILES, flush=True)
        print("FILES keys:", request.FILES.keys(), flush=True)

        logger.debug("FILES received: %s", request.FILES)
        logger.debug("Files keys: %s", request.FILES.keys())
        selfie = request.FILES.get('selfie') or request.FILES.get('camera_selfie')
        
        if selfie:
            print("Selfie found:", selfie.name, selfie.size)
            if not selfie.content_type.startswith('image/'):
                return JsonResponse({'message': 'Invalid file type'}, status=400)
            if selfie.size > 15 * 1024 * 1024:
                return JsonResponse({'message': 'File too large'}, status=400)
            
            

            try:
                matching_images = find_matches(selfie, event_id)

                if matching_images is None:
                    matching_images = []
                matches = []   
                for photo_id, distance in matching_images:
                    photo = Photo.objects.filter(id=photo_id).first()
                    if not photo:
                        logger.warning(f"Matched photo {photo_id} not found in DB, skipping")
                        continue
                    variants = get_variant_urls(photo, event)

                    matches.append({
                                    "thumb": variants["thumb"],
                                    "medium": variants["medium"],
                                    "download": variants["download"],
                                    "distance": distance
                                })


                # Update query counter
                SiteStats.objects.filter(photographer=event.photographer).update(
                total_face_search_queries=F('total_face_search_queries') + 1
                )
                
                return JsonResponse({
                    'message': 'Matching photos found' if matches else 'Matching photos not found',
                    'matches': matches
                })
            except Exception as e:
                logger.error(f"Error in process_selfie: {e}")
                return JsonResponse({'message': f'Error: {str(e)}'}, status=500)
            finally:
                release_slot()           

        return JsonResponse({'message': 'No file uploaded'}, status=400)    

    return render(request, 'find_photos.html', {'event': event,"studio_name": event.studio_name,})
