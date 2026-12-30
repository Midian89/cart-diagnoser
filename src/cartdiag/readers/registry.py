"""Reader registry: the ONLY place reader implementations are
looked up. The vendor-app fallback is imported lazily so the
application builds and runs with the fallback module REMOVED
(architecture rule, V2 spec 6.2); the native reader will register
here the same way when the hardware track lands.
"""

import importlib

_REGISTRY = {
    "fake": ("cartdiag.readers.fake", "FakeReader"),
    "vendor-fallback": ("cartdiag.readers.fallback",
                        "VendorAppFallbackReader"),
}


def available_readers():
    """Reader ids whose implementation imports cleanly right now."""
    out = []
    for rid, (mod, _cls) in _REGISTRY.items():
        try:
            importlib.import_module(mod)
            out.append(rid)
        except Exception:
            continue
    return out


def create_reader(reader_id, **kwargs):
    mod_name, cls_name = _REGISTRY[reader_id]
    module = importlib.import_module(mod_name)
    return getattr(module, cls_name)(**kwargs)
