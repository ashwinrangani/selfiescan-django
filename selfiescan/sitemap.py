from django.contrib.sitemaps import Sitemap
from django.urls import reverse
from blog.models import Blog



class BlogSitemap(Sitemap):
    changefreq = "daily"
    priority = 0.9

    def items(self):
        return Blog.objects.all()

    def lastmod(self, obj):
        return obj.published_at

    def location(self, obj):
        return reverse("public-blog-detail", args=[obj.pk])


class StaticViewSitemap(Sitemap):
    priority = 0.5
    changefreq = "monthly"

    def items(self):
        return ["homepage", "about-us", "privacy-policy", "terms-of-service", "cancellation-refund-policy", "contact-us"]

    def location(self, item):
        return reverse(item)

    

sitemaps = {
    "blogs": BlogSitemap,
    "static": StaticViewSitemap,
}
