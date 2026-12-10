"""
Audio Separator Auto-drive by Steve Lasmin
ComfyUI Custom Node Entrypoint

Author:  Steve Lasmin (GitHub: Eklipsis | Comfy Registry: stevelasmin4real)
Contact: real.eclipse@gmail.com
Support: https://boosty.to/stevelasmin
"""

from .audio_separator_auto_drive_by_steve_lasmin import (
    NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
)

WEB_DIRECTORY = "./js"

__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "WEB_DIRECTORY",
]
