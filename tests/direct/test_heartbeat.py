CONTRACT = "intelligent_contracts/heartbeat.py"


def test_starts_at_zero(direct_deploy):
    assert direct_deploy(CONTRACT).get_counter() == 0


def test_beat_increments_by_one(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy(CONTRACT)
    direct_vm.sender = direct_alice
    for value in (1, 2, 3):
        contract.beat(value)
        assert contract.get_counter() == value


def test_anyone_can_beat(direct_vm, direct_deploy, direct_alice, direct_bob):
    contract = direct_deploy(CONTRACT)
    direct_vm.sender = direct_alice
    contract.beat(1)
    direct_vm.sender = direct_bob
    contract.beat(2)
    assert contract.get_counter() == 2


def test_rejects_anything_but_the_next_value(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy(CONTRACT)
    direct_vm.sender = direct_alice
    for value in (0, 2, 10**30):
        with direct_vm.expect_revert("does not follow counter 0"):
            contract.beat(value)
    assert contract.get_counter() == 0
    contract.beat(1)
    # A replayed beat is rejected and leaves the counter alone.
    with direct_vm.expect_revert("does not follow counter 1"):
        contract.beat(1)
    assert contract.get_counter() == 1
