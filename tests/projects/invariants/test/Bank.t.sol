// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import { Bank } from "../src/Bank.sol";

interface Vm {
    function assume(bool condition) external;
}

contract Handler {
    Vm internal constant VM = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    Bank public bank = new Bank();
    address[2] public users = [address(1), address(2)];

    function deposit(uint256 user, uint96 amount) external {
        bank.deposit(users[user % 2], uint256(amount) + 1);
    }

    function refund(uint256 user) external {
        bank.refund(users[user % 2]);
    }

    function refundExact(uint256 amount) external {
        VM.assume(amount == 987654321);
        bank.refund(users[0]);
    }
}

contract BankTest {
    Handler internal handler;

    function setUp() external {
        handler = new Handler();
    }

    function targetContracts() external view returns (address[] memory targets) {
        targets = new address[](1);
        targets[0] = address(handler);
    }

    function invariant_countIsSmall() external view {
        require(handler.bank().accounts() <= 2, "more accounts than users");
    }

    function invariant_isDeployed() external view {
        require(address(handler.bank()).code.length > 0, "no code");
    }

    function invariant_totalIsTheSum() external view {
        Bank bank = handler.bank();
        uint256 sum = bank.balances(handler.users(0)) + bank.balances(handler.users(1));
        require(bank.total() == sum, "total differs from the sum of balances");
    }
}
