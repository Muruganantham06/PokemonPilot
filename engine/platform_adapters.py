from abc import ABC, abstractmethod


class BattleAdapter(ABC):
    """Abstract adapter interface separating battle recognition/control from AI logic."""

    platform: str = "generic"
    uses_structured_data: bool = True

    @abstractmethod
    def capabilities(self):
        raise NotImplementedError


class StructuredLogAdapter(BattleAdapter):
    platform = "web_showdown_log"
    uses_structured_data = True

    def capabilities(self):
        return {
            "platform": self.platform,
            "recognition": "structured_protocol_and_text",
            "can_execute_actions": False,
            "status": "active",
            "notes": "Preferred mode: parses Showdown logs and screen text with zero unauthorized ladder automation.",
        }


class LocalArenaAdapter(BattleAdapter):
    platform = "local_pokemon_showdown_sim"
    uses_structured_data = True

    def capabilities(self):
        return {
            "platform": self.platform,
            "recognition": "exact_battle_stream_state",
            "can_execute_actions": True,
            "status": "active",
            "notes": "Full Suggestion, Semi-Auto, and Full-Auto (1–5 battle limit) supported safely against local bots.",
        }


class DesktopScreenAdapter(BattleAdapter):
    platform = "desktop_screen_capture"
    uses_structured_data = False

    def capabilities(self):
        return {
            "platform": self.platform,
            "recognition": "screen_capture_ocr_fallback",
            "can_execute_actions": False,
            "status": "requires_os_permissions",
            "notes": "Interface reserved for optional OS screen-capture/OCR fallback; not active without local desktop permissions.",
        }


class AndroidAccessibilityAdapter(BattleAdapter):
    platform = "android_accessibility"
    uses_structured_data = False

    def capabilities(self):
        return {
            "platform": self.platform,
            "recognition": "mediaprojection_ocr_fallback",
            "can_execute_actions": False,
            "status": "requires_android_service",
            "notes": "Interface reserved for native Android companion app with MediaProjection & Accessibility permissions.",
        }


def list_adapters():
    return [
        StructuredLogAdapter().capabilities(),
        LocalArenaAdapter().capabilities(),
        DesktopScreenAdapter().capabilities(),
        AndroidAccessibilityAdapter().capabilities(),
    ]
