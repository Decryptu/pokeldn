"""LDN calls for the selected radio. Every radio, ldnd's included, sits under the bundled library's
`ldn.wlan.create_factory` (pokeldn.ldn.radios.use_from_environment), so these are the library's own."""
import ldn


def __getattr__(name):
    return getattr(ldn, name)
