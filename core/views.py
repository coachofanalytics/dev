"""
Core app views - Landing page and public-facing pages
"""

from urllib.parse import quote

from django.conf import settings
from django.http import Http404
from django.shortcuts import render

from .forms import ContactMessageForm, NewsCommentForm, NewsletterForm, PartnerInquiryForm
from .models import NewsComment
from .public_forms import handle_public_form


def _contact_notification(record):
    return f"Website message: {record.get_subject_display()}", [
        f"Name: {record.name}",
        f"Email: {record.email}",
        f"Phone: {record.phone or 'not given'}",
        "",
        record.message,
    ]


def _partner_notification(record):
    return "Website partner inquiry", [
        f"Organization: {record.organization}",
        f"Type: {record.get_organization_type_display()}",
        f"Contact person: {record.contact_person}",
        f"Email: {record.email}",
        "",
        record.interest,
    ]


def bad_request(request, exception=None):
    return render(request, "400.html", status=400)


def permission_denied(request, exception=None):
    return render(request, "403.html", {"exception": exception}, status=403)


def page_not_found(request, exception=None):
    return render(request, "404.html", status=404)


def server_error(request):
    return render(request, "500.html", status=500)


def landing_page(request):
    form, sent, response = handle_public_form(
        request, ContactMessageForm, "contact", notification=_contact_notification
    )
    if response:
        return response
    context = {
        "page_title": "Biashara Bridges - Building International Business Connections",
        "meta_description": "Connecting businesses, investors, and governments between Kenya, the U.S., and the world.",
    }
    context.update(form=form, sent=sent)
    return render(request, "core/landing.html", context)


def about_page(request):
    context = {
        "page_title": "About Us - Biashara Bridges",
        "meta_description": "Learn about Biashara Bridges LLC, a U.S. and Kenya-registered company.",
    }
    return render(request, "core/about.html", context)


def services_page(request):
    context = {
        "page_title": "Our Services - Biashara Bridges",
        "meta_description": "Diaspora Investment Facilitation, Trade Partnerships, Events.",
    }
    return render(request, "core/services.html", context)


def how_it_works_page(request):
    context = {
        "page_title": "How It Works - Biashara Bridges",
        "meta_description": "Your step-by-step guide to joining Biashara Bridges: registration, email verification, KYC, and the verification tiers that unlock investment access.",
    }
    return render(request, "core/how_it_works.html", context)


def projects_page(request):
    context = {
        "page_title": "Our Projects - Biashara Bridges",
        "meta_description": "Machakos County, AggreBind, Diaspora Engagement.",
    }
    return render(request, "core/projects.html", context)


def project_detail(request, slug):
    projects = {
        "machakos-county": {
            "title": "Machakos County Partnership",
            "template": "core/project_machakos.html",
        },
        "aggrebind": {
            "title": "AggreBind Solutions Partnership",
            "template": "core/project_aggrebind.html",
        },
        "diaspora-engagement": {
            "title": "Diaspora Engagement",
            "template": "core/project_diaspora.html",
        },
    }
    if slug not in projects:
        raise Http404("Project not found")
    project = projects[slug]
    context = {"page_title": project["title"], "project_slug": slug}
    return render(request, project["template"], context)


def partners_page(request):
    form, sent, response = handle_public_form(
        request, PartnerInquiryForm, "partner", notification=_partner_notification
    )
    if response:
        return response
    context = {"page_title": "Our Partners - Biashara Bridges"}
    context.update(form=form, sent=sent)
    return render(request, "core/partners.html", context)


def gallery_page(request):
    context = {"page_title": "Gallery - Biashara Bridges"}
    return render(request, "core/gallery.html", context)


def news_page(request):
    all_articles = [
        {
            "slug": "diaspora-policy-2025",
            "title": "Diaspora Policy 2025 Launch",
            "date": "Sep 5, 2025",
            "category": "Meetings",
            "excerpt": "Historic policy launch.",
            "image": "news/article1.jpg",
        },
        {
            "slug": "sdda-meeting",
            "title": "SDDA Meeting",
            "date": "Sep 5, 2025",
            "category": "Meetings",
            "excerpt": "Courtesy visit to SDDA.",
            "image": "news/article2.jpg",
        },
        {
            "slug": "kenya-ohio-visit",
            "title": "Kenya-Ohio Visit",
            "date": "Sep 5, 2025",
            "category": "Events",
            "excerpt": "Trade discussions.",
            "image": "news/article3.jpg",
        },
        {
            "slug": "governor-meeting",
            "title": "Governor Wavinya Meeting",
            "date": "Sep 5, 2025",
            "category": "Meetings",
            "excerpt": "Machakos investments.",
            "image": "news/article4.jpg",
        },
    ]

    # Get unique categories with counts
    categories = {}
    for article in all_articles:
        cat = article["category"]
        categories[cat] = categories.get(cat, 0) + 1

    # Filter by category if specified
    selected_category = request.GET.get("category", "")
    if selected_category:
        articles = [a for a in all_articles if a["category"] == selected_category]
    else:
        articles = all_articles

    form, sent, response = handle_public_form(request, NewsletterForm, "newsletter")
    if response:
        return response
    context = {
        "page_title": "News - Biashara Bridges",
        "articles": articles,
        "all_articles": all_articles,
        "categories": categories,
        "selected_category": selected_category,
    }
    context.update(form=form, sent=sent)
    return render(request, "core/news.html", context)


def news_detail(request, slug):
    articles = {
        "diaspora-policy-2025": {
            "title": "Diaspora Policy 2025 Launch",
            "date": "Sep 5, 2025",
            "content": "<p>Historic policy launch content.</p>",
        },
        "sdda-meeting": {
            "title": "SDDA Meeting",
            "date": "Sep 5, 2025",
            "content": "<p>SDDA meeting content.</p>",
        },
        "kenya-ohio-visit": {
            "title": "Kenya-Ohio Visit",
            "date": "Sep 5, 2025",
            "content": "<p>Kenya-Ohio visit content.</p>",
        },
        "governor-meeting": {
            "title": "Governor Meeting",
            "date": "Sep 5, 2025",
            "content": "<p>Governor meeting content.</p>",
        },
    }
    if slug not in articles:
        raise Http404("Article not found")

    def set_article(comment):
        comment.article_slug = slug

    form, sent, response = handle_public_form(
        request, NewsCommentForm, "comment", prepare=set_article
    )
    if response:
        return response
    article = articles[slug]
    context = {
        "page_title": article["title"],
        "article": article,
        "share_url": quote(settings.SITE_URL.rstrip("/") + request.path, safe=""),
        "comments": NewsComment.objects.filter(article_slug=slug, is_approved=True),
        "form": form,
        "sent": sent,
    }
    return render(request, "core/news_detail.html", context)


def contact_page(request):
    form, sent, response = handle_public_form(
        request, ContactMessageForm, "contact", notification=_contact_notification, size="lg"
    )
    if response:
        return response
    context = {"page_title": "Contact Us - Biashara Bridges"}
    context.update(form=form, sent=sent)
    return render(request, "core/contact.html", context)
