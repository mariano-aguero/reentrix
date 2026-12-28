// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Chain {
    function id() external view returns (uint256) {
        return block.chainid;
    }
}
