"""
The visitor's address, as nginx saw it.
"""

import ipaddress

from django.conf import settings
from django.core.exceptions import MiddlewareNotUsed


class RealClientIPMiddleware:
    """
    nginx sets X-Real-IP itself and overwrites anything the visitor sent, while X-Forwarded-For starts
    with whatever the visitor put there. Limits, the audit log and consent records read either header
    or REMOTE_ADDR, so all three are set to the one value that cannot be forged.
    """

    def __init__(self, get_response):
        if not settings.BEHIND_NGINX:
            raise MiddlewareNotUsed
        self.get_response = get_response

    def __call__(self, request):
        try:
            address = str(ipaddress.ip_address(request.META.get("HTTP_X_REAL_IP", "").strip()))
        except ValueError:
            # Not through nginx (a health check on the server itself)
            address = request.META.get("REMOTE_ADDR") or "127.0.0.1"
        request.META["REMOTE_ADDR"] = request.META["HTTP_X_FORWARDED_FOR"] = address
        return self.get_response(request)
