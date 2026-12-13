"""Resume a sealed acquisition against late PDF additions without silently reusing title results."""

from geo_fetch import read, base
from geo_scope import run as scan
from geo_expand import expand
from geo_related import close_scopes
from geo_register import read_native
from geo_project import run as project


def refresh():
    prior = read(base / "verified-groups.json")
    scan()
    expand()
    scopes = close_scopes()

    def requests(x):
        return sorted({t for a in [x, *x["schedules"]] for t in a["titles"]})

    new = [p for p, x in scopes.items() if requests(prior[p]) != requests(x)]
    if new:
        raise ValueError("new title scope: refresh geo_expand and geo_related before projection " + str(new))
    read_native()
    project()


if __name__ == "__main__":
    refresh()
