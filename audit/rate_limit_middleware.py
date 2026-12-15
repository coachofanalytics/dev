"""
Global API rate limiting middleware for abuse prevention.

Implements rate limiting across all API endpoints to prevent abuse
and ensure fair resource allocation. Works in conjunction with
django-ratelimit decorators for endpoint-specific limits.
"""

from typing import Callable

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse, JsonResponse


class GlobalAPIRateLimitMiddleware:
    """
    Global rate limiting middleware for API endpoints.

    Applies rate limits to all API requests based on user authentication status.
    Authenticated users get higher limits than anonymous users.
    """

    def __init__(self, get_response: Callable) -> None:
        """
        Initialize middleware.

        Args:
            get_response: Next middleware or view in the chain
        """
        self.get_response = get_response

        # Parse rate limits from settings
        self.auth_rate = self._parse_rate(
            getattr(settings, "API_THROTTLE_RATE_AUTHENTICATED", "100/hour")
        )
        self.anon_rate = self._parse_rate(getattr(settings, "API_THROTTLE_RATE_ANON", "20/hour"))
        self.burst_rate = self._parse_rate(
            getattr(settings, "API_THROTTLE_BURST_RATE", "10/minute")
        )

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """
        Process request through rate limiting.

        Args:
            request: HttpRequest object

        Returns:
            HttpResponse: Response from next middleware/view or rate limit error
        """
        # Only apply to API endpoints (paths starting with /api/ or specific patterns)
        if self._should_rate_limit(request):
            # Check rate limit
            is_allowed, retry_after = self._check_rate_limit(request)

            if not is_allowed:
                # Log rate limit violation to audit
                from audit.services.audit_service import AuditService

                AuditService.log_event(
                    event_type="suspicious_activity",
                    description=f"API rate limit exceeded for {request.user if request.user.is_authenticated else 'anonymous'}",
                    user=request.user if request.user.is_authenticated else None,
                    request=request,
                    severity="warning",
                    metadata={"rate_limit_type": "api_global", "retry_after": retry_after},
                )

                # Return 429 Too Many Requests
                return JsonResponse(
                    {
                        "error": "Rate limit exceeded",
                        "detail": "Too many requests. Please try again later.",
                        "retry_after": retry_after,
                    },
                    status=429,
                    headers={"Retry-After": str(retry_after)},
                )

        response = self.get_response(request)
        return response

    def _should_rate_limit(self, request: HttpRequest) -> bool:
        """
        Determine if request should be rate limited.

        Args:
            request: HttpRequest object

        Returns:
            bool: True if request should be rate limited
        """
        # Rate limit API endpoints, webhooks, and payment endpoints
        rate_limited_patterns = [
            "/api/",
            "/webhooks/",
            "/payments/webhook/",
            "/payments/deposit/",
            "/payments/withdraw/",
        ]

        # Skip rate limiting for admin and static files
        skip_patterns = [
            "/admin/",
            "/static/",
            "/media/",
        ]

        path = request.path

        # Skip if matches skip pattern
        for pattern in skip_patterns:
            if path.startswith(pattern):
                return False

        # Apply if matches rate limited pattern
        for pattern in rate_limited_patterns:
            if path.startswith(pattern):
                return True

        return False

    def _check_rate_limit(self, request: HttpRequest) -> tuple:
        """
        Check if request exceeds rate limit.

        Args:
            request: HttpRequest object

        Returns:
            tuple: (is_allowed, retry_after_seconds)
        """
        # Get rate limit based on authentication
        if request.user.is_authenticated:
            limit, period = self.auth_rate
            cache_key_prefix = f"api_rate_limit:user:{request.user.id}"
        else:
            limit, period = self.anon_rate
            ip_address = self._get_client_ip(request)
            cache_key_prefix = f"api_rate_limit:ip:{ip_address}"

        # Check burst rate (minute-level)
        burst_limit, burst_period = self.burst_rate
        burst_key = f"{cache_key_prefix}:burst"

        # Get current counts
        burst_count = cache.get(burst_key, 0)
        period_key = f"{cache_key_prefix}:period"
        period_count = cache.get(period_key, 0)

        # Check burst limit first (short-term)
        if burst_count >= burst_limit:
            retry_after = burst_period
            if hasattr(cache, "ttl"):
                try:
                    retry_after = cache.ttl(burst_key) or burst_period
                except (AttributeError, NotImplementedError):
                    pass
            return False, retry_after

        # Check period limit (long-term)
        if period_count >= limit:
            retry_after = period
            if hasattr(cache, "ttl"):
                try:
                    retry_after = cache.ttl(period_key) or period
                except (AttributeError, NotImplementedError):
                    pass
            return False, retry_after

        # Increment counters
        if burst_count == 0:
            cache.set(burst_key, 1, burst_period)
        else:
            cache.incr(burst_key)

        if period_count == 0:
            cache.set(period_key, 1, period)
        else:
            cache.incr(period_key)

        return True, 0

    @staticmethod
    def _parse_rate(rate_string: str) -> tuple:
        """
        Parse rate limit string into (limit, period_seconds).

        Args:
            rate_string: Rate limit string like '100/hour' or '10/minute'

        Returns:
            tuple: (limit, period_in_seconds)
        """
        try:
            num, period = rate_string.split("/")
            num = int(num)

            period_map = {
                "second": 1,
                "minute": 60,
                "hour": 3600,
                "day": 86400,
            }

            seconds = period_map.get(period, 3600)
            return num, seconds
        except (ValueError, AttributeError):
            # Default to 100 per hour
            return 100, 3600

    @staticmethod
    def _get_client_ip(request: HttpRequest) -> str:
        """
        Get client IP address from request.

        Args:
            request: HttpRequest object

        Returns:
            str: Client IP address
        """
        x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded_for:
            ip = x_forwarded_for.split(",")[0].strip()
        else:
            ip = request.META.get("REMOTE_ADDR", "")
        return ip
