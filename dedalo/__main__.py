import sys

ORDENES = ("run", "estado", "gate")


def principal():
    """`dedalo` alone opens the GUI; `dedalo run|estado|gate …` works without a screen."""
    if len(sys.argv) > 1 and sys.argv[1] in ORDENES:
        from .cli import main as cli
        sys.exit(cli(sys.argv[1:]))
    from .app import main
    main()


if __name__ == "__main__":
    principal()
