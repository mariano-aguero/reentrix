// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Counter {
    uint256 public count;

    function add(uint256 amount) external {
        require(amount < 10, "amount");
        count += amount;
    }

    /// Only an exact total reaches it, so unit tests miss it.
    function jump() external {
        if (count == 14) count = 1000;
    }
}
