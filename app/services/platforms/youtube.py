from app.services.url_service import Platform
from app.services.platforms.base import (
    AccessLevel,
    BasePlatformAdapter,
    MediaCapability,
    MediaType,
    PlatformInfo,
)


class YouTubeAdapter(BasePlatformAdapter):
    """YouTube platform capability adapter."""

    platform = Platform.YOUTUBE
    display_name = "YouTube"

    def get_platform_info(self) -> PlatformInfo:
        return PlatformInfo(
            platform=self.platform,
            display_name=self.display_name,
            metadata_supported=True,
            authentication_required=False,
            capabilities=(
                MediaCapability(
                    media_type=MediaType.VIDEO,
                    access_level=AccessLevel.UNAVAILABLE,
                    available=False,
                    note="Direct downloading is not enabled.",
                ),
                MediaCapability(
                    media_type=MediaType.AUDIO,
                    access_level=AccessLevel.UNAVAILABLE,
                    available=False,
                    note="Direct audio extraction is not enabled.",
                ),
                MediaCapability(
                    media_type=MediaType.THUMBNAIL,
                    access_level=AccessLevel.PUBLIC,
                    available=True,
                    note="Availability must be verified before retrieval.",
                ),
            ),
            note="Public metadata is supported through the official oEmbed endpoint.",
        )