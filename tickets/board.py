"""Write the ticket board in tickets/README.md.

The folder of a ticket is its status, and its "Depends on" line is the only
place for dependencies. Run this after adding, moving or renaming a ticket:

    python3 tickets/board.py           # update the README
    python3 tickets/board.py --check   # change nothing, fail if it is outdated (CI)
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

TICKETS = Path(__file__).resolve().parent
STATUSES = ("backlog", "todo", "done")
START, END = "<!-- board:start -->", "<!-- board:end -->"


class BoardError(Exception):
    """A ticket or the README needs fixing by a person."""


@dataclass(frozen=True)
class Ticket:
    number: int
    title: str
    status: str
    depends_on: tuple[int, ...]
    built_by: str

    @property
    def name(self) -> str:
        return f"NL-{self.number}"


def read_ticket(path: Path, status: str) -> Ticket:
    where = f"{status}/{path.name}"
    if not re.fullmatch(r"NL-[1-9]\d*\.md", path.name):
        raise BoardError(f"{where}: a ticket file must be named like NL-12.md")
    text = path.read_text(encoding="utf-8")
    heading = re.match(r"# (NL-\d+): (\S.*)", text)
    if not heading or heading[1] != path.stem:
        raise BoardError(f"{where}: the first line must be '# {path.stem}: Title'")
    facts = re.search(r"^\*\*Type:\*\* .+? · \*\*Depends on:\*\* (.+?) · \*\*Built by:\*\* (.+)$", text, re.M)
    if not facts:
        raise BoardError(f"{where}: needs a '**Type:** … · **Depends on:** … · **Built by:** …' line")
    depends = facts[1].strip()
    if depends != "–" and not re.fullmatch(r"NL-\d+(, NL-\d+)*", depends):
        raise BoardError(f"{where}: 'Depends on' must be '–' or a list like 'NL-2, NL-11', not '{depends}'")
    return Ticket(
        number=int(path.stem[3:]),
        title=heading[2].strip(),
        status=status,
        depends_on=tuple(sorted(int(n) for n in re.findall(r"NL-(\d+)", depends))),
        built_by=re.sub(r"\s*\(.*\)$", "", facts[2].strip()),  # the reason in brackets stays in the ticket
    )


def load(folder: Path) -> dict[int, Ticket]:
    """All tickets by number, checked."""
    for path in sorted(folder.rglob("NL-*.md")):
        if path.parent.parent != folder or path.parent.name not in STATUSES:
            raise BoardError(f"{path.relative_to(folder)}: move it into {', '.join(STATUSES[:-1])} or {STATUSES[-1]}")
    tickets: dict[int, Ticket] = {}
    for status in STATUSES:
        for path in sorted((folder / status).glob("*.md")):
            ticket = read_ticket(path, status)
            if ticket.number in tickets:
                raise BoardError(f"{ticket.name} is in both {tickets[ticket.number].status}/ and {status}/")
            tickets[ticket.number] = ticket
    tickets = dict(sorted(tickets.items()))
    check_dependencies(tickets)
    return tickets


def check_dependencies(tickets: dict[int, Ticket]) -> None:
    for ticket in tickets.values():
        for number in ticket.depends_on:
            if number not in tickets:
                raise BoardError(f"{ticket.name} depends on NL-{number}, which does not exist")
    # Remove tickets whose dependencies are all removed. What is left contains a cycle.
    left = dict(tickets)
    while free := [n for n, t in left.items() if not any(d in left for d in t.depends_on)]:
        for number in free:
            del left[number]
    if left:
        raise BoardError(f"Circular dependency among or before: {', '.join(t.name for t in left.values())}")
    for ticket in tickets.values():
        waiting = open_dependencies(ticket, tickets)
        if ticket.status == "done" and waiting:
            raise BoardError(f"{ticket.name} is done but depends on open tickets: {', '.join(waiting)}")


def open_dependencies(ticket: Ticket, tickets: dict[int, Ticket]) -> list[str]:
    return [tickets[n].name for n in ticket.depends_on if tickets[n].status != "done"]


def link(ticket: Ticket) -> str:
    return f"[{ticket.name}]({ticket.status}/{ticket.name}.md)"


def table(rows: list[Ticket], tickets: dict[int, Ticket], with_state: bool) -> str:
    if not rows:
        return "None."
    header = ["Ticket", "Title", "Depends on", "Built by"] + (["Can start"] if with_state else [])
    lines = [header, ["---"] * len(header)]
    for ticket in rows:
        depends = ", ".join(link(tickets[n]) for n in ticket.depends_on) or "–"
        line = [link(ticket), ticket.title.replace("|", "\\|"), depends, ticket.built_by.replace("|", "\\|")]
        if with_state:
            waiting = open_dependencies(ticket, tickets)
            line.append(f"Waiting for {', '.join(waiting)}" if waiting else "Ready")
        lines.append(line)
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def diagram(tickets: dict[int, Ticket]) -> str:
    edges = [(d, t.number) for t in tickets.values() for d in t.depends_on]
    if not edges:
        return "No ticket depends on another."
    linked = {number for edge in edges for number in edge}
    lines = ["```mermaid", "graph LR"]
    for number in sorted(linked):
        title = tickets[number].title
        for char, code in (("#", "#35;"), ('"', "#quot;"), ("<", "#lt;"), (">", "#gt;"), ("`", "#96;")):
            title = title.replace(char, code)
        lines.append(f'  NL{number}["NL-{number}<br/>{title}"]:::{tickets[number].status}')
    lines += [f"  NL{before} --> NL{after}" for before, after in edges]
    lines += [
        "  classDef done fill:#d3f0d9,stroke:#2f7d43,color:#12351c",
        "  classDef todo fill:#ffe3a8,stroke:#a86a00,color:#3d2700",
        "  classDef backlog fill:#e4e6ea,stroke:#6b7280,color:#1f2937",
        "```",
    ]
    text = "An arrow points from a ticket to the ones that need it. Green is done, yellow is to do, grey is backlog.\n\n"
    text += "\n".join(lines)
    alone = [link(t) for n, t in tickets.items() if n not in linked]
    return text + (f"\n\nNot linked to another ticket: {', '.join(alone)}." if alone else "")


def render(tickets: dict[int, Ticket]) -> str:
    todo, backlog, done = ([t for t in tickets.values() if t.status == s] for s in ("todo", "backlog", "done"))
    return "\n\n".join([
        "<!-- Written by tickets/board.py. Do not edit by hand. -->",
        f"## To do ({len(todo)})", table(todo, tickets, True),
        f"## Backlog ({len(backlog)})", table(backlog, tickets, True),
        "## Dependencies", diagram(tickets),
        f"## Done ({len(done)})",
        "<details>\n<summary>Show finished tickets</summary>", table(done, tickets, False), "</details>",
    ])


def updated(readme: str, board: str) -> str:
    """The README with a new board. Everything outside the markers stays the same."""
    if readme.count(START) != 1 or readme.count(END) != 1 or readme.index(START) > readme.index(END):
        raise BoardError(f"README.md needs one {START} line followed by one {END} line")
    before, rest = readme.split(START)
    return f"{before}{START}\n{board}\n{END}{rest.split(END)[1]}"


def main(argv: list[str] | None = None, folder: Path = TICKETS) -> int:
    parser = argparse.ArgumentParser(description="Write the ticket board in tickets/README.md.")
    parser.add_argument("--check", action="store_true", help="change nothing, fail if the board is outdated")
    args = parser.parse_args(argv)
    path = folder / "README.md"
    try:
        old = path.read_text(encoding="utf-8")
        new = updated(old, render(load(folder)))
    except BoardError as error:
        print(error, file=sys.stderr)
        return 1
    if new == old:
        print("The ticket board is up to date.")
        return 0
    if args.check:
        print("The ticket board is outdated. Run: python3 tickets/board.py", file=sys.stderr)
        return 1
    path.write_text(new, encoding="utf-8")
    print("Updated tickets/README.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
