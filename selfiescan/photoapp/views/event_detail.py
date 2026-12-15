import os
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from ..models import Event, Photo, Subscription,EventShare
from django.contrib import messages
from django.core.paginator import Paginator,PageNotAnInteger, EmptyPage
from django.http import JsonResponse, HttpResponse, request
from django.template.loader import render_to_string
from django.utils import timezone
from ..tasks import branded_photo
from django.contrib.auth.decorators import login_required
from ..models import FONT_CHOICES, POSITION_CHOICES, TEXT_STYLE_CHOICES


def get_variant_urls(photo, event):
    """
    Decide branded vs normal and return variant URLs.
    """
    base = photo

    if event.branding_enabled and photo.is_branded and photo.branded_image:
        return {
            "thumb": photo.thumb_image.url if photo.thumb_image else photo.branded_image.url,
            "medium": photo.medium_image.url if photo.medium_image else photo.branded_image.url,
            "large": photo.large_image.url if photo.large_image else photo.branded_image.url,
        }

    return {
        "thumb": photo.thumb_image.url if photo.thumb_image else photo.image.url,
        "medium": photo.medium_image.url if photo.medium_image else photo.image.url,
        "large": photo.large_image.url if photo.large_image else photo.image.url,
    }
    
@login_required
def event_detail(request, event_id):
    event = get_object_or_404(Event, event_id=event_id)
    
    if event.photographer != request.user:
        return HttpResponse("<h3>you are prohibited to visit this page!</h3>")
    
    old_folder_name = event.name
    # Handle event updates (POST)
    if request.method == "POST":
        new_name = request.POST.get("name", event.name)
        new_date = request.POST.get("date", event.date)

        new_location = request.POST.get("location", event.location)

        # Check if the event name is unique
        if event.name != new_name and Event.objects.filter(photographer=event.photographer, name=new_name).exclude(event_id=event.event_id).exists():
            messages.error(request, "An event with this name already exists. Please choose a different name.")
        else:
            event.name = new_name
            event.date = new_date
            event.location = new_location
            event.save()
            # rename the directory with updated event name
            if old_folder_name != new_name:
                rename_event_directory(event.photographer.username, old_folder_name, new_name)
            
            messages.success(request, "Event updated successfully!")
            return redirect(reverse("event_detail", kwargs={"event_id": event.event_id}))

    photos_list = Photo.objects.filter(event=event).order_by('-id')  # Adjust ordering as needed
    photos_count = photos_list.count()
    # Set up pagination - 12 photos
    paginator = Paginator(photos_list, 12)
    page = request.GET.get('page', 1)
    photos_page = paginator.get_page(page)
    photo_items = []
    for photo in photos_page:
        variants = get_variant_urls(photo, event)
        photo_items.append({
        "thumb": variants["thumb"], 
        "medium": variants["medium"], 
        "large": variants["large"],
        "id": photo.id,   # keep this for checkbox
        "branded": photo.branded_image.url if photo.branded_image else None,  # keep this for checkbox
        })

    

    # total photos uploaded by photographer(all events)
    total_photographers_upload = Photo.objects.filter(event__photographer=request.user).count()
    subscription = Subscription.objects.filter(photographer=request.user).first()
    
    is_unlimited_upload = False
    if subscription and subscription.subscription_type in ["MONTHLY", "YEARLY"] and subscription.end_date > timezone.now():
        is_unlimited_upload = True
    
    event_share = EventShare.objects.filter(event=event, is_active=True).first()
    share_url = None

    if event_share:
        share_url = request.build_absolute_uri(reverse("customer_album_view", kwargs={"token": str(event_share.token)}))
    return render(request, "event_detail.html", {
        "event": event, 
        "num_photos": photos_count,
        "photos": photo_items,
        "photos_page": photos_page,
        "total_photographers_upload": total_photographers_upload,
        "is_unlimited_upload": is_unlimited_upload,
        "billing_redirect_url": "/billing/",
        'share_url': share_url,
        "font_choices": FONT_CHOICES,
        "position_choices": POSITION_CHOICES,
        "text_style_choices": TEXT_STYLE_CHOICES,
    })




def load_photos(request, event_id):
    event = get_object_or_404(Event, event_id=event_id)
    photos_list = Photo.objects.filter(event=event).order_by('-id')

    paginator = Paginator(photos_list, 12)
    page = request.GET.get('page', 1)

    try:
        photos_page = paginator.page(page)
    except (PageNotAnInteger, EmptyPage):
        photos_page = paginator.page(1)

    photo_items = []
    for photo in photos_page:
        variants = get_variant_urls(photo, event)
        photo_items.append({
            "thumb": variants["thumb"],
            "medium": variants["medium"],
            "large": variants["large"],
            "id": photo.id,
            "branded": photo.branded_image.url if photo.branded_image else None,  # keep this for checkbox
        })

    html = render_to_string('partials/photo_grid.html', {
        'photos': photo_items,
        'event': event
    })

    pagination_html = render_to_string('partials/pagination_controls.html', {
        'photos': photos_page,
        'paginator': paginator
    })

    return JsonResponse({
        'html': html,
        'pagination_html': pagination_html
    })

    
    
def rename_event_directory(photographer_username, old_name, new_name):
    base_dir = os.path.join(settings.MEDIA_ROOT, "photos", photographer_username)
    old_path = os.path.join(base_dir, old_name)
    new_path = os.path.join(base_dir, new_name)

    if os.path.exists(old_path):
        os.rename(old_path, new_path)
        print(f"Renamed {old_path} to {new_path}")
    else:
        print(f"old event folder does not exists")

@login_required
def event_branding(request, event_id):
    event = get_object_or_404(
        Event,
        event_id=event_id,
        photographer=request.user
    )

    return render(request, "event_branding.html",
        {
            "event": event,
            "font_choices": FONT_CHOICES,
            "position_choices": POSITION_CHOICES,
            "text_style_choices": TEXT_STYLE_CHOICES,
        }
    )

def create_branding(request, event_id):
    if request.method == "POST":
        try:
            event = Event.objects.get(event_id=event_id, photographer=request.user)
            branding_enabled = request.POST.get("branding_enabled") in ["true", "on", "1"]
            branding_type = request.POST.get("branding_type", "").strip()
            branding_text = request.POST.get("branding_text", "").strip()
            branding_image = request.FILES.get("branding_image")
            
            # ── Save all new branding settings ──────────────────
            new_font = request.POST.get("branding_font", "modern")
            new_position = request.POST.get("branding_position", "bottom_right")
            new_text_style = request.POST.get("branding_text_style", "box")
            try:
                new_opacity = int(request.POST.get("branding_opacity", 78))
                new_logo_scale = int(request.POST.get("branding_logo_scale", 100))
                new_text_scale = int(request.POST.get("branding_text_scale", 100))
            except (TypeError, ValueError):
                return JsonResponse({
                    "success": False,
                    "error": "Invalid branding settings"
                }, status=400)

            new_logo_scale = max(50, min(150, new_logo_scale))
            new_text_scale = max(50, min(150, new_text_scale))
            # if branding settings have changed or branding is being disabled
            branding_changed = (
            (branding_enabled and (
                event.branding_text != branding_text or
                (branding_image is not None and event.branding_image != branding_image) or
                (branding_type == "text" and event.branding_image) or
                (branding_type == "logo" and event.branding_text) or
                event.branding_font != new_font or
                event.branding_position != new_position or
                event.branding_text_style != new_text_style or
                event.branding_opacity != new_opacity or
                (branding_type == "logo" and event.branding_logo_scale != new_logo_scale) or
                (branding_type == "text" and event.branding_text_scale != new_text_scale)
            )) or
            (event.branding_enabled and not branding_enabled)
        )

            if branding_changed:
                # Reset branding status and clear old branded images
                photos = Photo.objects.filter(event=event)
                for photo in photos:
                    if photo.branded_image:
                        photo.branded_image.delete(save=False)  # Delete from storage
                        photo.branded_image = None  # Explicitly clear the field
                    photo.is_branded = False
                    photo.save(update_fields=['branded_image', 'is_branded'])
                
            if branding_enabled and branding_type in ["logo", "text"]:
                event.branding_enabled = True
                if branding_type == "text":
                    if not branding_text.strip():
                        return JsonResponse({
                            "success": False,
                            "error": "Branding text required"
                        }, status=400)
                    event.branding_text = branding_text  # save even if empty
                    event.branding_image = None
                elif branding_type == "logo":
                    event.branding_text = ""
                    if branding_image:
                        event.branding_image = branding_image
                    # Note: If no branding_image is uploaded, keep existing branding_image (if any)
            else:
                # Branding disabled or invalid type, clear all branding fields
                event.branding_enabled = False
                event.branding_text = ""
                event.branding_image = None
            # Save updated font, position, text style, and opacity
            event.branding_font = new_font
            event.branding_position = new_position
            event.branding_text_style = new_text_style
            event.branding_opacity = new_opacity
            event.branding_logo_scale = new_logo_scale
            event.branding_text_scale = new_text_scale
            event.save()

            return JsonResponse({
                "success": True,
                "logo_url": event.branding_image.url if event.branding_image else "",
                "branding_text": event.branding_text
            })
        except Event.DoesNotExist:
            return JsonResponse({"success": False, "error": "Event not found"}, status=404)
        except Exception as e:
            return JsonResponse({"success": False, "error": str(e)}, status=500)

    return JsonResponse({"success": False, "error": "Invalid request method"}, status=400)

def remove_branding_logo(request, event_id):
    if request.method == "POST" and request.user.is_authenticated:
        try:
            event = Event.objects.get(event_id=event_id, photographer=request.user)
            if event.branding_image:
                event.branding_image.delete(save=False)
            event.branding_image = None
            event.save()
            return JsonResponse({
                "success": True,
                "branding_text": event.branding_text
                })
        except Event.DoesNotExist:
            return JsonResponse({"success": False, "error": "Event not found"}, status=404)

    return JsonResponse({"success": False}, status=400)


def start_branding(request, event_id):
    if request.method == "POST" and request.user.is_authenticated:
        try:
            event = Event.objects.get(event_id=event_id, photographer=request.user)
            if not event.branding_enabled:
                return JsonResponse({"success": False, "message": "Branding is not enabled for this event."}, status=400)

            photos = Photo.objects.filter(event=event)
            if not photos.exists():
                return JsonResponse({"success": False, "message": "No photos to brand."}, status=400)

            unprocessed_photos = photos.filter(is_processed=False).count()
            if unprocessed_photos > 0:
                return JsonResponse({
                    "success": False,
                    "message": f"Cannot start branding: {unprocessed_photos} photos are still processing."
                }, status=400)

            # Trigger branding task for each photo
            for photo in photos:
                if not photo.is_branded:  # Skip already branded photos
                    branded_photo.delay(photo.id)
                
                

            return JsonResponse({"success": True, "message": "Branding started for event photos."}, status=200)

        except Event.DoesNotExist:
            return JsonResponse({"success": False, "error": "Event not found"}, status=404)
        except Exception as e:
            return JsonResponse({"success": False, "error": str(e)}, status=500)

    return JsonResponse({"success": False, "error": "Invalid request method"}, status=400)

def branding_status(request, event_id):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Unauthorized"}, status=401)
    event = get_object_or_404(Event, event_id=event_id, photographer=request.user)
    photos = Photo.objects.filter(event=event)
    total = photos.count()
    branded = photos.filter(is_branded=True).count()
    return JsonResponse({
        "total": total,
        "branded": branded,
        "pending": total - branded,
        "complete": branded == total and total > 0,
        "branding_enabled": event.branding_enabled,
    })

import random

def branding_sample_photos(request, event_id):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Unauthorized"}, status=401)

    event = get_object_or_404(Event, event_id=event_id, photographer=request.user)
    photos = list(Photo.objects.filter(event=event, is_processed=True).order_by('id'))

    if not photos:
        return JsonResponse({"photos": []})

    total = len(photos)
    if total <= 3:
        selected = photos
    else:
        # Spread across the set: first, middle, last
        indices = sorted(set([0, total // 2, total - 1]))
        while len(indices) < 3:
            idx = random.randint(0, total - 1)
            if idx not in indices:
                indices.append(idx)
        selected = [photos[i] for i in sorted(indices)[:3]]

    urls = []
    for photo in selected:
        url = photo.medium_image.url if photo.medium_image else photo.image.url
        urls.append(url)

    return JsonResponse({"photos": urls})