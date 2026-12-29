"""Presentation tokens shared by the native command palette and notifications."""
import sys

ISLAND = {
    'name': 'Shadow', 'bg_canvas': '#0A0A0D', 'bg_card': '#151519',
    'bg_entry': '#101014', 'bg_row': '#151519', 'bg_row_hover': '#24242C',
    'bg_row_active': '#183340', 'border_color': '#313137', 'accent': '#94E2FF',
    'accent_text': '#0A0A0D', 'coral': '#FF9999', 'mint': '#73E4BF',
    'sky': '#94E2FF', 'lavender': '#B9B1FF', 'text_main': '#F6F6F9',
    'text_muted': '#A0A1AE', 'text_dim': '#A0A1AE',
}
# Preserve persisted keys without switching to legacy styles.
THEMES = {key: ISLAND.copy() for key in ('neo_brutalist', 'retro_ivory', 'dark_brutalist')}


def motion_enabled():
    """Honor the Windows client-area animation accessibility preference."""
    if sys.platform == 'win32':
        try:
            import ctypes
            enabled = ctypes.c_int(1)
            if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
                return bool(enabled.value)
        except (AttributeError, OSError):
            pass
    return True
