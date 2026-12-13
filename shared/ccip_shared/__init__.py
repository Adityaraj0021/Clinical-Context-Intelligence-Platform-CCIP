"""
CCIP Shared Library
===================
Common utilities, schemas, middleware, and helpers shared across
all Clinical Context Intelligence Platform microservices.
"""

__version__ = "0.1.0"

from ccip_shared.schemas import (
    TokenPayload,
    UserContext,
    StandardResponse,
    PaginatedResponse,
    ErrorDetail,
)
from ccip_shared.errors import (
    CCIPException,
    NotFoundError,
    UnauthorizedError,
    ForbiddenError,
    ConflictError,
    ValidationError,
)
from ccip_shared.terminology import (
    BHTSClient,
    CLNtkClient,
    LookupResult,
    NormalizeResult,
    SubsumesResult,
    TerminologyCoding,
    TerminologyConcept,
    TerminologyPHIError,
    TerminologySettings,
    TranslateResult,
    UnifiedTerminologyClient,
    ValidateCodeResult,
    assert_phi_free_terminology_input,
)

__all__ = [
    "TokenPayload",
    "UserContext",
    "StandardResponse",
    "PaginatedResponse",
    "ErrorDetail",
    "CCIPException",
    "NotFoundError",
    "UnauthorizedError",
    "ForbiddenError",
    "ConflictError",
    "ValidationError",
    "BHTSClient",
    "CLNtkClient",
    "LookupResult",
    "NormalizeResult",
    "SubsumesResult",
    "TerminologyCoding",
    "TerminologyConcept",
    "TerminologyPHIError",
    "TerminologySettings",
    "TranslateResult",
    "UnifiedTerminologyClient",
    "ValidateCodeResult",
    "assert_phi_free_terminology_input",
]
