// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

interface IToken {
    function transfer(address to, uint256 amount) external returns (bool);
}

/// @notice Example with planted bugs, listed in ../../expected.json. Never deploy it.
contract Vault {
    address public owner;
    uint256 public fee;
    mapping(address => uint256) public balanceOf;

    error NotOwner();
    error TooMuch();

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    constructor() {
        owner = msg.sender;
    }

    function deposit() external payable {
        balanceOf[msg.sender] += msg.value;
    }

    /// Planted: the balance is written after the call.
    function withdraw(uint256 amount) external {
        uint256 balance = balanceOf[msg.sender];
        require(balance >= amount, "balance");
        (bool ok,) = msg.sender.call{ value: amount }("");
        require(ok, "send");
        balanceOf[msg.sender] = balance - amount;
    }

    function setFee(uint256 newFee) external onlyOwner {
        if (newFee > 1000) revert TooMuch();
        fee = newFee;
    }

    /// Planted: anyone can take ownership.
    function setOwner(address newOwner) external {
        owner = newOwner;
    }

    /// Planted: a token that returns false is treated as paid.
    function sweep(address token, uint256 amount) external onlyOwner {
        IToken(token).transfer(owner, amount);
    }
}
