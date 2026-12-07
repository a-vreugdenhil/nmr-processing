"""The anonymizer (tested on made-up names) and a guard that the real test data are anonymous."""
from pathlib import Path

import pytest

from nmrproc.anonymize import anonymize, main

TESTDATA = Path(__file__).resolve().parent.parent / "testdata"

ACQUS = (
    "##TITLE= Parameter file, TopSpin 4.4.0\r\n##JCAMPDX= 5.0\r\n##OWNER= jdoe\r\n"
    "$$ 2024-01-02 10:11:12.345 -0500  jdoe@LAB-PC-01\r\n"
    "$$ C:/Bruker/TopSpin4.4.0/data/Smith Group/nmr/Compound Seven/10/acqus\r\n"
    "##$NAME= <Compound Seven>\r\n##$SFO1= 400.13\r\n##$TD= 65536\r\n##END=\r\n"
)
AUDIT = (
    "##TITLE= Audit trail, TopSpin 4.4.0\r\n##OWNER= root\r\n"
    "$$ /root/.topspin-LABCONFIG/local_acqu/Compound Seven/10/audita.txt\r\n"
    "(   1,<2024-01-02T15:10:00+0000>,<LAB-PC-01\\jdoe>,<LAB-PC-01>,<go4>,<TopSpin 4.4.0>,\r\n"
    "      <created by zg on 'Avance' (LAB-PC-01) by user 'LAB-PC-01\\jdoe'>)\r\n"
    "       <ICON-NMR User ID: Smith Group>\r\n##END=\r\n"
)
NAMES = ("jdoe", "LAB-PC-01", "Smith Group", "Compound Seven", "LABCONFIG")


def make_experiment(root: Path, fid: bytes = b"\x00\x01\x02\x03 raw numbers \xff\xfe") -> Path:
    exp = root / "sample-folder" / "10"
    exp.mkdir(parents=True)
    (exp / "acqus").write_bytes(ACQUS.encode())
    (exp / "audita.txt").write_bytes(AUDIT.encode())
    (exp / "fid").write_bytes(fid)
    return exp


def all_text(root: Path) -> str:
    return "".join(p.read_bytes().decode("latin-1") for p in root.rglob("*")
                   if p.is_file() and p.name != "fid")


def test_names_are_replaced_everywhere_with_neutral_placeholders(tmp_path):
    exp = make_experiment(tmp_path)
    report = anonymize([tmp_path])
    assert report.clean and report.changed
    text = all_text(tmp_path)
    assert not any(name.lower() in text.lower() for name in NAMES)
    acqus = (exp / "acqus").read_bytes().decode()
    assert "$$ 2024-01-02 10:11:12.345 -0500  user@instrument\r\n" in acqus
    assert "/data/user/nmr/sample/10/acqus" in acqus and "##$NAME= <sample>" in acqus
    audit = (exp / "audita.txt").read_bytes().decode()
    assert "<instrument\\user>" in audit and "/root/.topspin-instrument/local_acqu/sample/10" in audit
    assert "ICON-NMR User ID: user" in audit and "##OWNER= root" in audit  # 'root' is harmless


def test_everything_else_is_untouched_byte_for_byte(tmp_path):
    exp = make_experiment(tmp_path, fid=b"\x00\xff data that mentions nothing")
    before = (exp / "fid").read_bytes()
    anonymize([tmp_path])
    assert (exp / "fid").read_bytes() == before  # numerical data are never edited
    acqus = (exp / "acqus").read_bytes()
    assert acqus.count(b"\r\n") == ACQUS.count("\r\n") and b"\r\n" in acqus  # line endings kept
    assert b"##$SFO1= 400.13\r\n##$TD= 65536\r\n##END=" in acqus  # parameters unchanged


def test_running_it_twice_changes_nothing_more(tmp_path):
    make_experiment(tmp_path)
    anonymize([tmp_path])
    snapshot = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    second = anonymize([tmp_path])
    assert second.clean and not second.changed and not second.tokens
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == snapshot


def test_dry_run_reports_but_writes_nothing(tmp_path):
    make_experiment(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    report = anonymize([tmp_path], dry_run=True)
    assert report.changed and report.tokens
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_a_name_inside_a_binary_file_is_reported_not_edited(tmp_path):
    exp = make_experiment(tmp_path, fid=b"\x00\x01 the account jdoe sneaked into the data \x02")
    before = (exp / "fid").read_bytes()
    report = anonymize([tmp_path])
    assert not report.clean
    assert any("binary data file" in what for _, what in report.leftovers)
    assert (exp / "fid").read_bytes() == before


def test_the_command_line_signals_leftovers_and_cleanliness(tmp_path):
    dirty, tidy = tmp_path / "dirty", tmp_path / "tidy"
    make_experiment(dirty, fid=b"\x00 jdoe is in here \x01")
    make_experiment(tidy)
    assert main([str(dirty)]) == 1
    assert main([str(tidy)]) == 0


def test_a_name_given_with_also_is_replaced_and_still_searched_for_on_later_runs(tmp_path):
    exp = make_experiment(tmp_path, fid=b"\x00\x01 Alexandra was here \x02")
    (exp / "pdata").mkdir()
    (exp / "pdata" / "title").write_text("Alexandra's compound\n", encoding="utf-8")
    first = anonymize([tmp_path], extra=["Alexandra"])
    assert "Alexandra" not in (exp / "pdata" / "title").read_text(encoding="utf-8")
    assert (exp / "pdata" / "title").read_text(encoding="utf-8").startswith("anonymous's")
    assert not first.clean  # but the binary file still has it
    again = anonymize([tmp_path], extra=["Alexandra"])  # a later run does not forget it
    assert not again.clean and any("binary" in what for _, what in again.leftovers)
    assert main([str(tmp_path), "--also", "Alexandra"]) == 1


def test_vendor_addresses_are_harmless_but_personal_ones_are_not(tmp_path):
    au = tmp_path / "au"
    au.mkdir()
    (au / "prog").write_text("contact nmr-software-support@bruker.de, ann.author@bruker.com "
                             "or a.b@bruker-biospin.com\n", encoding="utf-8")
    assert anonymize([tmp_path]).clean
    (au / "prog").write_text("contact someone@notbruker.com\n", encoding="utf-8")
    assert not anonymize([tmp_path]).clean


def test_session_files_lose_their_absolute_path(tmp_path):
    make_experiment(tmp_path)
    session = tmp_path / "work.nmrproc"
    session.write_text('{\n  "data_path": "C:\\\\Users\\\\jdoe\\\\work\\\\10",\n'
                       '  "data_path_relative": "sample-folder/10"\n}\n', encoding="utf-8")
    anonymize([tmp_path])
    text = session.read_text(encoding="utf-8")
    assert '"data_path": null' in text and '"data_path_relative": "sample-folder/10"' in text
    assert "jdoe" not in text and "Users" not in text


def test_windows_user_folders_in_any_text_file_are_found(tmp_path):
    note = tmp_path / "notes.txt"
    note.write_text("saved to C:\\Users\\alexandra\\Documents\\nmr\n", encoding="utf-8")
    report = anonymize([tmp_path])
    assert "alexandra" not in note.read_text(encoding="utf-8")
    assert "C:\\Users\\user\\Documents" in note.read_text(encoding="utf-8") and report.clean


def test_harmless_names_are_never_replaced(tmp_path):
    exp = tmp_path / "10"
    exp.mkdir()
    (exp / "acqus").write_text("$$ 2024-01-02 10:11:12.345 -0500  root@instrument\n"
                               "$$ C:/Bruker/data/guest/nmr/demo/10/acqus\n##OWNER= root\n",
                               encoding="utf-8")
    before = (exp / "acqus").read_bytes()
    report = anonymize([tmp_path])
    assert not report.changed and report.clean
    assert (exp / "acqus").read_bytes() == before


def test_names_too_short_to_replace_safely_raise_a_warning(tmp_path):
    exp = tmp_path / "10"
    exp.mkdir()
    (exp / "acqus").write_text("$$ 2024-01-02 10:11:12.345 -0500  ab@LAB-PC-01\n", encoding="utf-8")
    report = anonymize([tmp_path])
    assert report.too_short == 1 and not report.clean
    assert b"LAB-PC-01" not in (exp / "acqus").read_bytes()  # the usable name was still replaced


def test_email_addresses_and_identifying_folder_names_are_flagged(tmp_path):
    exp = make_experiment(tmp_path)
    (exp / "contact.txt").write_text("questions to a.person@example.edu\n", encoding="utf-8")
    renamed = tmp_path / "Compound Seven notes"
    renamed.mkdir()
    (renamed / "readme.txt").write_text("nothing here\n", encoding="utf-8")
    report = anonymize([tmp_path])
    reasons = " | ".join(what for _, what in report.leftovers)
    assert "e-mail" in reasons and "folder name" in reasons


def test_names_are_masked_in_the_report_unless_asked(tmp_path, capsys):
    make_experiment(tmp_path)
    main([str(tmp_path), "--dry-run"])
    output = capsys.readouterr().out
    assert "Dry run" in output and "characters" in output
    assert not any(name in output for name in NAMES)
    main([str(tmp_path), "--dry-run", "--show-names"])
    assert "jdoe" in capsys.readouterr().out


def test_a_single_file_can_be_given(tmp_path):
    exp = make_experiment(tmp_path)
    report = anonymize([exp / "acqus"])
    assert str(exp / "acqus") in report.changed and (exp / "audita.txt").read_bytes() == AUDIT.encode()


@pytest.mark.skipif(not TESTDATA.exists(), reason="testdata/ folder not present")
def test_the_real_test_data_are_anonymous():
    """Fails if a data set with real user, computer or sample names is added to testdata/."""
    report = anonymize([TESTDATA], dry_run=True)
    assert report.clean and not report.changed and not report.tokens, (
        "testdata/ contains identifying names. Run:  python -m nmrproc.anonymize testdata\n"
        + "\n".join(report.lines()))


def test_folders_above_the_data_are_not_reported(tmp_path):
    """A repository under C:\\Users\\<name> must not make every file look identifying."""
    home = tmp_path / "Andrew" / "repo" / "testdata"
    home.mkdir(parents=True)
    (home / "session.nmrproc").write_text(
        '{"data_path": "C:\\\\Users\\\\Andrew\\\\repo\\\\testdata\\\\10"}\n',
        encoding="utf-8")
    (home / "acqus").write_text("##$TE= 298\n", encoding="utf-8")
    report = anonymize([home], dry_run=True)
    assert report.tokens  # the user folder name in the saved session is still found
    assert not any("file or folder name" in what for _, what in report.leftovers)
    report = anonymize([home])
    assert report.clean and "Andrew" not in (home / "session.nmrproc").read_text()
