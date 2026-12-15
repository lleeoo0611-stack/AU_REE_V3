"""Current command dispatch. Historical flags are lazy compatibility routes only."""

import sys


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("research", "-h", "--help"):
        from .research_cli import COMMANDS, run
        operations = args[1:] if args[:1] == ["research"] else args
        if (not operations or operations[0] in (*COMMANDS, "-h", "--help")) and "--profile" not in operations:
            return run(operations)
    from .archive_cli import main as frozen
    return frozen(args[1:] if args[:1] == ["legacy"] else args)
