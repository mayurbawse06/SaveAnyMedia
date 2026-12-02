from app.services.url_service import Platform
from app.services.platforms.base import (
    AccessLevel,
    BasePlatformAdapter,
    MediaCapability,
    MediaType,
    PlatformInfo,
)


class PinterestAdapter(BasePlatformAdapter):
    """Pinterest platform capability adapter."""

    platform = Platform.PINTEREST
    display_name = "Pinterest"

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
                    note="Media retrieval is not enabled.",
                ),
                MediaCapability(
                    media_type=MediaType.AUDIO,
                    access_level=AccessLevel.UNAVAILABLE,
                    available=False,
                    note="Audio extraction is not enabled.",
                ),
                MediaCapability(
                    media_type=MediaType.IMAGE,
                    access_level=AccessLevel.UNAVAILABLE,
                    available=False,
                    note="Image retrieval is not enabled.",
                ),
                MediaCapability(
                    media_type=MediaType.THUMBNAIL,
                    access_level=AccessLevel.UNAVAILABLE,
                    available=False,
                    note="Thumbnail retrieval is not enabled.",
                ),
            ),
            note="Public metadata is supported through the official oEmbed endpoint.",
        )