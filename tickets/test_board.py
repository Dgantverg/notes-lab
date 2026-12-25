"""Tests for the ticket board. They use temporary tickets, not the real ones."""

import pytest

import board

README = f"# Tickets\n\nIntro\n\n{board.START}\n{board.END}\n\n## Rules\n"


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "README.md").write_text(README, encoding="utf-8")
    return tmp_path


def add(folder, status, number, depends="–", title="Title", heading=None):
    path = folder / status / f"NL-{number}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        f"# {heading or f'NL-{number}'}: {title}\n\n"
        f"**Type:** Bug · **Depends on:** {depends} · **Built by:** Factory (a reason)\n",
        encoding="utf-8",
    )
    return path


def readme(folder):
    return (folder / "README.md").read_text(encoding="utf-8")


def test_board_groups_tickets_and_shows_what_can_start(folder):
    add(folder, "done", 1)
    add(folder, "todo", 2, "NL-1")
    add(folder, "backlog", 3, "NL-1, NL-2")
    assert board.main([], folder) == 0
    text = readme(folder)
    assert "| [NL-2](todo/NL-2.md) | Title | [NL-1](done/NL-1.md) | Factory | Ready |" in text
    assert "| Factory | Waiting for NL-2 |" in text
    assert text.index("## To do (1)") < text.index("## Backlog (1)") < text.index("## Done (1)")


def test_diagram_has_arrows_status_and_unlinked_tickets(folder):
    add(folder, "done", 1)
    add(folder, "todo", 2, "NL-1")
    add(folder, "backlog", 3)
    text = board.diagram(board.load(folder))
    assert "NL1 --> NL2" in text
    assert ":::done" in text and ":::todo" in text
    assert "NL3[" not in text and "Not linked to another ticket: [NL-3](backlog/NL-3.md)." in text


def test_tickets_are_sorted_by_number(folder):
    for number in (10, 2, 1):
        add(folder, "todo", number)
    assert list(board.load(folder)) == [1, 2, 10]


def test_special_characters_do_not_break_the_table_or_diagram(folder):
    add(folder, "done", 1, title='A | "b" <c> #d')
    add(folder, "todo", 2, "NL-1")
    text = board.render(board.load(folder))
    assert 'A \\| "b" <c> #d |' in text
    assert 'A | #quot;b#quot; #lt;c#gt; #35;d"]' in text


def test_empty_folders_are_fine(folder):
    assert board.main([], folder) == 0
    assert "## To do (0)\n\nNone." in readme(folder)


def test_only_the_board_changes_and_a_second_run_changes_nothing(folder):
    add(folder, "todo", 1)
    board.main([], folder)
    first = readme(folder)
    assert first.startswith("# Tickets\n\nIntro\n\n") and first.endswith("\n\n## Rules\n")
    board.main([], folder)
    assert readme(folder) == first


def test_check_fails_on_an_outdated_board_and_never_writes(folder, capsys):
    path = add(folder, "todo", 1)
    assert board.main(["--check"], folder) == 1
    assert readme(folder) == README and "outdated" in capsys.readouterr().err
    board.main([], folder)
    assert board.main(["--check"], folder) == 0
    (folder / "done").mkdir()
    path.rename(folder / "done" / path.name)
    assert board.main(["--check"], folder) == 1


def outside(folder):
    add(folder, "todo", 1).rename(folder / "NL-1.md")


def unknown_folder(folder):
    add(folder, "later", 1)


def duplicate(folder):
    add(folder, "todo", 1)
    add(folder, "done", 1)


def wrong_heading(folder):
    add(folder, "todo", 1, heading="NL-2")


def wrong_file_name(folder):
    add(folder, "todo", 1).rename(folder / "todo" / "idea.md")


def no_facts(folder):
    add(folder, "todo", 1).write_text("# NL-1: Title\n", encoding="utf-8")


def unclear_dependency(folder):
    add(folder, "todo", 1, "the login work")


def unknown_dependency(folder):
    add(folder, "todo", 1, "NL-9")


def cycle(folder):
    add(folder, "todo", 1, "NL-2")
    add(folder, "todo", 2, "NL-1")


def done_before_its_dependency(folder):
    add(folder, "todo", 1)
    add(folder, "done", 2, "NL-1")


def no_markers(folder):
    (folder / "README.md").write_text("# Tickets\n", encoding="utf-8")


@pytest.mark.parametrize("problem, message", [
    (outside, "move it into"),
    (unknown_folder, "move it into"),
    (duplicate, "in both"),
    (wrong_heading, "first line"),
    (wrong_file_name, "must be named"),
    (no_facts, "needs a"),
    (unclear_dependency, "must be '–' or a list"),
    (unknown_dependency, "does not exist"),
    (cycle, "Circular"),
    (done_before_its_dependency, "depends on open tickets: NL-1"),
    (no_markers, "README.md needs"),
])
def test_problems_are_reported_and_nothing_is_written(folder, capsys, problem, message):
    problem(folder)
    before = readme(folder)
    assert board.main([], folder) == 1
    assert message in capsys.readouterr().err
    assert readme(folder) == before
