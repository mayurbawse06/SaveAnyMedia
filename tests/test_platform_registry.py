
import pytest

from app.services.metadata_service import OEMBED_ENDPOINTS
from app.services.platforms.base import BasePlatformAdapter
from app.services.platforms.registry import (
    PlatformAdapterRegistry,
    create_platform_registry,
)
from app.services.platforms.youtube import YouTubeAdapter
from app.services.platforms.instagram import InstagramAdapter
from app.services.platforms.facebook import FacebookAdapter
from app.services.platforms.tiktok import TikTokAdapter
from app.services.platforms.x import XAdapter
from app.services.platforms.pinterest import PinterestAdapter
from app.services.url_service import Platform


EXPECTED_ADAPTERS = {
    Platform.YOUTUBE: YouTubeAdapter,
    Platform.INSTAGRAM: InstagramAdapter,
    Platform.FACEBOOK: FacebookAdapter,
    Platform.TIKTOK: TikTokAdapter,
    Platform.X: XAdapter,
    Platform.PINTEREST: PinterestAdapter,
}


def test_all_platforms_are_registered():
    registry = create_platform_registry()

    assert set(registry.list_registered()) == set(EXPECTED_ADAPTERS)
    assert len(registry.list_registered()) == 6


@pytest.mark.parametrize(
    ("platform", "adapter_class"),
    EXPECTED_ADAPTERS.items(),
)
def test_registry_returns_correct_adapter(platform, adapter_class):
    registry = create_platform_registry()

    adapter = registry.get(platform)

    assert isinstance(adapter, adapter_class)
    assert isinstance(adapter, BasePlatformAdapter)
    assert adapter.platform == platform


def test_duplicate_registration_is_rejected():
    registry = PlatformAdapterRegistry()
    registry.register(YouTubeAdapter())

    with pytest.raises(ValueError, match="Adapter already registered"):
        registry.register(YouTubeAdapter())


def test_unknown_platform_lookup_is_rejected():
    registry = PlatformAdapterRegistry()

    with pytest.raises(ValueError, match="No adapter registered"):
        registry.get(Platform.YOUTUBE)


def test_all_adapters_return_valid_platform_info():
    registry = create_platform_registry()

    for platform in registry.list_registered():
        adapter = registry.get(platform)
        info = adapter.get_platform_info()

        assert info.platform == platform
        assert info.display_name
        assert isinstance(info.capabilities, tuple)


def test_adapter_metadata_support_matches_oembed_configuration():
    registry = create_platform_registry()

    for platform in registry.list_registered():
        info = registry.get(platform).get_platform_info()

        assert info.metadata_supported == (platform in OEMBED_ENDPOINTS)
