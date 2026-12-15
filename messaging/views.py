from django.contrib import messages as django_messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.notify import notify

from .models import Conversation, Message


def _tell(recipient, conversation, sender):
    """One email per unread run of messages, so a lively chat does not fill the inbox."""
    if recipient and conversation.unread_count_for(recipient) == 1:
        notify(
            recipient,
            "You have a new message",
            f"{sender.get_full_name() or sender.username} sent you a message.",
            reverse("messaging:conversation_detail", args=[conversation.pk]),
        )


@login_required
def inbox(request):
    """Show all conversations for the logged-in user, excluding archived ones."""
    conversations = (
        Conversation.objects.filter(participants=request.user)
        .exclude(deleted_by=request.user)
        .prefetch_related("participants", "messages")
        .order_by("-updated_at")
    )

    # Annotate each conversation with unread count and other participant
    conv_data = []
    for conv in conversations:
        other = conv.get_other_participant(request.user)
        unread = conv.unread_count_for(request.user)
        last_msg = conv.last_message()
        conv_data.append(
            {
                "conversation": conv,
                "other_participant": other,
                "unread_count": unread,
                "last_message": last_msg,
            }
        )

    total_unread = sum(c["unread_count"] for c in conv_data)

    return render(
        request,
        "messaging/inbox.html",
        {
            "conv_data": conv_data,
            "total_unread": total_unread,
        },
    )


@login_required
def conversation_detail(request, conversation_id):
    """View a conversation thread and send a reply."""
    conversation = get_object_or_404(Conversation, pk=conversation_id, participants=request.user)

    # Mark all unread messages from the other party as read
    conversation.messages.filter(is_read=False).exclude(sender=request.user).update(
        is_read=True, read_at=timezone.now()
    )

    if request.method == "POST":
        body = request.POST.get("body", "").strip()
        if body:
            Message.objects.create(conversation=conversation, sender=request.user, body=body)
            _tell(conversation.get_other_participant(request.user), conversation, request.user)
            # Bump conversation updated_at so it floats to top of inbox
            conversation.save()
            return redirect("messaging:conversation_detail", conversation_id=conversation.pk)
        else:
            django_messages.error(request, "Message cannot be empty.")

    msgs = conversation.messages.select_related("sender").order_by("sent_at")
    other = conversation.get_other_participant(request.user)

    return render(
        request,
        "messaging/conversation.html",
        {
            "conversation": conversation,
            "msgs": msgs,
            "other_participant": other,
        },
    )


@login_required
def new_conversation(request, username):
    """
    Start a new conversation with a specific user, or open an existing one.
    Accepts an optional 'subject' and 'context' GET/POST parameter.
    """
    recipient = get_object_or_404(User, username=username)

    if recipient == request.user:
        django_messages.error(request, "You cannot message yourself.")
        return redirect("messaging:inbox")

    # Look for an existing conversation between these two users
    existing = (
        Conversation.objects.filter(participants=request.user)
        .filter(participants=recipient)
        .exclude(deleted_by=request.user)
        .first()
    )

    if request.method == "POST":
        body = request.POST.get("body", "").strip()
        subject = request.POST.get("subject", "").strip()

        if not body:
            django_messages.error(request, "Message cannot be empty.")
            return render(
                request,
                "messaging/new_conversation.html",
                {
                    "recipient": recipient,
                    "subject": subject,
                },
            )

        with transaction.atomic():
            if existing:
                conv = existing
            else:
                conv = Conversation.objects.create(
                    subject=subject or f"Message to {recipient.username}"
                )
                conv.participants.add(request.user, recipient)

            Message.objects.create(conversation=conv, sender=request.user, body=body)
            conv.save()  # bump updated_at
            _tell(recipient, conv, request.user)

        django_messages.success(
            request, f"Message sent to {recipient.get_full_name() or recipient.username}."
        )
        return redirect("messaging:conversation_detail", conversation_id=conv.pk)

    subject = request.GET.get("subject", "")
    return render(
        request,
        "messaging/new_conversation.html",
        {
            "recipient": recipient,
            "existing_conversation": existing,
            "subject": subject,
        },
    )


@login_required
@require_POST
def archive_conversation(request, conversation_id):
    """Soft-delete (archive) a conversation for the current user."""
    conversation = get_object_or_404(Conversation, pk=conversation_id, participants=request.user)
    conversation.deleted_by.add(request.user)
    django_messages.success(request, "Conversation archived.")
    return redirect("messaging:inbox")


@login_required
def unread_count_api(request):
    """JSON endpoint returning unread message count for the navbar badge."""
    total = (
        Message.objects.filter(conversation__participants=request.user, is_read=False)
        .exclude(sender=request.user)
        .exclude(conversation__deleted_by=request.user)
        .count()
    )
    return JsonResponse({"unread_count": total})
