"""Stand-ins for groq.Groq whose model listing fails as the SDK does: no connection, a revoked key.

The SDK is imported when a fake is used, so the test modules that import this one still load
without it and skip what needs it.
"""

MODELS_URL = "https://api.groq.com/openai/v1/models"
"""Where the model check sends ``client.models.list()``."""


class GroqUnreachable:
    """Listing the models fails as the SDK does without a connection."""

    def __init__(self, **_):
        self.models = self

    def list(self):
        import groq
        import httpx

        raise groq.APIConnectionError(request=httpx.Request("GET", MODELS_URL))


class GroqRejectsKey:
    """Listing the models fails as the SDK does with a revoked key: a 401."""

    def __init__(self, **_):
        self.models = self

    def list(self):
        import groq
        import httpx

        response = httpx.Response(401, request=httpx.Request("GET", MODELS_URL))
        raise groq.AuthenticationError("Invalid API Key", response=response, body=None)
