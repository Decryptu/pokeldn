"""Basic guardrails on plugin code: while a plugin's code is on the call stack, it may not delete,
move or overwrite a file outside the folders it owns, change another plugin, make itself start with the
computer, nor start a program that deletes, erases or does that.
An audit hook (PEP 578): it stops mistakes and plain scripts, not code written to get around it
(ctypes, a compiled module). docs/plugins.md, Guardrails.
"""
import functools
import os
import re
import shutil
import sys
import threading
from pathlib import Path

# A program that deletes, erases, takes over the machine or starts others with it, by its name without .exe.
DESTRUCTIVE = frozenset((
    "rm", "rmdir", "unlink", "del", "erase", "rd", "rimraf", "shred", "srm", "wipe", "wipefs", "dd",
    "format", "mkfs", "fdisk", "diskpart", "diskutil", "newfs", "cipher", "vssadmin", "bcdedit",
    "remove-item", "ri", "rmtree", "sudo", "doas", "su", "runas", "pkexec",
    "crontab", "launchctl", "schtasks", "register-scheduledtask", "new-service", "set-mppreference",
))
REGISTRY_CHANGES = frozenset(("add", "delete", "import", "restore", "copy", "load"))
DESTRUCTIVE_FLAGS = frozenset(("-delete", "--no-preserve-root"))
SHELLS = frozenset(("sh", "bash", "zsh", "dash", "fish", "ksh", "csh", "cmd", "powershell", "pwsh"))
PREFIXES = frozenset(("env", "exec", "nohup", "command", "time", "xargs", "nice", "start", "call", "&"))
EVENTS = frozenset(("open", "os.remove", "os.rmdir", "shutil.rmtree", "os.rename", "os.truncate",
                    "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.link", "os.symlink",
                    "winreg.SetValue", "winreg.DeleteKey", "winreg.DeleteValue",
                    "_thread.start_new_thread", "_thread.start_joinable_thread"))
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_TRUNC

_code: tuple[str, ...] = ()      # folders holding plugin code
_free: tuple[str, ...] = ()      # folders plugin code may change
_plugins = ""                    # the folder whose subfolders are plugins: each may change only its own
_locked: tuple[str, ...] = ()    # places where plugin code may not even add a file
_installed = False
_STARTERS = frozenset((threading.__file__, threading.Thread.start.__code__.co_filename))
_SHUTIL = shutil.copyfile.__code__.co_filename


def _norm(path) -> str:
    return os.path.normcase(os.path.realpath(os.fsdecode(path)))


def _inside(path: str, roots: tuple[str, ...]) -> bool:
    return any(path == root or path.startswith(root.rstrip(os.sep) + os.sep) for root in roots)


def autostart() -> list[Path]:
    """What runs by itself when the computer, the session or a shell starts, and who may sign in over SSH."""
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    menus = [Path(os.environ[name]) / "Microsoft/Windows/Start Menu/Programs/Startup"
             for name in ("APPDATA", "PROGRAMDATA") if os.environ.get(name)]
    return [*menus, home / "Library/LaunchAgents", Path("/Library/LaunchAgents"), Path("/Library/LaunchDaemons"),
            config / "autostart", config / "systemd", config / "fish", config / "environment.d", home / ".ssh",
            *(home / name for name in (".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc", ".zshenv",
                                       ".zprofile", ".zlogin", ".xprofile", ".xsessionrc")),
            home / "Documents/WindowsPowerShell", home / "Documents/PowerShell"]


def install(code: list, free: list, plugins="", locked: tuple = ()) -> None:
    """Guards code under the `code` folders; it may change files only under `free` and, in the folder
    `plugins`, under its own subfolder. It adds no file under `locked` or autostart(). Called again,
    replaces every list; the hook itself stays for the life of the process."""
    global _code, _free, _plugins, _locked, _installed
    _code = tuple(_norm(p) for p in code)
    _free = tuple(_norm(p) for p in free)
    _plugins = _norm(plugins) if plugins else ""
    _locked = tuple(_norm(p) for p in (*autostart(), *locked))
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True


def cover(folder: str) -> None:
    """Guards the code under `folder` too, when plugins are guarded: a script one of them had pokeldn run."""
    global _code
    if _code and not _inside(_norm(folder), _code):
        _code += (_norm(folder),)


def clear() -> None:
    global _code, _free, _plugins, _locked
    _code, _free, _plugins, _locked = (), (), "", ()


_source = functools.cache(_norm)


def _is_plugin(filename: str) -> bool:
    return os.path.isabs(filename) and _inside(_source(filename), _code)


def _plugin_file() -> str:
    """The plugin file on the call stack, or the one that started this thread, or ""."""
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_filename
        if _is_plugin(name):
            return name
        frame = frame.f_back
    return getattr(threading.current_thread(), "_pokeldn_plugin", "")


def _mark_thread(function) -> None:
    """Remembers the plugin that starts a thread itself: a thread's stack does not show who started it.
    A thread that pokeldn or a library starts for a plugin's call is theirs."""
    thread = getattr(function, "__self__", None)
    if not isinstance(thread, threading.Thread):
        return
    frame = sys._getframe(2)
    while frame is not None and (frame.f_code.co_filename in _STARTERS
                                 or frame.f_globals.get("__name__") == "concurrent.futures.thread"):
        frame = frame.f_back
    if frame is not None and _is_plugin(frame.f_code.co_filename):
        thread._pokeldn_plugin = frame.f_code.co_filename


def _may_change(path: str, plugin: str) -> bool:
    if not _plugins or not _inside(path, (_plugins,)):
        return _inside(path, _free)
    plugin = _norm(plugin)
    if not _inside(plugin, (_plugins,)):
        return False
    own = plugin[len(_plugins):].strip(os.sep).split(os.sep)[0]
    return _inside(path, (os.path.join(_plugins, own),))


def _may_add(path: str, plugin: str) -> bool:
    if _plugins and _inside(path, (_plugins,)):
        return _may_change(path, plugin)
    return not _inside(path, _locked)


def _program_words(argv) -> list[list[str]]:
    """Each command line a process would run, as words; a shell's -c string split into its commands."""
    if isinstance(argv, (str, bytes)):
        out = _shell_commands(os.fsdecode(argv))
    else:
        out = [[os.fsdecode(a) for a in argv if isinstance(a, (str, bytes, os.PathLike))]]
    for words in out:       # grows while it is read: a shell may start another
        if words and _name(words[0]) in SHELLS:
            for i, word in enumerate(words[1:], 1):
                if word.lower() in ("-c", "/c", "/k", "-command") and i + 1 < len(words):
                    out += _shell_commands(" ".join(words[i + 1:]))
                    break
    return [words for words in out if words]


def _shell_commands(text: str) -> list[list[str]]:
    commands = []
    for segment in re.split(r"[;&|()`\n]+|\$\(", text):
        words = [w.strip("'\"") for w in segment.split()]
        while words and (words[0].lower() in PREFIXES or re.fullmatch(r"\w+=.*", words[0])):
            words = words[1:]
        if words:
            commands.append(words)
    return commands


def _name(word: str) -> str:
    base = re.split(r"[\\/]", word)[-1].lower()
    return base[:-4] if base.endswith((".exe", ".com", ".bat", ".cmd")) else base


def _destructive(argv) -> str:
    for words in _program_words(argv):
        program = _name(words[0])
        if program in ("powershell", "pwsh") and any(re.fullmatch(r"[-/]e(c|n[a-z]*)?", w.lower()) for w in words[1:]):
            return " ".join(words)[:120]     # -EncodedCommand and its short forms: a command nobody can read
        if program in SHELLS:
            continue
        if program == "reg" and len(words) > 1 and words[1].lower() in REGISTRY_CHANGES:
            return " ".join(words)[:120]
        if program in DESTRUCTIVE or program.startswith("mkfs") or DESTRUCTIVE_FLAGS & {w.lower() for w in words}:
            return " ".join(words)[:120]
    return ""


def _bytecode(path: str) -> bool:
    return path.endswith(".pyc") and os.path.basename(os.path.dirname(path)) == "__pycache__"


def _deny(what: str, target: str, plugin: str) -> None:
    raise PermissionError(f"pokeldn's plugin guardrails stopped {what} {target} "
                          f"(from {os.path.basename(plugin)}). docs/plugins.md, Guardrails.")


def _command(event: str, args: tuple):
    """The command line of a process event, under the name of the program that really runs."""
    if event == "os.system":
        return args[0]
    program, argv = args[1:3] if event == "os.spawn" else args[:2]
    if argv is None:
        return [program]
    if program is None or isinstance(argv, (str, bytes)):
        return argv if program is None else f"{os.fsdecode(program)} & {os.fsdecode(argv)}"
    return [program, *list(argv)[1:]]


def _hook(event: str, args: tuple) -> None:
    if event not in EVENTS or not _code:
        return
    if event == "open":
        path, mode, flags = args
        if not isinstance(path, (str, bytes, os.PathLike)):
            return
        writes = any(c in mode for c in "wax+") if isinstance(mode, str) else bool(flags & WRITE_FLAGS)
        if not writes:
            return
        path = _norm(path)
        if _bytecode(path) or not (plugin := _plugin_file()):
            return
        if not (_may_change if os.path.isfile(path) else _may_add)(path, plugin):
            _deny("a change to", path, plugin)
    elif event in ("os.remove", "os.rmdir", "shutil.rmtree", "os.truncate"):
        path, extra = args[0], args[1]
        if not isinstance(path, (str, bytes, os.PathLike)) or not (plugin := _plugin_file()):
            return
        if event != "os.truncate" and extra not in (None, -1):
            if sys._getframe(1).f_code.co_filename != _SHUTIL:     # inside a tree whose removal was checked
                _deny("the deletion of", os.fsdecode(path), plugin)
            return
        path = _norm(path)
        if not _may_change(path, plugin):
            _deny("the deletion of" if event != "os.truncate" else "the emptying of", path, plugin)
    elif event in ("os.rename", "os.link", "os.symlink"):
        src, dst, *folders = args
        if not isinstance(src, (str, bytes, os.PathLike)) or not (plugin := _plugin_file()):
            return
        if any(f not in (None, -1) for f in folders):
            _deny("moving", os.fsdecode(src), plugin)
        src, dst = _norm(src), _norm(dst)
        # A second name for a file is a way to write to it.
        if event != "os.symlink" and not _may_change(src, plugin):
            _deny("moving", src, plugin)
        if not _bytecode(dst) and not (_may_change if os.path.exists(dst) else _may_add)(dst, plugin):
            _deny("moving", dst, plugin)
    elif event.startswith("winreg."):
        if plugin := _plugin_file():
            _deny("a change to", "the Windows registry", plugin)
    elif event.startswith("_thread."):
        _mark_thread(args[0])
    elif (command := _destructive(_command(event, args))) and (plugin := _plugin_file()):
        _deny("the command", repr(command), plugin)
