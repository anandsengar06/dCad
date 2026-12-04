"""Built-in DEMO project (docs/DEMO_PROJECT.md): a complete sample project built through the real API with the real rule set."""
DEMO_KEY = "mini-uav-v1"
DEMO_NAME = "DEMO - Mini UAV (sample data)"
DEMO_CODE = "DEMO"
DEMO_LINE = "DEMO - sample data made from illustrative inputs. NOT a production file. Never release, build or fly from it."
ILLUSTRATIVE = "illustrative, not datasheet data"
NOT_RELEASABLE = "DEMO_PROJECT_NOT_RELEASABLE"


class DemoError(RuntimeError):
    def __init__(self, code: str, message: str, hint: str = "", status: int = 409):
        super().__init__(f"{code}: {message} {hint}".strip())
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}
