// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import { Vault } from "../src/Vault.sol";

interface Vm {
    function prank(address) external;
    function expectRevert(bytes4) external;
    function expectRevert() external;
}

contract VaultTest {
    Vm internal constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    Vault internal vault;

    receive() external payable { }

    function setUp() public {
        vault = new Vault();
    }

    function test_deposit_and_withdraw() public {
        vault.deposit{ value: 1 ether }();
        vault.withdraw(1 ether);
        require(vault.balanceOf(address(this)) == 0, "balance left");
    }

    function test_setFee_onlyOwner() public {
        vm.prank(address(1));
        vm.expectRevert(Vault.NotOwner.selector);
        vault.setFee(1);
    }

    function test_setFee() public {
        vault.setFee(5);
        require(vault.fee() == 5, "fee");
    }

    /// Planted: checks nothing, so it passes whatever the vault does.
    function test_deposit_smoke() public {
        vault.deposit{ value: 1 ether }();
    }

    /// Planted: accepts any revert, including one with another cause.
    function test_withdraw_reverts() public {
        vm.expectRevert();
        vault.withdraw(1);
    }

    function check_fee_neverAboveLimit(uint256 fee) public {
        try vault.setFee(fee) { } catch { }
        assert(vault.fee() <= 1000);
    }
}
