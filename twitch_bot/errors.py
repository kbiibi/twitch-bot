class UserError(Exception):
    """Safe chat message with an optional, non-secret setup hint for operator logs."""
    def __init__(self, message, *, hint=None):
        super().__init__(message)
        self.hint = hint


class InputError(UserError):
    """Invalid privileged command input; never send its hint to Twitch chat."""


class AutoModError(UserError):
    """AutoMod diagnostics for the operator, never a public chat reply."""


class CategoryError(UserError):
    """Category change failure for the operator console only."""
