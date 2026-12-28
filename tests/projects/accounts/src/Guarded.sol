// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

interface IRoles {
    function checkRole(bytes32 role, address user) external;
}

/// The same kind of writes, each one with a reason to be allowed.
contract Guarded {
    struct Order {
        address maker;
        uint256 amount;
    }

    IRoles public immutable roles;
    uint256 public nextId;
    mapping(uint256 => Order) public orders;
    mapping(address => uint256) public balances;
    mapping(address => mapping(address => uint256)) public allowance;
    mapping(address => address) public vaults;
    mapping(address => uint256) public limits;

    constructor(IRoles roles_) {
        roles = roles_;
    }

    modifier onlyGuardian() {
        roles.checkRole("GUARDIAN", msg.sender);
        _;
    }

    function place(uint256 amount) external {
        orders[nextId++] = Order(msg.sender, amount);
    }

    function cancel(uint256 id) external {
        require(orders[id].maker == msg.sender);
        delete orders[id];
    }

    function depositFor(address user) external payable {
        balances[user] += msg.value;
    }

    function transferFrom(address from, address to, uint256 amount) external {
        allowance[from][msg.sender] -= amount;
        balances[from] -= amount;
        balances[to] += amount;
    }

    function createVault(address user) external {
        require(vaults[user] == address(0));
        vaults[user] = address(new Vault());
    }

    function setLimit(address user, uint256 limit) external onlyGuardian {
        limits[user] = limit;
    }
}

contract Vault {}
