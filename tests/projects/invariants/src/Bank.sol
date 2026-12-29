// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// `refund` forgets the total.
contract Bank {
    uint256 public total;
    uint256 public accounts;
    mapping(address => uint256) public balances;

    function deposit(address user, uint256 amount) external {
        if (balances[user] == 0) accounts++;
        balances[user] += amount;
        total += amount;
    }

    function refund(address user) external {
        require(balances[user] > 0);
        delete balances[user];
    }
}
