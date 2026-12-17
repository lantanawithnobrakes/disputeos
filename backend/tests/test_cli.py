import json

from disputeos.cli import main


def test_list_shows_all_cases_without_labels(capsys):
    assert main(["list"]) == 0
    output = capsys.readouterr().out
    assert len(output.splitlines()) == 12
    assert "ESCALATE" not in output


def test_inspect_json_is_deterministic_and_self_contained(capsys):
    outputs = []
    for _ in range(2):
        assert main(["inspect", "SUB-002", "--json"]) == 0
        outputs.append(capsys.readouterr().out)
    assert outputs[0] == outputs[1]
    assert json.loads(outputs[0]).keys() == {"case", "policy_cards"}


def test_unknown_case_and_foreign_tenant_fail_cleanly(capsys):
    assert main(["inspect", "PNR-999"]) == 1
    assert main(["inspect", "PNR-001", "--tenant", "tenant_other"]) == 1
    assert capsys.readouterr().err.count("not found") == 2
