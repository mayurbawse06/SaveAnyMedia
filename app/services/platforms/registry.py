
from app.services.url_service import Platform
from app.services.platforms.base import BasePlatformAdapter
from app.services.platforms.youtube import YouTubeAdapter
from app.services.platforms.instagram import InstagramAdapter
from app.services.platforms.facebook import FacebookAdapter
from app.services.platforms.tiktok import TikTokAdapter
from app.services.platforms.x import XAdapter
from app.services.platforms.pinterest import PinterestAdapter


class PlatformAdapterRegistry:
    """Central registry for supported social-media platform adapters."""

    def __init__(self) -> None:
        self._adapters: dict[Platform, BasePlatformAdapter] = {}

    def register(self, adapter: BasePlatformAdapter) -> None:
        """Register an adapter for its declared platform."""
        if adapter.platform in self._adapters:
            raise ValueError(
                f"Adapter already registered for {adapter.platform.value}"
            )

        self._adapters[adapter.platform] = adapter

    def get(self, platform: Platform) -> BasePlatformAdapter:
        """Retrieve the adapter associated with a platform."""
        try:
            return self._adapters[platform]
        except KeyError as exc:
            raise ValueError(
                f"No adapter registered for {platform.value}"
            ) from exc

    def is_registered(self, platform: Platform) -> bool:
        """Check whether a platform adapter is registered."""
        return platform in self._adapters

    def list_registered(self) -> list[Platform]:
        """Return all registered platforms."""
        return list(self._adapters.keys())


def create_platform_registry() -> PlatformAdapterRegistry:
    """Create and populate the platform adapter registry."""
    registry = PlatformAdapterRegistry()

    adapters = (
        YouTubeAdapter(),
        InstagramAdapter(),
        FacebookAdapter(),
        TikTokAdapter(),
        XAdapter(),
        PinterestAdapter(),
    )

    for adapter in adapters:
        registry.register(adapter)

    return registry
