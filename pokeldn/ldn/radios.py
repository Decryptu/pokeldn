"""Radio selection: esp32, the Windows USB Wi-Fi adapter through ldnd, or a plugin (docs/hardware_adapters.md).
Unset, the calls go to a Linux card through nl80211.
"""
import os
import sys
from dataclasses import dataclass

BUILTIN = ("esp32", "ldnd")
RENAMED = {"ldnrs": "ldnd"}     # settings saved before ldnd replaced ldnrs


@dataclass(frozen=True)
class Choice:
    scheme: str
    label: str


def choices():
    from pokeldn import plugins
    return ([Choice("ldnd", "USB Wi-Fi adapter (Windows)")] if sys.platform == "win32" else []) + plugins.radios()


def radio(scheme):
    return next((r for r in choices() if r.scheme == RENAMED.get(scheme, scheme)), None)


def join_timeout(seconds):
    # A USB adapter's Linux driver can take 30 s to set up before LDN authentication (docs/hardware_adapters.md).
    return max(seconds, 90) if selected() == "ldnd" else seconds


def selected() -> str | None:
    """The scheme POKELDN_RADIO names, or None for the kernel's nl80211."""
    spec = os.environ.get("POKELDN_RADIO", "")
    if ":" not in spec:
        return None
    scheme = spec.split(":", 1)[0]
    return RENAMED.get(scheme, scheme)


def use_from_environment(log=print) -> None:
    """Installs the radio POKELDN_RADIO names before the first LDN call (ldn.wlan.create_factory)."""
    scheme = selected()
    if scheme is None:
        return
    if scheme == "ldnd":
        from pokeldn.ldn import ldnd
        ldnd.use()
        return
    if scheme == "esp32":
        from pokeldn.ldn.esp32_wlan import use_from_environment as esp32
        esp32(log=log)
        return
    from pokeldn import plugins
    radio = plugins.radio(scheme)
    if radio is None:
        raise RuntimeError(f"POKELDN_RADIO={scheme}:... names no radio; a plugin adds it, and it must be "
                           f"enabled in Settings or named in POKELDN_PLUGINS")
    radio.install(os.environ["POKELDN_RADIO"].split(":", 1)[1], log)
