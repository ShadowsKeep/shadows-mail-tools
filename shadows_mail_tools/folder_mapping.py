"""Folder mapping presets for common email providers."""
import logging
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# Global folder mapping presets for common providers
FOLDER_MAPPING_PRESETS: Dict[str, Dict[str, str]] = {
    "gmail": {
        "[Gmail]/Sent Mail": "Sent",
        "[Gmail]/All Mail": "Archive",
        "[Gmail]/Drafts": "Drafts",
        "[Gmail]/Spam": "Spam",
        "[Gmail]/Trash": "Trash",
        "[Gmail]/Starred": "Starred",
        "[Gmail]/Important": "Important",
    },
    "outlook": {
        "Sent Items": "Sent",
        "Deleted Items": "Trash",
        "Drafts": "Drafts",
        "Junk Email": "Spam",
        "Archive": "Archive",
    },
    "yahoo": {
        "Bulk Mail": "Spam",
        "Sent": "Sent",
        "Drafts": "Drafts",
        "Trash": "Trash",
        "Archive": "Archive",
    },
}


class FolderMapping:
    """Manages folder name mappings for email migration."""

    def __init__(
        self,
        preset: Optional[str] = None,
        custom_mappings: Optional[Dict[str, str]] = None,
    ):
        """
        Initialize folder mapping.

        Args:
            preset: Preset name (gmail, outlook, yahoo) or None
            custom_mappings: Custom folder mappings to override preset
        """
        self.preset = preset.lower() if preset else None
        self.custom_mappings = custom_mappings or {}
        self._mapping_cache: Dict[str, str] = {}

        # Build mapping from preset and custom overrides
        self._build_mapping()

    def _build_mapping(self) -> None:
        """Build the folder mapping dictionary from preset and custom mappings."""
        self._mapping_cache.clear()

        # Start with preset mappings if specified
        if self.preset and self.preset in FOLDER_MAPPING_PRESETS:
            preset_mappings = FOLDER_MAPPING_PRESETS[self.preset]
            # Normalize keys to lowercase for case-insensitive matching
            for source, dest in preset_mappings.items():
                self._mapping_cache[source.lower()] = dest
            logger.debug(f"Loaded preset mappings for '{self.preset}': {len(preset_mappings)} mappings")
        elif self.preset:
            logger.warning(f"Unknown preset '{self.preset}', ignoring")

        # Apply custom mappings (override preset)
        for source, dest in self.custom_mappings.items():
            self._mapping_cache[source.lower()] = dest
            logger.debug(f"Added custom mapping: '{source}' -> '{dest}'")

    def map_folder(self, folder_name: Optional[str]) -> Optional[str]:
        """
        Map a folder name using preset and custom mappings.

        Args:
            folder_name: Source folder name

        Returns:
            Mapped folder name, or original name if no mapping found
        """
        if not folder_name:
            return folder_name

        # Normalize to lowercase for case-insensitive matching
        normalized = folder_name.lower()

        # Check for exact match
        if normalized in self._mapping_cache:
            mapped = self._mapping_cache[normalized]
            logger.debug(f"Mapped folder '{folder_name}' -> '{mapped}'")
            return mapped

        # No mapping found, return original name
        logger.debug(f"No mapping found for folder '{folder_name}', using original name")
        return folder_name

    def get_all_mappings(self) -> Dict[str, str]:
        """
        Get all current folder mappings.

        Returns:
            Dictionary mapping source folder names (normalized) to destination names
        """
        return self._mapping_cache.copy()

    def add_custom_mapping(self, source: str, destination: str) -> None:
        """
        Add a custom folder mapping.

        Args:
            source: Source folder name
            destination: Destination folder name
        """
        self.custom_mappings[source] = destination
        self._mapping_cache[source.lower()] = destination
        logger.debug(f"Added custom mapping: '{source}' -> '{destination}'")

    def clear_custom_mappings(self) -> None:
        """Clear all custom mappings and rebuild from preset only."""
        self.custom_mappings.clear()
        self._build_mapping()

    @classmethod
    def from_config(
        cls, preset: Optional[str] = None, custom_mappings: Optional[Dict[str, str]] = None
    ) -> "FolderMapping":
        """
        Create FolderMapping from configuration.

        Args:
            preset: Preset name from config
            custom_mappings: Custom mappings from config

        Returns:
            FolderMapping instance
        """
        return cls(preset=preset, custom_mappings=custom_mappings)

    @classmethod
    def get_available_presets(cls) -> list:
        """
        Get list of available preset names.

        Returns:
            List of preset names
        """
        return list(FOLDER_MAPPING_PRESETS.keys())
