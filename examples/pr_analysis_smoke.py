import pickle


def load_untrusted_payload(payload: bytes) -> object:
    """Demonstrate an unsafe deserialization pattern."""
    return pickle.loads(payload)
