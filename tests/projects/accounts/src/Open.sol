// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// Every function changes something of another user, and none checks the caller.
contract Open {
    struct Order {
        address maker;
        uint256 amount;
    }

    address public owner = msg.sender;
    uint256 public nextId;
    mapping(uint256 => Order) public orders;
    mapping(address => uint256) public unlockTime;
    mapping(address => bool) public managers;

    // The comparison is not enforced.
    modifier onlyOwner() {
        msg.sender == owner;
        _;
    }

    function place(uint256 amount) external {
        orders[nextId++] = Order(msg.sender, amount);
    }

    function cancel(uint256 id) external {
        Order storage order = orders[id];
        order.amount = 0;
    }

    function remove(uint256 id) external {
        _remove(id);
    }

    function lockOnBehalf(address onBehalfOf) external {
        address user = msg.sender;
        if (onBehalfOf != address(0)) user = onBehalfOf;
        unlockTime[user] = block.timestamp + 30 days;
    }

    function setManager(address manager, bool allowed) external onlyOwner {
        managers[manager] = allowed;
    }

    function _remove(uint256 id) internal {
        delete orders[id];
    }
}
