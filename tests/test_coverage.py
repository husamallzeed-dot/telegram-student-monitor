import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from coverage import audit_dialogs, dedup_recipient, overlap


def dlg(cid, group=False, channel=False, mega=False, broadcast=False):
    return SimpleNamespace(id=cid, is_group=group, is_channel=channel,
                           entity=SimpleNamespace(id=cid, megagroup=mega,
                                                  broadcast=broadcast))


def test_audit_and_overlap():
    a = audit_dialogs([dlg(1, group=True), dlg(2, channel=True, mega=True),
                       dlg(3, channel=True, broadcast=True), dlg(4)])
    b = audit_dialogs([dlg(2, channel=True, mega=True), dlg(5, group=True)])
    assert a["eligible"] == 3 and a["other"] == 1
    assert overlap(a, b) == {"shared": 1, "only_a": 2, "only_b": 1, "union": 4}


def test_admin_shared_dedup():
    assert dedup_recipient("1", True) == dedup_recipient("2", True)
    assert dedup_recipient("1", False) != dedup_recipient("2", False)


if __name__ == "__main__":
    test_audit_and_overlap()
    test_admin_shared_dedup()
    print("coverage ok")
