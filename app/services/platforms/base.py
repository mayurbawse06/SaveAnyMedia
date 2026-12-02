
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum

from app.services.url_service import Platform


class MediaType(StrEnum):
    VIDEO = "video"
    AUDIO = "audio"
    IMAGE = "image"
    THUMBNAIL = "thumbnail"


class AccessLevel(StrEnum):
    PUBLIC = "public"
    AUTHENTICATED = "authenticated"
    CREATOR_AUTHORIZED = "creator_authorized"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class MediaCapability:
    """Describes a platform's permitted media access capabilities."""

    media_type: MediaType
    access_level: AccessLevel
    available: bool
    note: str


@dataclass(frozen=True)
class PlatformInfo:
    """Platform identity and integration status."""

    platform: Platform
    display_name: str
    metadata_supported: bool
    authentication_required: bool
    capabilities: tuple[MediaCapability, ...]
    note: str


class BasePlatformAdapter(ABC):
    """Common interface implemented by every platform adapter."""

    platform: Platform
    display_name: str

    @abstractmethod
    def get_platform_info(self) -> PlatformInfo:
        """Return the platform's current integration capabilities."""
        raise NotImplementedError
