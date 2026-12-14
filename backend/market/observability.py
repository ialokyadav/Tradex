import json
import logging
import time
import uuid


class JsonLogFormatter(logging.Formatter):
    """Small JSON formatter for structured application logs without secrets."""

    def format(self, record):
        payload = {
            'timestamp': self.formatTime(record, datefmt='%Y-%m-%dT%H:%M:%S'),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
        }
        for key in (
            'request_id', 'method', 'path', 'status_code',
            'duration_ms', 'user_id', 'exception_type',
        ):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload['exception_type'] = record.exc_info[0].__name__
        return json.dumps(payload, separators=(',', ':'), default=str)


class StructuredRequestLogMiddleware:
    """Emit request lifecycle metadata; never log query strings, headers or bodies."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.logger = logging.getLogger('tradex.request')

    def __call__(self, request):
        request_id = uuid.uuid4().hex
        request.tradex_request_id = request_id
        started = time.perf_counter()
        try:
            response = self.get_response(request)
        except Exception as exc:
            self.logger.exception(
                'request_failed',
                extra={
                    'request_id': request_id,
                    'method': request.method,
                    'path': request.path_info,
                    'duration_ms': round((time.perf_counter() - started) * 1000, 2),
                    'user_id': getattr(getattr(request, 'user', None), 'pk', None),
                    'exception_type': type(exc).__name__,
                },
            )
            raise

        response['X-Request-ID'] = request_id
        self.logger.info(
            'request_completed',
            extra={
                'request_id': request_id,
                'method': request.method,
                'path': request.path_info,
                'status_code': response.status_code,
                'duration_ms': round((time.perf_counter() - started) * 1000, 2),
                'user_id': getattr(getattr(request, 'user', None), 'pk', None),
            },
        )
        return response
