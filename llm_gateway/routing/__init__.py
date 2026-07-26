"""Model → provider routing.

The chain runs an ordered list of routers, each of which appends candidate
provider matches to the context. Higher-priority candidates win; when the
first candidate's keypool is exhausted, dispatch tries the next.
"""
from .base import Candidate, RequestContext, Router
from .chain import RouterChain
from .exact import ExactRouter
from .fallback import FallbackRouter
from .prefix import PrefixRouter
from .regex import RegexRouter

__all__ = [
    "Candidate",
    "RequestContext",
    "Router",
    "RouterChain",
    "ExactRouter",
    "FallbackRouter",
    "PrefixRouter",
    "RegexRouter",
]


def default_chain() -> RouterChain:
    """The standard pipeline order."""
    return RouterChain([
        ExactRouter(),
        PrefixRouter(),
        RegexRouter(),
        FallbackRouter(),
    ])
