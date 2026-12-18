from fastapi import Request


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, *,
                 field_errors: list[dict] | None = None, retry_after: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.field_errors = field_errors
        self.retry_after = retry_after


def error_body(request: Request, code: str, message: str, retryable: bool = False,
               field_errors: list | None = None, retry_after: int | None = None) -> dict:
    return {
        "meta": {"contractVersion": request.state.contract_version, "requestId": request.state.request_id},
        "error": {
            "code": code, "message": message, "retryable": retryable,
            "retryAfterSeconds": retry_after, "fieldErrors": field_errors or [],
        },
    }
